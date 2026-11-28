"""Reproducible PatchPilot synthetic edit-review benchmark; no workspace discovery."""

from __future__ import annotations

import argparse
import difflib
import hashlib
import importlib.metadata
import json
import math
import os
import platform
import re
import statistics
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any


def compact(value: Any) -> bytes:
    """Exact UTF-8 stdin payload, including its final newline."""
    return (json.dumps(value, ensure_ascii=False, separators=(",", ":")) + "\n").encode(
        "utf-8"
    )


def sha256(source: str) -> str:
    return hashlib.sha256(source.encode("utf-8")).hexdigest()


def _synthetic_python(before):
    for i in range(48):
        pieces = [
            '"""Synthetic inventory analytics module. وحدة تجريبية."""\n',
            "OPTIONS = {'priority': 3, 'active': True}\n\n",
        ]
        for j in range(20):
            pieces.append(
                f"def calculate_{j}(quantity: int, reserve: int = {j + 1}) -> int:\n"
                f'    """Apply a deterministic reserve for synthetic stock category {i}-{j}."""\n'
                "    adjusted = quantity - reserve\n"
                "    if adjusted < 0:\n"
                "        return 0\n"
                f"    return adjusted * {j + 2}\n\n"
            )
        before[f"src/module_{i:02d}.py"] = "".join(pieces)


def _synthetic_json(before):
    for i in range(8):
        value = {
            "label": f"Synthetic warehouse {i} / مستودع",
            "items": [
                {"sku": f"item-{i:02d}-{j:02d}", "quantity": j + 2, "active": True}
                for j in range(22)
            ],
        }
        content = json.dumps(value, ensure_ascii=False, indent=2) + "\n"
        if i == 0:
            # One known warning already exists before the edit and is unchanged.
            content = content.replace('"label": ', '"label": "prior",\n  "label": ', 1)
        before[f"config/warehouse_{i:02d}.json"] = content


def _synthetic_typescript(before):
    for i in range(4):
        pieces = ["// Synthetic frontend calculations\n"]
        for j in range(24):
            pieces.append(
                f"export function scale_{j}(value: number): number {{\n"
                f"  const adjusted = value * {j + 1};\n"
                f"  return Math.max(0, adjusted + {i + 2});\n"
                "}\n\n"
            )
        before[f"web/module_{i:02d}.ts"] = "".join(pieces)


def synthetic_project() -> tuple[dict[str, str], dict[str, str], list[str]]:
    """60 invented files: 48 small Python modules, 8 JSON configs, 4 TS modules."""
    before: dict[str, str] = {}
    _synthetic_python(before)
    _synthetic_json(before)
    _synthetic_typescript(before)
    after = dict(before)
    after["src/module_03.py"] = before["src/module_03.py"].replace(
        "OPTIONS = {'priority': 3, 'active': True}",
        "OPTIONS = {'priority': 3, 'priority': 4}",
        1,
    )
    after["web/module_01.ts"] = before["web/module_01.ts"].replace(
        "return Math.max(0, adjusted + 3);",
        "return Math.max(0, adjusted + 4);",
        1,
    )
    changed = sorted(p for p in before if before[p] != after[p])
    assert len(before) == 60 and len(changed) == 2
    return before, after, changed


def explicit_diff(
    before: dict[str, str], after: dict[str, str], changed: list[str]
) -> bytes:
    result = []
    for path in changed:
        result.append(f"diff --git a/{path} b/{path}\n")
        result.extend(
            difflib.unified_diff(
                before[path].splitlines(keepends=True),
                after[path].splitlines(keepends=True),
                fromfile=f"a/{path}",
                tofile=f"b/{path}",
            )
        )
    return "".join(result).encode("utf-8")


