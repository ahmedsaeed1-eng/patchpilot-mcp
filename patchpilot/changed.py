"""Review supplied full source against explicitly supplied unified diff and baseline."""

from typing import Any
from .analysis import MAX_FILES, MAX_FINDINGS, InputError, bounded, parse_diff
from .config import PARSE_RULES, apply_policy, parse_policy, python_comments
from .js_review import GRAMMARS, review_static
from .json_review import review_json
from .analysis import review_python
from .common import no_input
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


def _source_args(source, path, language, start_line, complete):
    if not isinstance(path, str):
        raise InputError("Invalid path label")
    language = infer(path) if language is None else language
    if not isinstance(language, str) or language not in LANGUAGES:
        raise InputError("Unsupported source language label")
    if (
        not isinstance(source, str)
        or not isinstance(path, str)
        or not 1 <= len(path) <= 1024
    ):
        raise InputError("Invalid source, label, offset or completeness")
    _source_offset(start_line, complete)
    return language


def _source_offset(start_line, complete):
    if (
        type(start_line) is not int
        or not 1 <= start_line <= 10**8
        or type(complete) is not bool
    ):
        raise InputError("Invalid offset or completeness")
    if complete and start_line != 1:
        raise InputError("Complete source starts at line 1")


def _analyze_source(source, path, language, start_line, threshold, complete):
    comments = {}
    if source == "" and not complete:
        report = no_input(path)
    elif language == "python":
        report = review_python(source, path, start_line, threshold, complete)
        comments = python_comments(source, start_line) if report["syntax_ok"] else {}
    elif language == "json":
        report = review_json(source, path, start_line, complete=complete)
    elif language in GRAMMARS:
        report = review_static(
            source, path, start_line, language, include_comments=True, complete=complete
        )
        comments = report.pop("comments", {}) if report["syntax_ok"] else {}
    else:
        report = dict(
            path=path,
            syntax_ok=None,
            coverage="unknown_unsupported_language",
            lines=len(bounded(source, name="source")),
            findings=[],
            omitted_findings=0,
            limitations=["No parser for supplied language."],
        )
    return report, comments


def _source_coverage(report, complete, omitted):
    if report["syntax_ok"] is None:
        return report.get("coverage", "unknown")
    if omitted:
        return "checked_incomplete_findings"
    return "checked_complete" if complete else "checked_fragment"


def review_source(
    source,
    path="snippet.py",
    language=None,
    config_toml=None,
    start_line=1,
    complete=None,
    complexity_threshold=10,
):
    if complete is None:
        complete = source != ""
    language = _source_args(source, path, language, start_line, complete)
    policy = parse_policy(config_toml, complexity_threshold)
    threshold, settings = policy.for_path(path)
    report, comments = _analyze_source(
        source, path, language, start_line, threshold, complete
    )
    active, suppressed, diagnostics = apply_policy(
        report["findings"], comments, settings
    )
    omitted = report.get("omitted_findings", 0)
    report.update(
        language=language,
        coverage=_source_coverage(report, complete, omitted),
        omitted_findings=omitted,
        findings=attach_ids(active),
        suppressed_findings=attach_ids(suppressed),
        policy_diagnostics=diagnostics,
        original_finding_count=len(active) + len(suppressed) + omitted,
    )
    return report


def _verify_eof(source, lines, context, eof):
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


def _invalid_range(start, count, line_count):
    return start + count - 1 > line_count if count else start > line_count


def _verify_context(source, context, ranges, eof):
    lines = bounded(source, name="full source")
    for start, count in ranges:
        if _invalid_range(start, count, len(lines)):
            return False, "range", start
    for position, expected in context:
        if position < 1 or position > len(lines) or lines[position - 1] != expected:
            return False, "line_content", position
    return _verify_eof(source, lines, context, eof)


def _map_range(mapping, oi, ni, old_end, new_end):
    for old, new in zip(range(oi, old_end), range(ni, new_end)):
        mapping[new] = old


def _map_unchanged(mapping, os, oc, ns, nc, old_removed, new_added):
    old_unchanged = [n for n in range(os, os + oc) if n not in old_removed]
    new_unchanged = [n for n in range(ns, ns + nc) if n not in new_added]
    for old, new in zip(old_unchanged, new_unchanged):
        mapping[new] = old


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
        _map_range(mapping, oi, ni, old_start, new_start)
        _map_unchanged(mapping, os, oc, ns, nc, old_removed, new_added)
        oi = os + oc if oc else os + 1
        ni = ns + nc if nc else ns + 1
    _map_range(mapping, oi, ni, old_count + 1, new_count + 1)
    return mapping


