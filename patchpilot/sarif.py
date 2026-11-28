"""Export ordinary review findings as SARIF 2.1.0 without file or network I/O."""

from urllib.parse import quote
from .analysis import InputError, MAX_FINDINGS
from .snapshot import normalize_finding, attach_ids


def export_sarif(findings: list[dict]) -> dict:
    if not isinstance(findings, list) or len(findings) > MAX_FINDINGS:
        raise InputError(f"SARIF accepts at most {MAX_FINDINGS} findings")
    records = attach_ids([normalize_finding(f) for f in findings])
    rules = {}
    results = []
    levels = {"error": "error", "warning": "warning", "info": "note"}
    for f in records:
        code = f["code"]
        rules.setdefault(
            code,
            {
                "id": code,
                "shortDescription": {"text": code.replace("_", " ").title()},
                "defaultConfiguration": {"level": levels[f["severity"]]},
            },
        )
        item = dict(
            ruleId=code,
            level=levels[f["severity"]],
            message={"text": f["message"]},
            partialFingerprints={"patchpilotIdentity/v1": f["id"]},
            properties={
                "evidence": f["evidence"],
                "recommendation": f["recommendation"],
            },
        )
        if f["path"]:
            physical = {"artifactLocation": {"uri": quote(f["path"], safe="/")}}
            if f["line"] is not None:
                physical["region"] = {"startLine": f["line"]}
                if "column" in f:
                    physical["region"]["startColumn"] = f["column"]
            item["locations"] = [{"physicalLocation": physical}]
        results.append(item)
    return {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "PatchPilot MCP",
                        "version": "0.4.2",
                        "informationUri": "https://github.com/ahmedsaeed1-eng/patchpilot-mcp",
                        "rules": [rules[k] for k in sorted(rules)],
                    }
                },
                "results": results,
            }
        ],
    }