class Runner:
    def __init__(self, project: Path, python: str):
        self.project = project
        self.python = python

    def run(self, args: list[str], payload: bytes) -> tuple[dict, int, int]:
        env = os.environ.copy()
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["PYTHONPATH"] = str(self.project) + os.pathsep + env.get("PYTHONPATH", "")
        start = time.perf_counter_ns()
        result = subprocess.run(
            [self.python, "-m", "patchpilot", *args],
            input=payload,
            capture_output=True,
            cwd=self.project,
            env=env,
            timeout=120,
            check=False,
        )
        elapsed_ns = time.perf_counter_ns() - start
        if result.returncode not in (0, 1):
            raise RuntimeError(
                f"PatchPilot command {args!r} returned {result.returncode}: {result.stderr[:500]!r}"
            )
        return json.loads(result.stdout), elapsed_ns, len(result.stdout)


def summarize(values_ns: list[int]) -> dict:
    ms = [n / 1_000_000 for n in values_ns]
    return {
        "runs_ms": [round(n, 3) for n in ms],
        "median_ms": round(statistics.median(ms), 3),
        "min_ms": round(min(ms), 3),
        "p95_nearest_rank_ms": round(sorted(ms)[math.ceil(len(ms) * 0.95) - 1], 3),
    }


def payload_metrics(parts: list[bytes], tokenizer=None) -> dict:
    result = {
        "utf8_bytes": sum(len(p) for p in parts),
        "unicode_characters": sum(len(p.decode("utf-8")) for p in parts),
    }
    if tokenizer is not None:
        result["tokenizer_token_count"] = sum(
            len(tokenizer.encode(p.decode("utf-8"), disallowed_special=()))
            for p in parts
        )
    return result


def tokenizer_info(name: str | None):
    if not name:
        return None, {"status": "not_requested"}
    try:
        import tiktoken

        encoding = tiktoken.get_encoding(name)
        return encoding, {
            "status": "available",
            "package": "tiktoken",
            "package_version": importlib.metadata.version("tiktoken"),
            "encoding": name,
            "scope": "Exact encoding of each CLI stdin string, summed; no messages, API framing, or billable-token claim.",
        }
    except (ImportError, OSError, RuntimeError, ValueError) as exc:
        return None, {
            "status": "unavailable",
            "requested_encoding": name,
            "exception_type": type(exc).__name__,
        }


def near_limit_json(runner: Runner, out: Path, repeats: int, warmups: int) -> dict:
    """Valid structured JSON just below PatchPilot's documented 256 KiB input cap."""
    target = 256 * 1024 - 256
    document = {
        "items": [
            {
                "sku": f"synthetic-{i:04d}",
                "quantity": i % 35,
                "description": "inventory sample " * 7,
            }
            for i in range(1200)
        ],
        "padding": "",
    }
    initial = compact(document)
    if len(initial) > target:
        raise RuntimeError("Near-limit fixture unexpectedly exceeds target.")
    document["padding"] = "x" * (target - len(initial))
    payload = compact(document)
    assert len(payload) == target
    (out / "near-limit.json").write_bytes(payload)
    timings = []
    response = {}
    response_size = 0
    for i in range(warmups + repeats):
        response, elapsed, response_size = runner.run(
            ["json", "--path", "near-limit.json"], payload
        )
        assert response.get("syntax_ok") is True and not response["findings"]
        if i >= warmups:
            timings.append(elapsed)
    (out / "near-limit-output.json").write_bytes(compact(response))
    return {
        "kind": "Synthetic valid JSON: 1,200 inventory objects plus deterministic padding",
        "input_utf8_bytes": len(payload),
        "documented_cap_bytes": 256 * 1024,
        "cap_utilization_percent": round(100 * len(payload) / (256 * 1024), 3),
        "response_utf8_bytes": response_size,
        "syntax_ok": True,
        "findings": 0,
        "repeats": repeats,
        "warmups": warmups,
        "wall_time": summarize(timings),
        "timing_scope": "End-to-end CLI JSON review, including subprocess startup and response serialization; no project code execution.",
    }


def compare_open(report: dict) -> set[tuple]:
    return {
        (f["id"], f["code"], f["path"], f.get("line"), f.get("column"))
        for f in report.get("open_findings", [])
    }


def source_identity(project: Path) -> str:
    h = hashlib.sha256()
    for p in sorted((project / "patchpilot").glob("*.py")):
        h.update(p.name.encode("utf-8") + b"\0" + p.read_bytes() + b"\0")
    return h.hexdigest()


