"""Import metadata from an already-generated external SARIF document, without execution."""

import hashlib
import json
import re
from urllib.parse import unquote, urlsplit
from .analysis import MAX_FINDINGS, InputError, bounded, parse_diff


def _valid_relative_path(path):
    # Match relative labels only; no filesystem traversal or normalization of unknown bases.
    return (
        bool(path)
        and len(path) <= 1024
        and not path.startswith(("/", "\\"))
        and not any(ord(c) < 32 for c in path)
        and not any(part in ("..", ".", "") for part in path.split("/"))
        and "\\" not in path
    )


def _decode_label(value):
    try:
        parsed = urlsplit(value)
        if parsed.scheme or parsed.netloc or parsed.query or parsed.fragment:
            return None
        return unquote(parsed.path, errors="strict")
    except (ValueError, UnicodeError):
        return None


def _artifact_label(value):
    if (
        not isinstance(value, str)
        or not 1 <= len(value) <= 2048
        or any(ord(c) < 32 for c in value)
    ):
        return None
    path = _decode_label(value)
    if path is not None and _valid_relative_path(path):
        return path
    return None


def _reject_duplicate(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise InputError("Duplicate SARIF JSON key")
        out[key] = value
    return out


def _reject_nonfinite(value):
    raise InputError("Nonfinite SARIF value")


def _read_runs(sarif_text):
    if not isinstance(sarif_text, str):
        raise InputError("External SARIF must be explicit JSON text")
    bounded(sarif_text, name="external SARIF")
    try:
        data = json.loads(
            sarif_text,
            object_pairs_hook=_reject_duplicate,
            parse_constant=_reject_nonfinite,
        )
    except (ValueError, RecursionError) as exc:
        raise InputError("Invalid SARIF JSON") from exc
    if (
        not isinstance(data, dict)
        or data.get("version") != "2.1.0"
        or not isinstance(data.get("runs"), list)
        or len(data["runs"]) > 50
    ):
        raise InputError("Expected bounded SARIF 2.1.0 runs array")
    return data["runs"]


def _obj_field(value, field, default=None):
    return value.get(field, default) if isinstance(value, dict) else default


def _tool_name(run):
    tool = run.get("tool", {})
    driver = _obj_field(tool, "driver", {})
    tool_name = _obj_field(driver, "name")
    if not isinstance(tool_name, str) or not re.fullmatch(
        r"[A-Za-z0-9 ._:/+%-]{1,100}", tool_name
    ):
        return "unknown_external_tool"
    return tool_name


def _result_metadata(item):
    if not isinstance(item, dict):
        raise InputError("Invalid SARIF result")
    rule = item.get("ruleId", "unknown")
    if not isinstance(rule, str) or not re.fullmatch(
        r"[A-Za-z0-9._:/+%-]{1,120}", rule
    ):
        rule = "unknown"
    raw_level = item.get("level", "warning")
    levels = {"error": "error", "warning": "warning", "note": "info", "none": "unknown"}
    level = (
        levels.get(raw_level, "unknown") if isinstance(raw_level, str) else "unknown"
    )
    locations = item.get("locations", [])
    if not isinstance(locations, list) or len(locations) > 100:
        raise InputError("Invalid SARIF locations")
    return rule, level, locations


def _location_metadata(loc):
    physical = _obj_field(loc, "physicalLocation", {})
    artifact = _obj_field(physical, "artifactLocation", {})
    region = _obj_field(physical, "region", {})
    path = (
        _artifact_label(artifact.get("uri"))
        if isinstance(artifact, dict) and "uriBaseId" not in artifact
        else None
    )
    line = _obj_field(region, "startLine")
    if type(line) is not int or not 1 <= line <= 10**9:
        line = None
    return path, line


def _correlation(path, line, match):
    if path is None or line is None or match is None:
        return "unresolved"
    if line in match.get(path, set()):
        return "changed_line"
    if path in match:
        return "outside_changed_lines"
    return "outside_supplied_diff"


def _record(tool_name, rule, level, loc, indices, match):
    path, line = _location_metadata(loc)
    run_index, result_index, location_index = indices
    identity = json.dumps(
        [tool_name, rule, path, line, level, run_index, result_index, location_index],
        ensure_ascii=True,
        separators=(",", ":"),
    )
    return dict(
        id="external-" + hashlib.sha256(identity.encode()).hexdigest()[:24],
        provenance="external_unverified",
        tool=tool_name,
        rule_id=rule,
        severity=level,
        path=path,
        line=line,
        correlation=_correlation(path, line, match),
        run=run_index,
        result=result_index,
        location=location_index,
    )


def _result_records(tool_name, item, run_index, result_index, match):
    rule, level, locations = _result_metadata(item)
    # Emit one record per finding location; preserve unresolved results when none exist.
    for location_index, loc in enumerate(locations or [None], 1):
        yield _record(
            tool_name,
            rule,
            level,
            loc,
            (run_index, result_index, location_index),
            match,
        )


def _normalize_runs(runs, match):
    records = []
    total = 0
    for run_index, run in enumerate(runs, 1):
        if not isinstance(run, dict) or not isinstance(run.get("results", []), list):
            raise InputError("Invalid SARIF run/results")
        tool_name = _tool_name(run)
        for result_index, item in enumerate(run.get("results", []), 1):
            total += 1
            if total > 1000:
                raise InputError("External report exceeds 1000 results")
            for record in _result_records(
                tool_name, item, run_index, result_index, match
            ):
                records.append(record)
                if len(records) > 2000:
                    raise InputError("External report exceeds 2000 locations")
    return records, total


def import_external_sarif(sarif_text, diff=None):
    runs = _read_runs(sarif_text)
    match = None
    if diff is not None:
        match = {f.path: set(f.added_lines) for f in parse_diff(diff)[0]}
    records, total = _normalize_runs(runs, match)
    order = {"error": 0, "warning": 1, "info": 2, "unknown": 3}
    rows = sorted(
        records,
        key=lambda x: (order[x["severity"]], x["path"] or "", x["line"] or 0, x["id"]),
    )
    return dict(
        findings=rows[:MAX_FINDINGS],
        omitted_findings=max(0, len(rows) - MAX_FINDINGS),
        supplied_result_count=total,
        normalized_locations=len(rows),
        unresolved_count=sum(x["correlation"] == "unresolved" for x in rows),
        limitations=[
            "Caller-provided external metadata is unverified; no scanner or external result validity check was performed.",
            "Only relative artifact labels and start-line coordinates are correlated with the explicitly supplied diff.",
            "Messages, descriptions, embedded code, instructions, fixes, links, and external artifacts are ignored.",
            "All unmatched/unresolved findings remain in the report subject to the explicit cap.",
        ],
    )
