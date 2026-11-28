"""Review supplied full source against explicitly supplied unified diff and baseline."""

from typing import Any
from .analysis import MAX_FILES, MAX_FINDINGS, InputError, bounded, parse_diff
from .config import PARSE_RULES, apply_policy, parse_policy, python_comments
from .js_review import GRAMMARS, review_static
from .json_review import review_json
from .analysis import review_python
from .snapshot import attach_ids

MAX_TOTAL = 1024 * 1024
LANGUAGES = {"python", "json", *GRAMMARS, "unknown"}


def infer(path):
    return {
        "py": "python",
        "pyi": "python",
        "json": "json",
        "js": "javascript",
        "mjs": "javascript",
        "cjs": "javascript",
        "jsx": "jsx",
        "ts": "typescript",
        "tsx": "tsx",
        "go": "go",
        "java": "java",
        "cs": "csharp",
        "dart": "dart",
    }.get(path.lower().rsplit(".", 1)[-1], "unknown")


def review_source(
    source,
    path="snippet.py",
    language=None,
    config_toml=None,
    start_line=1,
    complete=True,
    complexity_threshold=10,
):
    if not isinstance(path, str):
        raise InputError("Invalid path label")
    language = infer(path) if language is None else language
    if not isinstance(language, str) or language not in LANGUAGES:
        raise InputError("Unsupported source language label")
    if (
        not isinstance(source, str)
        or not isinstance(path, str)
        or not 1 <= len(path) <= 1024
        or type(start_line) is not int
        or not 1 <= start_line <= 10**8
        or type(complete) is not bool
    ):
        raise InputError("Invalid source, label, offset or completeness")
    if complete and start_line != 1:
        raise InputError("Complete source starts at line 1")
    policy = parse_policy(config_toml, complexity_threshold)
    threshold, settings = policy.for_path(path)
    comments = {}
    if language == "python":
        report = review_python(source, path, start_line, threshold, complete)
        comments = python_comments(source, start_line) if report["syntax_ok"] else {}
    elif language == "json":
        report = review_json(source, path, start_line)
    elif language in GRAMMARS:
        report = review_static(
            source, path, start_line, language, include_comments=True
        )
        comments = report.pop("comments", {}) if report["syntax_ok"] else {}
    else:
        report = dict(
            path=path,
            syntax_ok=None,
            coverage="unknown_unsupported_language",
            lines=len(bounded(source, name="source")),
            findings=[],
            limitations=["No parser for supplied language."],
        )
    active, suppressed, diagnostics = apply_policy(
        report["findings"], comments, settings
    )
    report.update(
        language=language,
        coverage=(
            ("checked_complete" if complete else "checked_fragment")
            if report["syntax_ok"] is not None
            else report.get("coverage", "unknown")
        ),
        findings=attach_ids(active),
        suppressed_findings=attach_ids(suppressed),
        policy_diagnostics=diagnostics,
        original_finding_count=len(active) + len(suppressed),
    )
    return report


def _verify_context(source, context, ranges, eof):
    lines = bounded(source, name="full source")
    for start, count in ranges:
        if count and start + count - 1 > len(lines) or not count and start > len(lines):
            return False, "range", start
    for position, expected in context:
        if position < 1 or position > len(lines) or lines[position - 1] != expected:
            return False, "line_content", position
    if eof is not None and (eof != len(lines) or source.endswith("\n")):
        return False, "end_of_file", eof
    if (
        eof is None
        and lines
        and context
        and context[-1][0] == len(lines)
        and not source.endswith("\n")
    ):
        return False, "missing_eof_marker", len(lines)
    return True, None, None


def _line_mapping(old_count, new_count, file):
    """Map unchanged lines across hunks (new coordinate -> old coordinate)."""
    mapping = {}
    old_removed = set(file.removed_lines)
    new_added = set(file.added_lines)
    oi = 1
    ni = 1
    for (os, oc), (ns, nc) in zip(file.old_ranges, file.new_ranges):
        old_start = os + 1 if not oc else os
        new_start = ns + 1 if not nc else ns
        while oi < old_start and ni < new_start:
            mapping[ni] = oi
            oi += 1
            ni += 1
        old_unchanged = [n for n in range(os, os + oc) if n not in old_removed]
        new_unchanged = [n for n in range(ns, ns + nc) if n not in new_added]
        for old, new in zip(old_unchanged, new_unchanged):
            mapping[new] = old
        oi = os + oc if oc else os + 1
        ni = ns + nc if nc else ns + 1
    while oi <= old_count and ni <= new_count:
        mapping[ni] = oi
        oi += 1
        ni += 1
    return mapping