def labeled_checks(runner: Runner, cases_path: Path) -> dict:
    cases = json.loads(cases_path.read_text(encoding="utf-8"))
    observations = []
    total_expected = total_missing = total_unexpected = total_matched = 0
    for case in cases:
        result, _, _ = runner.run(case["args"], case["source"].encode("utf-8"))
        expected = Counter((x["code"], x["line"]) for x in case["expected"])
        found = Counter((x["code"], x.get("line")) for x in result.get("findings", []))
        missing = list((expected - found).elements())
        unexpected = list((found - expected).elements())
        matched = sum((expected & found).values())
        total_expected += sum(expected.values())
        total_matched += matched
        total_missing += len(missing)
        total_unexpected += len(unexpected)
        observations.append(
            {
                "name": case["name"],
                "synthetic": True,
                "expected": case["expected"],
                "observed": [
                    {
                        "code": x["code"],
                        "line": x.get("line"),
                        "severity": x["severity"],
                    }
                    for x in result.get("findings", [])
                ],
                "missing": [{"code": code, "line": line} for code, line in missing],
                "unexpected": [
                    {"code": code, "line": line} for code, line in unexpected
                ],
                "exact_match": not missing and not unexpected,
                "syntax_ok": result.get("syntax_ok"),
                "coverage": result.get("coverage"),
            }
        )
    return {
        "dataset": "Hand-labeled synthetic fixtures selected to exercise documented ordinary correctness/maintainability rules and clean controls, not a random or real-world project sample.",
        "fixtures": len(cases),
        "exact_match_fixtures": sum(x["exact_match"] for x in observations),
        "expected_observations": total_expected,
        "matched_observations": total_matched,
        "missing_observations": total_missing,
        "unexpected_observations": total_unexpected,
        "results": observations,
    }


def _arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--project-dir",
        type=Path,
        required=True,
        help="Exact PatchPilot checkout; no repository discovery",
    )
    parser.add_argument(
        "--out",
        type=Path,
        required=True,
        help="Directory for request payloads and measured results",
    )
    parser.add_argument(
        "--python",
        default=sys.executable,
        help="Python executable with project dependencies installed",
    )
    parser.add_argument("--repeats", type=int, default=11)
    parser.add_argument("--warmups", type=int, default=2)
    parser.add_argument(
        "--tokenizer", help="Optional installed tiktoken encoding, e.g. o200k_base"
    )
    parser.add_argument(
        "--source-ref",
        default="local checkout",
        help="Source revision label supplied by caller",
    )
    args = parser.parse_args()
    if args.repeats < 3 or args.warmups < 0:
        parser.error("Use at least 3 repeats and nonnegative warmups")
    return args


def _prepare_inputs(runner, out):
    before, after, changed = synthetic_project()
    diff = explicit_diff(before, after, changed)

    def entries(files):
        return [{"path": p, "source": source} for p, source in sorted(files.items())]

    baseline = compact({"entries": entries(before), "complete_snapshot": True})
    full = compact({"entries": entries(after), "complete_snapshot": True})
    prior, baseline_ns, baseline_response_size = runner.run(["snapshot"], baseline)
    incremental = compact(
        {
            "entries": [
                (
                    {"path": p, "source": after[p]}
                    if p in changed
                    else {"path": p, "digest": sha256(after[p])}
                )
                for p in sorted(after)
            ],
            "complete_snapshot": True,
            "previous_manifest": prior["manifest"],
            "previous_findings": prior["open_findings"],
        }
    )
    inputs = {
        "baseline.json": baseline,
        "full.json": full,
        "incremental.json": incremental,
        "change.diff": diff,
    }
    for filename, payload in inputs.items():
        (out / filename).write_bytes(payload)
    (out / "baseline-output.json").write_bytes(compact(prior))
    return (
        before,
        after,
        changed,
        diff,
        baseline,
        full,
        prior,
        baseline_ns,
        baseline_response_size,
        incremental,
    )


