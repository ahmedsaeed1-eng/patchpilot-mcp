"""Reproduce the fixed benign maintainability fixture comparison."""

from pathlib import Path
import hashlib
import json
import os
import subprocess
import tempfile

from patchpilot.changed import review_source

HERE = Path(__file__).resolve().parent
RULES = {
    "PatchPilot": {
        "MUTABLE_DEFAULT": "mutable_default",
        "BARE_EXCEPT": "bare_except",
        "DUPLICATE_LITERAL_KEY": "duplicate_literal_key",
        "POSSIBLY_UNUSED_IMPORT": "unused_import",
    },
    "Ruff": {
        "B006": "mutable_default",
        "E722": "bare_except",
        "F601": "duplicate_literal_key",
        "F401": "unused_import",
    },
    "Semgrep": {
        "comparison-mutable-list-default": "mutable_default",
        "comparison-mutable-dict-default": "mutable_default",
        "comparison-bare-except": "bare_except",
    },
}


def read_cases():
    return json.loads((HERE / "cases.json").read_text(encoding="utf-8"))


def fixture_files(cases, folder):
    paths = {}
    for case in cases:
        path = folder / (case["id"] + ".py")
        path.write_text(case["source"], encoding="utf-8")
        paths[case["id"]] = path
    return paths


def run_json(command, accepted):
    proc = subprocess.run(
        command, capture_output=True, text=True, check=False, timeout=60
    )
    if proc.returncode not in accepted:
        raise RuntimeError(proc.stderr or proc.stdout)
    return json.loads(proc.stdout)


def version(command):
    return subprocess.check_output([command, "--version"], text=True).strip()


def patchpilot_evidence(cases):
    reports = {
        case["id"]: review_source(
            case["source"], path=case["id"] + ".py", complete=True
        )
        for case in cases
    }
    for report in reports.values():
        if report["coverage"] != "checked_complete" or report["syntax_ok"] is not True:
            raise RuntimeError("PatchPilot did not completely review a fixture")
    return reports


def collect_ruff(command, paths):
    return {
        case: run_json(
            [
                command,
                "check",
                "--isolated",
                "--no-cache",
                "--select",
                "B006,E722,F601,F401",
                "--output-format",
                "json",
                str(path),
            ],
            {0, 1},
        )
        for case, path in paths.items()
    }


def collect_semgrep(command, paths):
    report = run_json(
        [
            command,
            "--config",
            str(HERE / "semgrep-lint.yml"),
            "--metrics=off",
            "--disable-version-check",
            "--json",
            "--no-git-ignore",
            *map(str, paths.values()),
        ],
        {0, 1},
    )
    if report["errors"]:
        raise RuntimeError("Semgrep reported fixture processing errors")
    scanned = {Path(path).stem for path in report["paths"]["scanned"]}
    if scanned != set(paths):
        raise RuntimeError("Semgrep did not process exactly the fixed fixtures")
    by_case = {case: {"results": [], "errors": []} for case in paths}
    for finding in report["results"]:
        case = Path(finding["path"]).stem
        by_case[case]["results"].append(finding)
    return by_case, report


def compact_patchpilot(report):
    return [(f["code"], f["line"]) for f in report["findings"]]


def compact_ruff(report):
    return [(f["code"], f["location"]["row"]) for f in report]


def compact_semgrep(report):
    if report["errors"]:
        raise RuntimeError("Semgrep reported fixture processing errors")
    return [
        (f["check_id"].split(".")[-1], f["start"]["line"]) for f in report["results"]
    ]


def assess_case(case, findings, mapping):
    if case["category"] not in mapping.values():
        return {"status": "not_covered", "lines": []}
    lines = [line for rule, line in findings if mapping.get(rule) == case["category"]]
    if case["issue"]:
        status = "detected" if lines else "missed"
    else:
        status = "extra" if lines else "clean"
    return {
        "status": status,
        "lines": lines,
        "expected_line_reported": case["line"] in lines if case["issue"] else None,
    }


def summarize_tool(cases, reports, tool, compact):
    by_case = {
        case["id"]: assess_case(case, compact(reports[case["id"]]), RULES[tool])
        for case in cases
    }
    counts = {
        key: sum(result["status"] == key for result in by_case.values())
        for key in ("detected", "missed", "extra", "clean", "not_covered")
    }
    return {"counts": counts, "by_case": by_case}


def collect(cases, paths):
    from patchpilot import __version__

    ruff_path = os.environ.get("RUFF_COMMAND", "ruff")
    results = {
        "PatchPilot": patchpilot_evidence(cases),
        "Ruff": collect_ruff(ruff_path, paths),
    }
    versions = {"PatchPilot": __version__, "Ruff": version(ruff_path)}
    semgrep_path = os.environ.get("SEMGREP_COMMAND")
    semgrep_raw = None
    if semgrep_path:
        results["Semgrep"], semgrep_raw = collect_semgrep(semgrep_path, paths)
        versions["Semgrep"] = semgrep_raw["version"]
    return results, versions, semgrep_raw


def build_summary(cases, reports):
    adapters = {
        "PatchPilot": compact_patchpilot,
        "Ruff": compact_ruff,
        "Semgrep": compact_semgrep,
    }
    return {
        tool: summarize_tool(cases, items, tool, adapters[tool])
        for tool, items in reports.items()
    }


def main():
    cases = read_cases()
    with tempfile.TemporaryDirectory(prefix="patchpilot-lint-fixtures-") as directory:
        paths = fixture_files(cases, Path(directory))
        reports, versions, semgrep_raw = collect(cases, paths)
        summary = build_summary(cases, reports)
    evidence = {
        "dataset_sha256": hashlib.sha256(
            (HERE / "cases.json").read_bytes()
        ).hexdigest(),
        "versions": versions,
        "summary": summary,
        "raw": reports,
        "semgrep_full_response": semgrep_raw,
    }
    print(json.dumps(evidence, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