def _identity(f):
    return (
        f.get("code"),
        f.get("line"),
        f.get("column"),
        f.get("message"),
        f.get("evidence"),
    )


def _entry_source(entry, expected, supplied):
    if not isinstance(entry, dict) or set(entry) - {
        "path",
        "source",
        "previous_source",
        "language",
    }:
        raise InputError("Unexpected changed review entry fields")
    path = entry.get("path")
    if not isinstance(path, str) or path not in expected or path in supplied:
        raise InputError("Entry path must uniquely match a nondeleted new diff path")
    language = entry.get("language", infer(path))
    if not isinstance(language, str) or language not in LANGUAGES:
        raise InputError("Unsupported language")
    return path


def _source_bytes(entry):
    source, before = entry.get("source"), entry.get("previous_source")
    if not isinstance(source, str) or (
        before is not None and not isinstance(before, str)
    ):
        raise InputError(
            "Each entry requires full source text; previous_source is optional text"
        )
    total = 0
    for value in (source, before):
        if value is not None:
            bounded(value, name="source")
            total += len(value.encode("utf-8"))
    return total


def _validate_entries(files, entries):
    expected = {f.path: f for f in files if f.new != "/dev/null"}
    if not isinstance(entries, list) or len(entries) > MAX_FILES:
        raise InputError("entries must be a bounded list")
    supplied = {}
    total = 0
    for entry in entries:
        path = _entry_source(entry, expected, supplied)
        total += _source_bytes(entry)
        if total > MAX_TOTAL:
            raise InputError("Combined source exceeds 1 MiB")
        supplied[path] = entry
    return supplied


def _baseline(file, entry, source, row, config_toml):
    if entry.get("previous_source") is None or file.old == "/dev/null":
        return set(), {}
    before = entry["previous_source"]
    old_valid, _, bad_line = _verify_context(
        before, file.old_context, file.old_ranges, file.old_eof
    )
    if not old_valid:
        row.update(baseline_coverage="context_mismatch", baseline_context_line=bad_line)
        return set(), {}
    try:
        prior = review_source(
            before, file.old, entry.get("language"), config_toml, complete=True
        )
    except InputError:
        row["baseline_coverage"] = "unknown_input_limit"
        return set(), {}
    if (
        prior["syntax_ok"] is not True
        or prior["original_finding_count"] >= MAX_FINDINGS
    ):
        row["baseline_coverage"] = "unknown_or_incomplete"
        return set(), {}
    old_lines = bounded(before, name="baseline")
    new_lines = bounded(source, name="source")
    mapping = _line_mapping(len(old_lines), len(new_lines), file)
    if not _matching_baseline(old_lines, new_lines, mapping, file):
        row["baseline_coverage"] = "context_mismatch"
        return set(), {}
    row["baseline_coverage"] = "checked_complete"
    return {
        _identity(f) for f in prior["findings"] + prior["suppressed_findings"]
    }, mapping


def _matching_baseline(old_lines, new_lines, mapping, file):
    return (
        len(mapping) == len(old_lines) - len(file.removed_lines)
        and len(mapping) == len(new_lines) - len(file.added_lines)
        and all(old_lines[o - 1] == new_lines[n - 1] for n, o in mapping.items())
    )


def _post_context(file, source):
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
            return False, "new_file_incomplete", None
    return valid, kind, line


def _file_row(file):
    return dict(
        path=file.path,
        change_kind=file.change_kind,
        added_lines=file.added_lines,
        coverage="unknown_missing_source",
        syntax_ok=None,
        context_validated=None,
        baseline_coverage="not_supplied",
        changed_findings=0,
        outside_changed_findings=0,
    )