def _measure(args, runner, out, paths, diff):
    timings: dict[str, list[int]] = {k: [] for k in paths}
    result_report = {}
    diff_report = {}
    response_sizes = {}
    for iteration in range(args.warmups + args.repeats):
        order = list(paths) if iteration % 2 == 0 else list(reversed(paths))
        for name in order:
            snapshot_report, snapshot_ns, snapshot_size = runner.run(
                ["snapshot"], paths[name]
            )
            change_report, diff_ns, diff_size = runner.run(["diff"], diff)
            if iteration >= args.warmups:
                timings[name].append(snapshot_ns + diff_ns)
            result_report[name] = snapshot_report
            diff_report[name] = change_report
            response_sizes[name] = snapshot_size + diff_size
    for name, report in result_report.items():
        (out / f"{name}-output.json").write_bytes(compact(report))
    (out / "diff-output.json").write_bytes(compact(diff_report["full"]))
    return timings, result_report, diff_report, response_sizes


def _verify_equivalence(
    before, after, changed, prior, full_report, incremental_report, diff_report
):
    assert prior["checked_files"] == len(before), "baseline did not check all files"
    assert full_report["checked_files"] == len(
        after
    ), "full path did not check all files"
    assert incremental_report["checked_files"] == len(
        changed
    ), "incremental path did not check exactly the edited files"
    assert (
        len(full_report["manifest"])
        == len(incremental_report["manifest"])
        == len(after)
    )
    assert (
        full_report["manifest"] == incremental_report["manifest"]
    ), "identity scope differs between paths"
    assert compare_open(full_report) == compare_open(
        incremental_report
    ), "open findings differ"
    assert (
        diff_report["full"] == diff_report["incremental"]
    ), "the common diff changed between paths"
    assert all(
        f.get("syntax_ok") is True for f in full_report["files"]
    ), "synthetic project syntax/parser coverage failed"
    for f in incremental_report["files"]:
        if f["path"] in changed:
            assert f["status"] == "changed" and f.get("syntax_ok") is True
        else:
            assert f["status"] == "unchanged" and f["coverage"] == "not_rechecked"


def _summarize_paths(paths, tokenizer, diff, response_sizes, result_report, timings):
    measured = {
        name: {
            "snapshot": payload_metrics([payload], tokenizer),
            "same_diff": payload_metrics([diff], tokenizer),
            "total_input": payload_metrics([payload, diff], tokenizer),
            "response_utf8_bytes": response_sizes[name],
            "snapshot_checked_files": result_report[name]["checked_files"],
            "open_findings": len(result_report[name]["open_findings"]),
            "wall_time": summarize(timings[name]),
        }
        for name, payload in paths.items()
    }
    return measured


def _workload(after, changed, diff_report, full_report):
    return {
        "synthetic": True,
        "files": len(after),
        "languages": dict(Counter(p.rsplit(".", 1)[1] for p in after)),
        "changed_files": changed,
        "unmodified_files": len(after) - len(changed),
        "full_source_utf8_bytes": sum(
            len(source.encode("utf-8")) for source in after.values()
        ),
        "changed_source_utf8_bytes": sum(
            len(after[p].encode("utf-8")) for p in changed
        ),
        "diff_totals": diff_report["full"]["totals"],
        "open_findings_match": True,
        "full_and_incremental_manifests_equal": True,
        "same_diff_results_match": True,
        "open_findings": [
            {k: f.get(k) for k in ("id", "code", "path", "line", "column")}
            for f in full_report["open_findings"]
        ],
    }


