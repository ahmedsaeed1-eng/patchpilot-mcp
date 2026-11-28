"""Strict, bounded JSON inspection with source coordinates; no external I/O."""

from bisect import bisect_right
import json
import re
from .analysis import bounded, finding, InputError, MAX_FINDINGS
from .common import no_input

MAX_DEPTH = 100
NUMBER = re.compile(r"-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?")
STRING = json.JSONDecoder()
WHITESPACE = " \t\r\n"


class JsonSyntax(ValueError):
    def __init__(self, message: str, offset: int):
        super().__init__(message)
        self.offset = offset


class Inspector:
    def __init__(self, source: str, path: str, start_line: int):
        self.s, self.i, self.path, self.start_line = source, 0, path, start_line
        self.starts = [0] + [m.end() for m in re.finditer("\n", source)]
        self.findings: list[dict] = []

    def location(self, offset):
        index = bisect_right(self.starts, offset) - 1
        return self.start_line + index, offset - self.starts[index] + 1

    def ws(self):
        while self.i < len(self.s) and self.s[self.i] in WHITESPACE:
            self.i += 1

    def peek(self):
        return self.s[self.i : self.i + 1]

    def require(self, character):
        self.ws()
        if self.peek() != character:
            raise JsonSyntax(f"Expected {character!r}", self.i)
        self.i += 1

    def string(self):
        try:
            value, end = STRING.raw_decode(self.s, self.i)
        except json.JSONDecodeError as exc:
            raise JsonSyntax(exc.msg, exc.pos) from None
        if not isinstance(value, str):
            raise JsonSyntax("Expected a JSON string", self.i)
        self.i = end
        return value

    def value(self, depth=0):
        if depth > MAX_DEPTH:
            raise InputError(f"JSON nesting exceeds {MAX_DEPTH}")
        self.ws()
        c = self.peek()
        if c == "{":
            self.object_value(depth)
        elif c == "[":
            self.array(depth)
        elif c == '"':
            self.string()
        else:
            for literal in ("true", "false", "null"):
                if self.s.startswith(literal, self.i):
                    self.i += len(literal)
                    return
            # Match grammar only: no conversion of numeric values, no overflow.
            m = NUMBER.match(self.s, self.i)
            if m is None:
                raise JsonSyntax("Expected a JSON value", self.i)
            self.i = m.end()

    def object_value(self, depth):
        self.i += 1
        self.ws()
        if self.peek() == "}":
            self.i += 1
            return
        seen: dict[str, int] = {}
        while True:
            self.ws()
            offset = self.i
            if self.peek() != '"':
                raise JsonSyntax("Expected a quoted object key", offset)
            key = self.string()
            if key in seen:
                line, col = self.location(offset)
                first, first_col = self.location(seen[key])
                f = finding(
                    "JSON_DUPLICATE_KEY",
                    "warning",
                    "fact",
                    self.path,
                    line,
                    f"Object key repeats its earlier occurrence at {first}:{first_col}.",
                    "Resolve repeated keys; JSON readers can differ in which value they retain.",
                )
                f.update(column=col)
                self.findings.append(f)
            else:
                seen[key] = offset
            self.require(":")
            self.value(depth + 1)
            self.ws()
            if self.peek() == "}":
                self.i += 1
                return
            self.require(",")

    def array(self, depth):
        self.i += 1
        self.ws()
        if self.peek() == "]":
            self.i += 1
            return
        while True:
            self.value(depth + 1)
            self.ws()
            if self.peek() == "]":
                self.i += 1
                return
            self.require(",")


def review_json(
    source: str,
    path: str = "document.json",
    start_line: int = 1,
    *,
    complete: bool = False,
) -> dict:
    lines = bounded(source, name="source")
    if not 1 <= start_line <= 10**8 or not path or len(path) > 1024:
        raise InputError("Invalid path label or line offset")
    if source == "" and not complete:
        return no_input(path)
    visitor = Inspector(source, path, start_line)
    syntax_ok = True
    try:
        visitor.value()
        visitor.ws()
        if visitor.i != len(source):
            raise JsonSyntax("Unexpected trailing content", visitor.i)
    except JsonSyntax as exc:
        syntax_ok = False
        line, col = visitor.location(exc.offset)
        f = finding(
            "JSON_SYNTAX",
            "error",
            "fact",
            path,
            line,
            str(exc),
            "Correct the JSON syntax at this location.",
        )
        f["column"] = col
        visitor.findings.insert(0, f)
    return dict(
        path=path,
        syntax_ok=syntax_ok,
        lines=len(lines),
        findings=visitor.findings[:MAX_FINDINGS],
        omitted_findings=max(0, len(visitor.findings) - MAX_FINDINGS),
        coverage=(
            "checked_incomplete_findings"
            if len(visitor.findings) > MAX_FINDINGS
            else "checked_complete"
        ),
        limitations=[
            "JSON grammar and duplicate object-key tokens only; no schema or business-rule validation.",
            "Duplicate-key observations are limited to the parsed input and scoped to each object.",
            f"JSON nesting capped at {MAX_DEPTH}; findings capped at {MAX_FINDINGS}.",
        ],
    )
