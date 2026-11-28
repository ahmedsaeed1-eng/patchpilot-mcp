"""Shared bounded input and finding primitives."""

from typing import Any

MAX_BYTES = 256 * 1024
MAX_LINES = 6000
MAX_FILES = 100
MAX_FINDINGS = 100
MAX_AST_NODES = 20000


class InputError(ValueError):
    """Supplied text is unsupported or exceeds the review budget."""


class EncodingError(InputError):
    """Input is not valid UTF-8 at the supplied text/byte boundary."""

    def __init__(self, message: str, byte_offset: int | None = None):
        super().__init__(message)
        self.byte_offset = byte_offset


def bounded(text: str, *, name: str) -> list[str]:
    if len(text) > MAX_BYTES:
        raise InputError(f"{name} exceeds {MAX_BYTES} UTF-8 bytes")
    try:
        byte_count = len(text.encode("utf-8"))
    except UnicodeError as exc:
        raise EncodingError(f"{name} is not valid UTF-8 text") from exc
    if byte_count > MAX_BYTES:
        raise InputError(f"{name} exceeds {MAX_BYTES} UTF-8 bytes")
    lines = text.split("\n")
    if lines[-1] == "":
        lines.pop()
    lines = [line.removesuffix("\r") for line in lines]
    if len(lines) > MAX_LINES:
        raise InputError(f"{name} exceeds {MAX_LINES} lines")
    return lines


def finding(
    code: str,
    severity: str,
    evidence: str,
    path: str,
    line: int | None,
    message: str,
    recommendation: str,
) -> dict[str, Any]:
    return dict(
        code=code,
        severity=severity,
        evidence=evidence,
        path=path,
        line=line,
        message=message,
        recommendation=recommendation,
    )


def no_input(path: str, **fields) -> dict:
    """No supplied content is unknown, not a syntax success."""
    return dict(
        path=path,
        syntax_ok=None,
        coverage="unknown_empty_input",
        lines=0,
        findings=[
            finding(
                "NO_INPUT",
                "warning",
                "fact",
                path,
                None,
                "No source text was supplied.",
                "Supply source or explicitly identify an intentional empty file.",
            )
        ],
        limitations=["Empty input has no source syntax coverage."],
        omitted_findings=0,
        **fields,
    )
