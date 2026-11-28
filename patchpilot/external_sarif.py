"""Import metadata from an already-generated external SARIF document, without execution."""

import hashlib
import json
import re
from urllib.parse import unquote, urlsplit
from .analysis import MAX_FINDINGS, InputError, bounded, parse_diff


def _artifact_label(value):
    if (
        not isinstance(value, str)
        or not 1 <= len(value) <= 2048
        or any(ord(c) < 32 for c in value)
    ):
        return None
    try:
        parsed = urlsplit(value)
        if parsed.scheme or parsed.netloc or parsed.query or parsed.fragment:
            return None
        path = unquote(parsed.path, errors="strict")
    except (ValueError, UnicodeError):
        return None
    if (
        not path
        or len(path) > 1024
        or path.startswith(("/", "\\"))
        or any(ord(c) < 32 for c in path)
    ):
        return None
    # Match relative labels only; no filesystem traversal or normalization of unknown bases.
    if any(part in ("..", ".", "") for part in path.split("/")):
        return None
    if "\\" in path:
        return None
    return path


def import_external_sarif(sarif_text, diff=None):
    if not isinstance(sarif_text, str):
        raise InputError("External SARIF must be explicit JSON text")
    bounded(sarif_text, name="external SARIF")

    def reject_duplicate(pairs):
        out = {}
        for key, value in pairs:
            if key in out:
                raise InputError("Duplicate SARIF JSON key")
            out[key] = value
        return out

    try:
        data = json.loads(
            sarif_text,
            object_pairs_hook=reject_duplicate,
            parse_constant=lambda value: (_ for _ in ()).throw(
                InputError("Nonfinite SARIF value")
            ),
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
    match = {}
    if diff is not None:
        match = {f.path: set(f.added_lines) for f in parse_diff(diff)[0]}
    records = []
    total = 0
    for run_index, run in enumerate(data["runs"], 1):
        if not isinstance(run, dict) or not isinstance(run.get("results", []), list):
            raise InputError("Invalid SARIF run/results")
        tool = run.get("tool", {})
        driver = tool.get("driver", {}) if isinstance(tool, dict) else {}
        tool_name = driver.get("name") if isinstance(driver, dict) else None
        if not isinstance(tool_name, str) or not re.fullmatch(
            r"[A-Za-z0-9 ._:/+%-]{1,100}", tool_name
        ):
            tool_name = "unknown_external_tool"
        for result_index, item in enumerate(run.get("results", []), 1):
            total += 1
            if total > 1000:
                raise InputError("External report exceeds 1000 results")
            if not isinstance(item, dict):
                raise InputError("Invalid SARIF result")
            rule = item.get("ruleId", "unknown")
            if not isinstance(rule, str) or not re.fullmatch(
                r"[A-Za-z0-9._:/+%-]{1,120}", rule
            ):
                rule = "unknown"
            raw_level = item.get("level", "warning")
            level = (
                {
                    "error": "error",
                    "warning": "warning",
                    "note": "info",
                    "none": "unknown",
                }.get(raw_level, "unknown")
                if isinstance(raw_level, str)
                else "unknown"
            )
            locations = item.get("locations", [])
            if not isinstance(locations, list) or len(locations) > 100:
                raise InputError("Invalid SARIF locations")
            # Emit one record per finding location; preserve unresolved results when none exist.
            for location_index, loc in enumerate(locations or [None], 1):
                physical = (
                    loc.get("physicalLocation", {}) if isinstance(loc, dict) else {}
                )
                artifact = (
                    physical.get("artifactLocation", {})
                    if isinstance(physical, dict)
                    else {}
                )
                region = (
                    physical.get("region", {}) if isinstance(physical, dict) else {}
                )
                path = (
                    _artifact_label(artifact.get("uri"))
                    if isinstance(artifact, dict) and "uriBaseId" not in artifact
                    else None
                )
                line = region.get("startLine") if isinstance(region, dict) else None
                if type(line) is not int or not 1 <= line <= 10**9:
                    line = None
                correlation = "unresolved"
                if path is not None and line is not None and diff is not None:
                    correlation = (
                        "changed_line"
                        if line in match.get(path, set())
                        else (
                            "outside_changed_lines"
                            if path in match
                            else "outside_supplied_diff"
                        )
                    )
                identity = json.dumps(
                    [
                        tool_name,
                        rule,
                        path,
                        line,
                        level,
                        run_index,
                        result_index,
                        location_index,
                    ],
                    ensure_ascii=True,
                    separators=(",", ":"),
                )
                record = dict(
                    id="external-" + hashlib.sha256(identity.encode()).hexdigest()[:24],
                    provenance="external_unverified",
                    tool=tool_name,
                    rule_id=rule,
                    severity=level,
                    path=path,
                    line=line,
                    correlation=correlation,
                    run=run_index,
                    result=result_index,
                    location=location_index,
                )
                records.append(record)
                if len(records) > 2000:
                    raise InputError("External report exceeds 2000 locations")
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