def main() -> None:
    args = _arguments()
    project = args.project_dir.resolve()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    version = re.search(
        r'^version\s*=\s*"([^"]+)"',
        (project / "pyproject.toml").read_text(encoding="utf-8"),
        re.MULTILINE,
    )
    if not version:
        raise RuntimeError("PatchPilot pyproject.toml version not found")
    runner = Runner(project, args.python)
    (
        before,
        after,
        changed,
        diff,
        baseline,
        full,
        prior,
        baseline_ns,
        baseline_response_size,
        incremental,
    ) = _prepare_inputs(runner, out)
    paths = {"full": full, "incremental": incremental}
    timings, result_report, diff_report, response_sizes = _measure(
        args, runner, out, paths, diff
    )
    full_report, incremental_report = (
        result_report["full"],
        result_report["incremental"],
    )
    _verify_equivalence(
        before, after, changed, prior, full_report, incremental_report, diff_report
    )
    tokenizer, token_info = tokenizer_info(args.tokenizer)
    measured = _summarize_paths(
        paths, tokenizer, diff, response_sizes, result_report, timings
    )
    a = measured["full"]["total_input"]
    b = measured["incremental"]["total_input"]
    reduction = {k: round(100 * (a[k] - b[k]) / a[k], 3) for k in a}
    baseline_metrics = {
        "input": payload_metrics([baseline], tokenizer),
        "single_cold_wall_ms": round(baseline_ns / 1_000_000, 3),
        "response_utf8_bytes": baseline_response_size,
        "checked_files": prior["checked_files"],
        "open_findings": len(prior["open_findings"]),
    }
    python_version = subprocess.run(
        [args.python, "-c", "import platform;print(platform.python_version())"],
        capture_output=True,
        check=True,
        text=True,
    ).stdout.strip()
    labels = labeled_checks(runner, Path(__file__).with_name("labeled-fixtures.json"))
    near_limit = near_limit_json(runner, out, args.repeats, args.warmups)
    result = {
        "patchpilot_version": version.group(1),
        "source_ref": args.source_ref,
        "source_python_files_sha256": source_identity(project),
        "environment": {
            "python": python_version,
            "os": platform.system(),
            "architecture": platform.machine(),
        },
        "workload": _workload(after, changed, diff_report, full_report),
        "baseline_one_time": baseline_metrics,
        "measurement": {
            "repeats_per_path": args.repeats,
            "warmups_per_path": args.warmups,
            "order": "Alternating full/incremental order each iteration",
            "timing_scope": "Sum of end-to-end local CLI subprocess wall times for snapshot and identical diff, including process startup and response serialization. Input construction and JSON result parsing outside timer.",
            "input_scope": "Exact UTF-8 stdin payloads, including final JSON newline; both paths send the identical diff; incremental includes complete digest inventory, previous manifest, and previous open findings.",
            "tokenizer": token_info,
        },
        "full": measured["full"],
        "incremental": measured["incremental"],
        "steady_state_input_reduction_percent": reduction,
        "median_wall_speedup_full_divided_by_incremental": round(
            measured["full"]["wall_time"]["median_ms"]
            / measured["incremental"]["wall_time"]["median_ms"],
            3,
        ),
        "labeled_synthetic_checks": labels,
        "near_limit_json": near_limit,
        "limitations": [
            "Synthetic deterministic workload; not representative of arbitrary repositories or model prompts.",
            "Initial full baseline/manifest is a one-time additional cost, shown separately; incremental reuses caller-retained manifest and findings.",
            "Unchanged files are not freshly analyzed; digest equality and a prior review stamp do not establish correctness.",
            "Creating and refreshing a real project's digests, reading files, transport framing, tool schemas, output tokens and agent reasoning are not included in input-token measurements.",
            "Runtime is local machine-specific CLI latency, not model latency or network latency. No project tests executed and no billable/provider cost measured.",
            "Hand-labeled fixtures are targeted synthetic cases; counts do not establish real-world precision, recall, or a false-positive rate.",
        ],
    }
    (out / "results.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(
        json.dumps(
            {
                "version": result["patchpilot_version"],
                "workload": result["workload"],
                "baseline": baseline_metrics,
                "measurement": result["measurement"],
                "full": measured["full"],
                "incremental": measured["incremental"],
                "steady_state_input_reduction_percent": reduction,
                "median_wall_speedup_full_divided_by_incremental": result[
                    "median_wall_speedup_full_divided_by_incremental"
                ],
                "labeled_checks": {k: v for k, v in labels.items() if k != "results"},
                "near_limit_json": near_limit,
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
