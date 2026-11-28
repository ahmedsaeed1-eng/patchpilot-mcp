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


def _formatting_entry(item):
    if (
        not isinstance(item, dict)
        or set(item) - {"path", "source"}
        or not isinstance(item.get("path"), str)
        or not isinstance(item.get("source"), str)
    ):
        raise InputError("Formatting entries require exact path and full source")
    return item["path"], item["source"]


def _supplied_sources(entries, expected):
    if not isinstance(entries, list) or len(entries) > MAX_FILES:
        raise InputError("Invalid formatting entries")
    supplied = {}
    total = 0
    for item in entries:
        path, source = _formatting_entry(item)
        if path not in expected or path in supplied:
            raise InputError("Formatting path must match a unique supplied diff path")
        bounded(source, name="source")
        total += len(source.encode("utf-8"))
        if total > 1024 * 1024:
            raise InputError("Formatting sources exceed 1 MiB")
        supplied[path] = source
    return supplied


def _context_skip(path, source, file, language):
    if language not in {"python", "json"}:
        return dict(
            path=path,
            reason="Only Python and strict JSON have verified formatting suggestions.",
        )
    if any(c in path for c in "\r\n\t\x00") or "\r" in source:
        return dict(path=path, reason="Unsupported path label or non-LF line endings.")
    valid, _, bad = _verify_context(
        source, file.new_context, file.new_ranges, file.new_eof
    )
    if not file.hunks or not valid:
        return dict(path=path, reason="No verified post-change text context.", line=bad)
    return None


def _syntax_skip(source, path, language):
    try:
        before = review_source(source, path, language)
    except InputError:
        return dict(path=path, reason="Source exceeds review bounds.")
    if before["syntax_ok"] is not True:
        return dict(
            path=path,
            reason="Syntax is not proven valid; no suggested formatting patch.",
        )
    return None


def _trim_added_lines(source, added_lines):
    # Git lines are LF-delimited.
    lines = source.split("\n")
    candidates = [
        n
        for n in added_lines
        if 1 <= n <= len(lines) and lines[n - 1].endswith((" ", "\t"))
    ]
    new_lines = list(lines)
    for n in candidates:
        new_lines[n - 1] = new_lines[n - 1].rstrip(" \t")
    return candidates, "\n".join(new_lines)


def _preserves_syntax(source, corrected, path, language):
    try:
        after = review_source(corrected, path, language)
        if after["syntax_ok"] is not True:
            return False
        if language == "python":
            left = ast.dump(ast.parse(source), include_attributes=False)
            right = ast.dump(ast.parse(corrected), include_attributes=False)
            if left != right:
                return False
    except (InputError, SyntaxError, ValueError, RecursionError):
        return False
    return True


def _propose(path, source, corrected, candidates, language):
    if not _preserves_syntax(source, corrected, path, language):
        return None, dict(
            path=path,
            reason="Whitespace removal did not preserve verified syntax/AST.",
        )
    proposed = _unified(source, corrected, path)
    if len(proposed.encode("utf-8")) > 256 * 1024:
        return None, dict(path=path, reason="Proposed patch exceeds limits.")
    return (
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
        ),
        None,
    )


def _suggest_file(path, source, file):
    language = infer(path)
    skip = _context_skip(path, source, file, language)
    if skip:
        return None, skip
    skip = _syntax_skip(source, path, language)
    if skip:
        return None, skip
    candidates, corrected = _trim_added_lines(source, file.added_lines)
    if not candidates:
        return None, None
    return _propose(path, source, corrected, candidates, language)


def suggest_formatting_patch(diff, entries):
    """Return proposed suggestions only, never write or apply them."""
    files, _ = parse_diff(diff)
    expected = {f.path: f for f in files if f.new != "/dev/null"}
    supplied = _supplied_sources(entries, expected)
    suggestions = []
    skipped = []
    for path, source in supplied.items():
        suggestion, skip = _suggest_file(path, source, expected[path])
        if suggestion is not None:
            suggestions.append(suggestion)
        if skip is not None:
            skipped.append(skip)
    return dict(
        suggestions=suggestions[:MAX_FINDINGS],
        skipped=skipped,
        limitations=[
            "Only trailing spaces/tabs on added lines in supplied, context-matching Python or strict JSON.",
            "Python AST equality and successful syntax before/after required; comments and external formatting conventions still require human review.",
            "No patch applied, no project files opened, no other fixes generated.",
        ],
    )
