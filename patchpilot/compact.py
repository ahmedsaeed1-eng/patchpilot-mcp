"""Compact projections of explicit review results; never imply omitted data is clean."""

from .analysis import InputError, MAX_FINDINGS, MAX_FILES
from .snapshot import normalize_finding

UNKNOWN_STATUS = {
    "unknown_missing_source",
    "unknown_empty_input",
    "checked_incomplete_findings",
    "unknown_unsupported_language",
    "unknown_input_limit",
    "unknown_parser_unavailable",
    "unknown_digest_only",
    "context_mismatch",
    "not_checked",
    "not_rechecked",
}
ALLOWED_STATUS = UNKNOWN_STATUS | {
    "checked_complete",
    "checked_fragment",
    "removed_no_post_source",
    "grammar_checked",
}


def _count(value):
    if type(value) is not int or not 0 <= value <= 1000000:
        raise InputError("Invalid bounded report count")
    return value


def _nullable_bool(value):
    if value is not None and type(value) is not bool:
        raise InputError("Invalid report boolean")
    return value


def _metadata(report):
    original_count = _count(report.get("original_finding_count", 0))
    omitted_policy = _count(report.get("omitted_policy_diagnostics", 0))
    policy = report.get("policy_diagnostics", [])
    if (
        not isinstance(policy, list)
        or len(policy) > 6000
        or any(not isinstance(x, dict) for x in policy)
    ):
        raise InputError("Invalid policy diagnostics")
    _nullable_bool(report.get("coverage_complete"))
    _nullable_bool(report.get("syntax_ok"))
    return original_count, omitted_policy, policy


def _display_suppression(row, original, field):
    suppression = original.get("suppression")
    if (
        field == "suppressed_findings"
        and isinstance(suppression, dict)
        and isinstance(suppression.get("kind"), str)
        and suppression.get("kind") in {"inline", "config"}
        and isinstance(suppression.get("reason"), str)
        and len(suppression["reason"]) <= 200
    ):
        row["suppression"] = dict(
            kind=suppression["kind"], reason=suppression["reason"]
        )


def _display(f, original, field):
    row = {
        k: f[k]
        for k in (
            "id",
            "code",
            "severity",
            "evidence",
            "path",
            "line",
            "recommendation",
        )
    }
    if "column" in f:
        row["column"] = f["column"]
    for key in ("state", "change_scope"):
        if isinstance(original.get(key), str) and original.get(key) in {
            "current",
            "carried_unknown",
            "carried_unchanged",
            "file_syntax_error",
            "changed_line",
            "preexisting_verified",
            "outside_changed_lines_unverified",
            "outside_changed_lines_newly_observed",
            "outside_changed_lines",
        }:
            row[key] = original[key]
    _display_suppression(row, original, field)
    return row


def _normalized_group(raw):
    normalized = []
    counts = {"error": 0, "warning": 0, "info": 0}
    for item in raw:
        f = normalize_finding(item)
        counts[f["severity"]] += 1
        normalized.append((f, item))
    normalized.sort(
        key=lambda pair: (
            {"error": 0, "warning": 1, "info": 2}[pair[0]["severity"]],
            pair[0]["path"],
            pair[0]["line"] or 0,
            pair[0]["id"],
        )
    )
    return normalized, counts


def _group(report, field, max_findings):
    raw = report.get(field, [])
    if not isinstance(raw, list) or len(raw) > MAX_FINDINGS:
        raise InputError("Finding groups exceed supported bounds")
    omitted_name = {
        "findings": "omitted_findings",
        "open_findings": "omitted_open_findings",
        "outside_changed_findings": "omitted_outside_findings",
        "suppressed_findings": "omitted_suppressed_findings",
    }[field]
    omitted = report.get(omitted_name, 0)
    if type(omitted) is not int or not 0 <= omitted <= 100000:
        raise InputError("Invalid omitted-finding count")
    normalized, counts = _normalized_group(raw)
    shown = []
    for f, original in normalized[:max_findings]:
        shown.append(_display(f, original, field))
    hidden = normalized[max_findings:]
    group = dict(
        counts=counts,
        shown=shown,
        hidden_known=len(hidden),
        hidden_errors=sum(f["severity"] == "error" for f, _ in hidden),
        hidden_warnings=sum(f["severity"] == "warning" for f, _ in hidden),
        source_omitted_unknown_severity=omitted,
    )
    return group, [f for f, _ in normalized]


def _baseline_state(f):
    baseline = f.get("baseline_coverage")
    if baseline is not None and (
        not isinstance(baseline, str)
        or baseline not in ALLOWED_STATUS | {"not_supplied", "unknown_or_incomplete"}
    ):
        raise InputError("Invalid baseline coverage state")
    return baseline


