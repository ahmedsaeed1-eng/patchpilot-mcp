"""Suggest only narrowly verified trailing-whitespace formatting diffs."""

import ast
import difflib
from .analysis import InputError, MAX_FILES, MAX_FINDINGS, parse_diff, bounded
from .changed import _verify_context, infer, review_source


def _unified(before, after, path):
    pieces = []

    def lf_lines(value):
        parts = value.split("\n")
        return [line + "\n" for line in parts[:-1]] + ([parts[-1]] if parts[-1] else [])

    for line in difflib.unified_diff(
        lf_lines(before),
        lf_lines(after),
        fromfile="a/" + path,
        tofile="b/" + path,
        lineterm="\n",
    ):
        pieces.append(
            line if line.endswith("\n") else line + "\n\\ No newline at end of file\n"
        )
    return "".join(pieces)


def suggest_formatting_patch(diff, entries):
    """Return proposed suggestions only, never write or apply them."""
    files, _ = parse_diff(diff)
    if not isinstance(entries, list) or len(entries) > MAX_FILES:
        raise InputError("Invalid formatting entries")
    expected = {f.path: f for f in files if f.new != "/dev/null"}
    supplied = {}
    total = 0
    for item in entries:
        if (
            not isinstance(item, dict)
            or set(item) - {"path", "source"}
            or not isinstance(item.get("path"), str)
            or not isinstance(item.get("source"), str)
        ):
            raise InputError("Formatting entries require exact path and full source")
        path = item["path"]
        source = item["source"]
        if path not in expected or path in supplied:
            raise InputError("Formatting path must match a unique supplied diff path")
        bounded(source, name="source")
        total += len(source.encode("utf-8"))
        if total > 1024 * 1024:
            raise InputError("Formatting sources exceed 1 MiB")
        supplied[path] = source
    suggestions = []
    skipped = []
    for path, source in supplied.items():
        file = expected[path]
        language = infer(path)
        if language not in {"python", "json"}:
            skipped.append(
                dict(
                    path=path,
                    reason="Only Python and strict JSON have verified formatting suggestions.",
                )
            )
            continue
        if any(c in path for c in "\r\n\t\x00") or "\r" in source:
            skipped.append(
                dict(path=path, reason="Unsupported path label or non-LF line endings.")
            )
            continue
        valid, _, bad = _verify_context(
            source, file.new_context, file.new_ranges, file.new_eof
        )
        if not file.hunks or not valid:
            skipped.append(
                dict(
                    path=path, reason="No verified post-change text context.", line=bad
                )
            )
            continue
        try:
            before = review_source(source, path, language)
        except InputError:
            skipped.append(dict(path=path, reason="Source exceeds review bounds."))
            continue
        if before["syntax_ok"] is not True:
            skipped.append(
                dict(
                    path=path,
                    reason="Syntax is not proven valid; no suggested formatting patch.",
                )
            )
            continue
        # Git lines are LF-delimited.
        lines = source.split("\n")
        candidates = [
            n
            for n in file.added_lines
            if 1 <= n <= len(lines) and lines[n - 1].endswith((" ", "\t"))
        ]
        if not candidates:
            continue
        new_lines = list(lines)
        for n in candidates:
            new_lines[n - 1] = new_lines[n - 1].rstrip(" \t")
        corrected = "\n".join(new_lines)
        try:
            after = review_source(corrected, path, language)
            if after["syntax_ok"] is not True:
                raise ValueError("Changed syntax")
            if language == "python":
                left = ast.dump(ast.parse(source), include_attributes=False)
                right = ast.dump(ast.parse(corrected), include_attributes=False)
                if left != right:
                    raise ValueError("Changed AST")
        except (InputError, SyntaxError, ValueError, RecursionError):
            skipped.append(
                dict(
                    path=path,
                    reason="Whitespace removal did not preserve verified syntax/AST.",
                )
            )
            continue
        proposed = _unified(source, corrected, path)
        if len(proposed.encode("utf-8")) > 256 * 1024:
            skipped.append(dict(path=path, reason="Proposed patch exceeds limits."))
            continue
        suggestions.append(
            dict(
                path=path,
                changed_lines=candidates,
                unified_diff=proposed,
                evidence=(
                    "verified_python_ast"
                    if language == "python"
                    else "verified_json_grammar"
                ),
                action="Review this formatting-only suggestion; it has not been applied.",
            )
        )
    return dict(
        suggestions=suggestions[:MAX_FINDINGS],
        skipped=skipped,
        limitations=[
            "Only trailing spaces/tabs on added lines in supplied, context-matching Python or strict JSON.",
            "Python AST equality and successful syntax before/after required; comments and external formatting conventions still require human review.",
            "No patch applied, no project files opened, no other fixes generated.",
        ],
    )