def _post_review(file, entry, row, config_toml):
    if file.new == "/dev/null":
        row["coverage"] = "removed_no_post_source"
        return None
    if entry is None:
        return None
    source = entry["source"]
    valid, kind, line = _post_context(file, source)
    if not valid:
        row.update(
            coverage="context_mismatch",
            context_validated=False,
            context_issue=dict(kind=kind, line=line),
        )
        return None
    row["context_validated"] = True if file.hunks or file.old == "/dev/null" else None
    try:
        result = review_source(
            source, file.path, entry.get("language"), config_toml, complete=True
        )
    except InputError:
        row["coverage"] = "unknown_input_limit"
        return None
    row.update(
        coverage=result["coverage"],
        syntax_ok=result["syntax_ok"],
        original_finding_count=result["original_finding_count"],
        omitted_source_findings=result.get("omitted_findings", 0),
    )
    return result


def _outside_scope(f, mapping, prior_identities, row):
    old_line = mapping.get(f.get("line"))
    if old_line is not None and _identity(dict(f, line=old_line)) in prior_identities:
        return "preexisting_verified"
    if old_line is not None and row["baseline_coverage"] == "checked_complete":
        return "outside_changed_lines_newly_observed"
    return "outside_changed_lines_unverified"


def _collect(result, file, row, prior_identities, mapping, groups):
    added = set(file.added_lines)
    for f in result["findings"]:
        if f["code"] in PARSE_RULES:
            groups["changed"].append(dict(f, change_scope="file_syntax_error"))
            row["changed_findings"] += 1
        elif f.get("line") in added:
            groups["changed"].append(dict(f, change_scope="changed_line"))
            row["changed_findings"] += 1
        else:
            scope = _outside_scope(f, mapping, prior_identities, row)
            groups["outside"].append(dict(f, change_scope=scope))
            row["outside_changed_findings"] += 1
    for f in result["suppressed_findings"]:
        scope = "changed_line" if f.get("line") in added else "outside_changed_lines"
        groups["suppressed"].append(dict(f, change_scope=scope))
    groups["diagnostics"].extend(
        dict(x, path=file.path) for x in result["policy_diagnostics"]
    )


def _prioritize(items):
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


def _diff_facts(diff_findings, policy):
    for fact in diff_findings:
        _, settings = policy.for_path(fact["path"])
        active, _, _ = apply_policy([fact], {}, settings)
        for f in attach_ids(active):
            yield dict(f, change_scope="changed_line", evidence_source="diff")


def _coverage_complete(rows, groups):
    return (
        bool(rows)
        and all(
            r["coverage"] in {"checked_complete", "removed_no_post_source"}
            and r["context_validated"] is not False
            and r["baseline_coverage"] in {"not_supplied", "checked_complete"}
            and r.get("original_finding_count", 0) < MAX_FINDINGS
            for r in rows
        )
        and all(len(items) <= MAX_FINDINGS for items in groups.values())
    )


def _result(rows, groups):
    changed, outside, suppressed, diagnostics = (
        groups[k] for k in ("changed", "outside", "suppressed", "diagnostics")
    )
    coverage_complete = _coverage_complete(rows, groups)
    source_omissions = sum(r.get("omitted_source_findings", 0) for r in rows)
    statuses = {row["coverage"] for row in rows}
    return dict(
        files=rows,
        coverage_complete=coverage_complete,
        coverage_statuses=sorted(statuses),
        findings=_prioritize(changed)[:MAX_FINDINGS],
        omitted_findings=max(0, len(changed) - MAX_FINDINGS) + source_omissions,
        omitted_source_findings=source_omissions,
        outside_changed_findings=_prioritize(outside)[:MAX_FINDINGS],
        omitted_outside_findings=max(0, len(outside) - MAX_FINDINGS),
        suppressed_findings=_prioritize(suppressed)[:MAX_FINDINGS],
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


def review_changed(
    diff: str, entries: list[dict[str, Any]], config_toml: str | None = None
) -> dict:
    policy = parse_policy(config_toml)
    groups = dict(changed=[], outside=[], suppressed=[], diagnostics=[])
    if diff == "" and entries == []:
        groups["changed"] = attach_ids(no_input("")["findings"])
        return _result([], groups)
    files, diff_findings = parse_diff(diff)
    supplied = _validate_entries(files, entries)
    rows = []
    for file in files:
        row = _file_row(file)
        rows.append(row)
        entry = supplied.get(file.path)
        result = _post_review(file, entry, row, config_toml)
        if result is not None:
            prior, mapping = _baseline(file, entry, entry["source"], row, config_toml)
            _collect(result, file, row, prior, mapping, groups)
    groups["changed"].extend(_diff_facts(diff_findings, policy))
    return _result(rows, groups)