def _coverage_row(f):
    if not isinstance(f, dict):
        raise InputError("Invalid coverage record")
    path = f.get("path")
    if not isinstance(path, str) or len(path) > 1024:
        raise InputError("Invalid coverage path")
    state = f.get("coverage", "not_checked")
    if state is None:
        state = "not_checked"
    if not isinstance(state, str) or state not in ALLOWED_STATUS:
        raise InputError("Unsupported coverage state")
    baseline = _baseline_state(f)
    return dict(
        path=path,
        coverage=state,
        syntax_ok=_nullable_bool(f.get("syntax_ok")),
        context_validated=_nullable_bool(f.get("context_validated")),
        baseline_coverage=baseline,
    )


def _coverage_unknown(item):
    return (
        item["coverage"] in UNKNOWN_STATUS
        or item["coverage"] == "checked_fragment"
        or item.get("baseline_coverage")
        in {"context_mismatch", "unknown_or_incomplete", "unknown_input_limit"}
        or item.get("context_validated") is False
    )


def _single_source_coverage(report, files, coverage, unknown):
    if not files and "coverage" in report:
        item = _coverage_row(
            dict(
                path=report.get("path", ""),
                coverage=report["coverage"],
                syntax_ok=report.get("syntax_ok"),
            )
        )
        # Keep the prior source-only output shape.
        item = {k: item[k] for k in ("path", "coverage", "syntax_ok")}
        coverage.append(item)
        if _coverage_unknown(item):
            unknown.append(item["path"])


def _coverage(report, original_count):
    files = report.get("files", [])
    if not isinstance(files, list) or len(files) > 2 * MAX_FILES:
        raise InputError("Invalid coverage records")
    coverage, unknown = [], []
    for f in files:
        item = _coverage_row(f)
        coverage.append(item)
        if f.get("original_finding_count") is not None:
            original_count = max(original_count, _count(f["original_finding_count"]))
        if _coverage_unknown(item):
            unknown.append(item["path"])
    _single_source_coverage(report, files, coverage, unknown)
    return coverage, unknown, original_count


def _action(severe, incomplete, rows):
    if severe:
        return "Address reported errors first; then rerun the same bounded review."
    if incomplete:
        return "Resolve unknown or omitted coverage using explicit matching source and smaller review scopes."
    if rows:
        return "Review the highest-priority observations in context and run focused project tests."
    return "No active observations in the supplied bounded scope; verify coverage and run the relevant existing tests."


def _reported_error(report, rows, coverage):
    return (
        any(f["severity"] == "error" for f in rows)
        or any(f.get("syntax_ok") is False for f in coverage)
        or report.get("syntax_ok") is False
    )


def _report_status(
    report, groups, rows, coverage, unknown, original_count, omitted_policy
):
    omitted = sum(g["source_omitted_unknown_severity"] for g in groups.values())
    incomplete = bool(
        unknown
        or omitted
        or report.get("coverage_complete") is False
        or original_count >= MAX_FINDINGS
        or omitted_policy
    )
    severe = _reported_error(report, rows, coverage)
    return incomplete, severe


def compact_report(report: dict, max_findings: int = 20) -> dict:
    if (
        not isinstance(report, dict)
        or type(max_findings) is not int
        or not 1 <= max_findings <= 50
    ):
        raise InputError("Expected a review report and max_findings from 1 to 50")

    original_count, omitted_policy, policy = _metadata(report)
    groups, rows = {}, []
    for field in (
        "findings",
        "open_findings",
        "outside_changed_findings",
        "suppressed_findings",
    ):
        group, findings = _group(report, field, max_findings)
        groups[field] = group
        if field != "suppressed_findings":
            rows.extend(findings)
    coverage, unknown, original_count = _coverage(report, original_count)
    incomplete, severe = _report_status(
        report, groups, rows, coverage, unknown, original_count, omitted_policy
    )
    next_action = _action(severe, incomplete, rows)
    return dict(
        report_kind="compact_review",
        finding_groups=groups,
        coverage=coverage,
        unknown_coverage_paths=unknown,
        coverage_incomplete=incomplete,
        has_reported_errors=severe,
        next_action=next_action,
        policy_diagnostic_count=len(policy),
        omitted_policy_diagnostics=omitted_policy,
        limitations=[
            "Compact output is a projection; retain the full report and manifest for subsequent incremental review.",
            "Known hidden errors/warnings and unknown-severity source omissions are counted separately; no clean status is inferred.",
        ],
    )