def _identity(f):
    return (
        f.get("code"),
        f.get("line"),
        f.get("column"),
        f.get("message"),
        f.get("evidence"),
    )


def review_changed(
    diff: str, entries: list[dict[str, Any]], config_toml: str | None = None
) -> dict:
    parse_policy(config_toml)  # validate before any analysis
    files, diff_findings = parse_diff(diff)
    expected = {f.path: f for f in files if f.new != "/dev/null"}
    if not isinstance(entries, list) or len(entries) > MAX_FILES:
        raise InputError("entries must be a bounded list")
    supplied = {}
    total = 0
    for entry in entries:
        if not isinstance(entry, dict) or set(entry) - {
            "path",
            "source",
            "previous_source",
            "language",
        }:
            raise InputError("Unexpected changed review entry fields")
        path = entry.get("path")
        if not isinstance(path, str) or path not in expected or path in supplied:
            raise InputError(
                "Entry path must uniquely match a nondeleted new diff path"
            )
        if (
            not isinstance(entry.get("language", infer(path)), str)
            or entry.get("language", infer(path)) not in LANGUAGES
        ):
            raise InputError("Unsupported language")
        source = entry.get("source")
        before = entry.get("previous_source")
        if not isinstance(source, str) or (
            before is not None and not isinstance(before, str)
        ):
            raise InputError(
                "Each entry requires full source text; previous_source is optional text"
            )
        for value in [source, before]:
            if value is not None:
                bounded(value, name="source")
                total += len(value.encode("utf-8"))
                if total > MAX_TOTAL:
                    raise InputError("Combined source exceeds 1 MiB")
        supplied[path] = entry
    rows = []
    changed = []
    outside = []
    suppressed = []
    diagnostics = []
    for file in files:
        path = file.path
        added = set(file.added_lines)
        row = dict(
            path=path,
            change_kind=file.change_kind,
            added_lines=file.added_lines,
            coverage="unknown_missing_source",
            syntax_ok=None,
            context_validated=None,
            baseline_coverage="not_supplied",
            changed_findings=0,
            outside_changed_findings=0,
        )
        rows.append(row)
        if file.new == "/dev/null":
            row["coverage"] = "removed_no_post_source"
            continue
        if path not in supplied:
            continue
        entry = supplied[path]
        source = entry["source"]
        valid, kind, line = _verify_context(
            source, file.new_context, file.new_ranges, file.new_eof
        )
        if valid and file.old == "/dev/null":
            count = len(bounded(source, name="new source"))
            if (
                file.old_context
                or any(n for _, n in file.old_ranges)
                or file.added_lines != list(range(1, count + 1))
            ):
                valid, kind, line = False, "new_file_incomplete", None
        if not valid:
            row.update(
                coverage="context_mismatch",
                context_validated=False,
                context_issue=dict(kind=kind, line=line),
            )
            continue
        row["context_validated"] = (
            True if file.hunks or file.old == "/dev/null" else None
        )
        try:
            result = review_source(source, path, entry.get("language"), config_toml)
        except InputError:
            row["coverage"] = "unknown_input_limit"
            continue
        row.update(
            coverage=result["coverage"],
            syntax_ok=result["syntax_ok"],
            original_finding_count=result["original_finding_count"],
        )
        prior_identities = set()
        mapping = {}
        if entry.get("previous_source") is not None and file.old != "/dev/null":
            before = entry["previous_source"]
            old_valid, _, bad_line = _verify_context(
                before, file.old_context, file.old_ranges, file.old_eof
            )
            if not old_valid:
                row.update(
                    baseline_coverage="context_mismatch", baseline_context_line=bad_line
                )
            else:
                try:
                    prior = review_source(
                        before, file.old, entry.get("language"), config_toml
                    )
                    if (
                        prior["syntax_ok"] is True
                        and prior["original_finding_count"] < MAX_FINDINGS
                    ):
                        # Require corresponding unchanged text; line position alone is insufficient.
                        old_lines = bounded(before, name="baseline")
                        new_lines = bounded(source, name="source")
                        mapping = _line_mapping(len(old_lines), len(new_lines), file)
                        if (
                            len(mapping) != len(old_lines) - len(file.removed_lines)
                            or len(mapping) != len(new_lines) - len(file.added_lines)
                            or any(
                                old_lines[o - 1] != new_lines[n - 1]
                                for n, o in mapping.items()
                            )
                        ):
                            mapping = {}
                            row["baseline_coverage"] = "context_mismatch"
                        else:
                            prior_identities = {
                                _identity(f)
                                for f in prior["findings"]
                                + prior["suppressed_findings"]
                            }
                            row["baseline_coverage"] = "checked_complete"
                    else:
                        row["baseline_coverage"] = "unknown_or_incomplete"
                except InputError:
                    row["baseline_coverage"] = "unknown_input_limit"
        for f in result["findings"]:
            line = f.get("line")
            if f["code"] in PARSE_RULES:
                changed.append(dict(f, change_scope="file_syntax_error"))
                row["changed_findings"] += 1
            elif line in added:
                changed.append(dict(f, change_scope="changed_line"))
                row["changed_findings"] += 1
            else:
                old_line = mapping.get(line)
                verified = (
                    old_line is not None
                    and _identity(dict(f, line=old_line)) in prior_identities
                )
                scope = (
                    "preexisting_verified"
                    if verified
                    else (
                        "outside_changed_lines_newly_observed"
                        if old_line is not None
                        and row["baseline_coverage"] == "checked_complete"
                        else "outside_changed_lines_unverified"
                    )
                )
                outside.append(dict(f, change_scope=scope))
                row["outside_changed_findings"] += 1
        for f in result["suppressed_findings"]:
            suppressed.append(
                dict(
                    f,
                    change_scope=(
                        "changed_line"
                        if f.get("line") in added
                        else "outside_changed_lines"
                    ),
                )
            )
        diagnostics.extend(dict(x, path=path) for x in result["policy_diagnostics"])

    def prioritize(items):
        rank = {"error": 0, "warning": 1, "info": 2}
        return sorted(
            items,
            key=lambda f: (
                rank.get(f["severity"], 3),
                f["path"],
                f.get("line") or 0,
                f["id"],
            ),
        )

    # Direct diff facts remain visible, including when supplied source is missing.
    policy = parse_policy(config_toml)
    for fact in diff_findings:
        _, settings = policy.for_path(fact["path"])
        active, _, _ = apply_policy([fact], {}, settings)
        for f in attach_ids(active):
            changed.append(dict(f, change_scope="changed_line", evidence_source="diff"))
    statuses = {row["coverage"] for row in rows}
    coverage_complete = (
        all(
            r["coverage"] in {"checked_complete", "removed_no_post_source"}
            and r["context_validated"] is not False
            and r["baseline_coverage"] in {"not_supplied", "checked_complete"}
            and r.get("original_finding_count", 0) < MAX_FINDINGS
            for r in rows
        )
        and len(changed) <= MAX_FINDINGS
        and len(outside) <= MAX_FINDINGS
        and len(suppressed) <= MAX_FINDINGS
        and len(diagnostics) <= MAX_FINDINGS
    )
    # Complete post syntax alone is not a clean project; unchanged findings and capped outputs remain separate.
    return dict(
        files=rows,
        coverage_complete=coverage_complete,
        coverage_statuses=sorted(statuses),
        findings=prioritize(changed)[:MAX_FINDINGS],
        omitted_findings=max(0, len(changed) - MAX_FINDINGS),
        outside_changed_findings=prioritize(outside)[:MAX_FINDINGS],
        omitted_outside_findings=max(0, len(outside) - MAX_FINDINGS),
        suppressed_findings=prioritize(suppressed)[:MAX_FINDINGS],
        omitted_suppressed_findings=max(0, len(suppressed) - MAX_FINDINGS),
        policy_diagnostics=diagnostics[:MAX_FINDINGS],
        omitted_policy_diagnostics=max(0, len(diagnostics) - MAX_FINDINGS),
        limitations=[
            "Only supplied source and diff hunks are checked; no repository or runtime verification.",
            "File-level parse errors are always reported, even outside added lines.",
            "Without a matching baseline, outside-line findings are not proven preexisting.",
            "Incomplete/mismatched source or a reached finding cap makes coverage incomplete, never a clean pass.",
        ],
    )
