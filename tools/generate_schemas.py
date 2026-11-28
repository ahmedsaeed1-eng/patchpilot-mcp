"""Generate versioned public result contracts; no network required."""

import argparse
import json
from pathlib import Path

S = {"type": "string"}
NONNEG = {"type": "integer", "minimum": 0}
N = {"type": ["integer", "null"], "minimum": 1}
B = {"type": "boolean"}
NB = {"type": ["boolean", "null"]}
NS = {"type": ["string", "null"]}


def ref(name):
    return {"$ref": f"#/$defs/{name}"}


def arr(value):
    return {"type": "array", "items": value}


def obj(properties, required=None, *, additional=True):
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties if required is None else required),
        "additionalProperties": additional,
    }


def enum(*values):
    return {"enum": list(values)}


FINDING = obj(
    {
        "id": {"type": "string", "pattern": "^pp-[0-9a-f]{24}$"},
        "code": S,
        "severity": enum("error", "warning", "info"),
        "evidence": enum("fact", "heuristic"),
        "path": S,
        "line": N,
        "column": {"type": "integer", "minimum": 1},
        "message": S,
        "recommendation": S,
        "state": enum("current", "carried_unchanged", "carried_unknown"),
        "change_scope": S,
        "original_severity": enum("error", "warning", "info"),
        "suppression": obj({"kind": enum("inline", "config"), "reason": S}),
    },
    ["id", "code", "severity", "evidence", "path", "line", "message", "recommendation"],
)
BASIC = {
    "findings": arr(ref("Finding")),
    "limitations": arr(S),
}
DIFF_FILE = obj(
    {
        "path": S,
        "old_path": S,
        "new_path": S,
        "added": NONNEG,
        "removed": NONNEG,
        "hunks": NONNEG,
        "added_lines": arr(NONNEG),
        "removed_lines": arr(NONNEG),
        "change_kind": S,
        "old_mode": NS,
        "new_mode": NS,
    }
)
SOURCE_BASE = {
    "path": S,
    "syntax_ok": NB,
    "lines": NONNEG,
    "omitted_findings": NONNEG,
    **BASIC,
}
POLICY_DIAGNOSTIC = obj(
    {"line": NONNEG, "code": S, "reason": S}, ["line", "code", "reason"]
)
SOURCE = obj(
    {
        **SOURCE_BASE,
        "language": S,
        "coverage": S,
        "suppressed_findings": arr(ref("Finding")),
        "policy_diagnostics": arr(POLICY_DIAGNOSTIC),
        "original_finding_count": NONNEG,
    }
)
MANIFEST = obj(
    {
        "path": S,
        "digest": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
        "language": S,
        "complete": B,
        "start_line": NONNEG,
        "reviewed": B,
        "review_profile": S,
    }
)
COVERAGE_FILE = obj(
    {
        "path": S,
        "coverage": S,
        "syntax_ok": NB,
        "context_validated": NB,
        "baseline_coverage": S,
    },
    ["path", "coverage", "syntax_ok"],
)
EXTERNAL = obj(
    {
        "id": {"type": "string", "pattern": "^external-[0-9a-f]{24}$"},
        "provenance": {"const": "external_unverified"},
        "tool": S,
        "rule_id": S,
        "severity": enum("error", "warning", "info", "unknown"),
        "path": NS,
        "line": N,
        "correlation": enum(
            "changed_line",
            "outside_changed_lines",
            "outside_supplied_diff",
            "unresolved",
        ),
        "run": NONNEG,
        "result": NONNEG,
        "location": NONNEG,
    }
)
COMPACT_GROUP = obj(
    {
        "counts": obj({"error": NONNEG, "warning": NONNEG, "info": NONNEG}),
        "shown": arr(
            obj(
                {
                    "id": S,
                    "code": S,
                    "severity": S,
                    "evidence": S,
                    "path": S,
                    "line": N,
                    "recommendation": S,
                }
            )
        ),
        "hidden_known": NONNEG,
        "hidden_errors": NONNEG,
        "hidden_warnings": NONNEG,
        "source_omitted_unknown_severity": NONNEG,
    }
)
DEFS = {
    "Finding": FINDING,
    "review_diff": obj(
        {
            "totals": obj(
                {"files": NONNEG, "added": NONNEG, "removed": NONNEG, "churn": NONNEG}
            ),
            "budget": obj({"changed_lines": NONNEG, "files": NONNEG, "exceeded": B}),
            "review_effort": enum("routine", "elevated"),
            "files": arr(DIFF_FILE),
            "test_paths": arr(S),
            "test_plan": arr({"type": "object"}),
            **BASIC,
            "omitted_findings": NONNEG,
        }
    ),
    "review_python": obj({**SOURCE_BASE, "functions": arr({"type": "object"})}),
    "review_json": obj(SOURCE_BASE),
    "review_javascript": obj({**SOURCE_BASE, "language": S, "coverage": S}),
    "review_source": SOURCE,
    "review_changed": obj(
        {
            "files": arr(COVERAGE_FILE),
            "coverage_complete": B,
            "coverage_statuses": arr(S),
            **BASIC,
            "omitted_findings": NONNEG,
            "omitted_source_findings": NONNEG,
            "outside_changed_findings": arr(ref("Finding")),
            "omitted_outside_findings": NONNEG,
            "suppressed_findings": arr(ref("Finding")),
            "omitted_suppressed_findings": NONNEG,
            "policy_diagnostics": arr(POLICY_DIAGNOSTIC),
            "omitted_policy_diagnostics": NONNEG,
        }
    ),
    "review_snapshot": obj(
        {
            "manifest": arr(MANIFEST),
            "complete_snapshot": B,
            "counts": obj(
                {
                    k: NONNEG
                    for k in (
                        "added",
                        "changed",
                        "unchanged",
                        "removed",
                        "omitted_unknown",
                    )
                }
            ),
            "checked_files": NONNEG,
            "files": arr(COVERAGE_FILE),
            **BASIC,
            "omitted_findings": NONNEG,
            "omitted_source_findings": NONNEG,
            "open_findings": arr(ref("Finding")),
            "omitted_open_findings": NONNEG,
            "suppressed_findings": arr(ref("Finding")),
            "omitted_suppressed_findings": NONNEG,
            "policy_diagnostics": arr(POLICY_DIAGNOSTIC),
            "omitted_policy_diagnostics": NONNEG,
        }
    ),
    "compare_call_signature": obj(
        {
            "status": enum("mismatch", "unknown", "matches_supplied_signature"),
            "reason": S,
            "language": S,
            "detail": {"type": "object"},
            "limitations": arr(S),
        }
    ),
    "import_external_sarif": obj(
        {
            "findings": arr(EXTERNAL),
            "omitted_findings": NONNEG,
            "supplied_result_count": NONNEG,
            "normalized_locations": NONNEG,
            "unresolved_count": NONNEG,
            "limitations": arr(S),
        }
    ),
    "compact_report": obj(
        {
            "report_kind": {"const": "compact_review"},
            "finding_groups": obj(
                {
                    k: COMPACT_GROUP
                    for k in (
                        "findings",
                        "open_findings",
                        "outside_changed_findings",
                        "suppressed_findings",
                    )
                }
            ),
            "coverage": arr({"type": "object"}),
            "unknown_coverage_paths": arr(S),
            "coverage_incomplete": B,
            "has_reported_errors": B,
            "next_action": S,
            "policy_diagnostic_count": NONNEG,
            "omitted_policy_diagnostics": NONNEG,
            "limitations": arr(S),
        }
    ),
    "suggest_formatting_patch": obj(
        {
            "suggestions": arr(
                obj(
                    {
                        "path": S,
                        "changed_lines": arr(NONNEG),
                        "unified_diff": S,
                        "evidence": S,
                        "action": S,
                    }
                )
            ),
            "skipped": arr(obj({"path": S, "reason": S})),
            "limitations": arr(S),
        }
    ),
    "export_sarif": obj(
        {
            "$schema": S,
            "version": {"const": "2.1.0"},
            "runs": arr(
                obj({"tool": {"type": "object"}, "results": arr({"type": "object"})})
            ),
        }
    ),
}
SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "$id": "https://github.com/ahmedsaeed1-eng/patchpilot-mcp/blob/main/schemas/tool-results-v0.4.1.json",
    "title": "PatchPilot v0.4 Public Tool Result Contracts",
    "description": "Required stable result fields; additive output fields may appear.",
    "$defs": DEFS,
}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--check", action="store_true")
    args = p.parse_args()
    path = Path(__file__).resolve().parents[1] / "schemas/tool-results-v0.4.1.json"
    rendered = json.dumps(SCHEMA, indent=2, ensure_ascii=True, sort_keys=True) + "\n"
    if args.check:
        return 0 if path.read_text(encoding="utf-8") == rendered else 1
    path.write_text(rendered, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
