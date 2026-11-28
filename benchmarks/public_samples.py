"""Review three fixed, benign, hand-labeled public commit file pairs as text only."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

from benchmark import Runner, source_identity


def git_blob_sha(data: bytes) -> str:
    return hashlib.sha1(
        b"blob " + str(len(data)).encode("ascii") + b"\0" + data
    ).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-dir", type=Path, required=True)
    parser.add_argument(
        "--samples-dir", type=Path, default=Path(__file__).with_name("public-samples")
    )
    parser.add_argument(
        "--metadata", type=Path, default=Path(__file__).with_name("public-samples.json")
    )
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--python", default=sys.executable)
    args = parser.parse_args()
    project = args.project_dir.resolve()
    runner = Runner(project, args.python)
    cases = json.loads(args.metadata.read_text(encoding="utf-8"))
    output = []
    totals = Counter()
    for case in cases:
        folder = args.samples_dir / case["id"]
        license_data = (folder / "LICENSE.txt").read_bytes()
        assert (
            git_blob_sha(license_data) == case["license_blob_sha"]
        ), "License blob mismatched"
        records = []
        for revision in ("before", "after"):
            content = (folder / f"{revision}.py").read_bytes()
            assert (
                git_blob_sha(content) == case[f"{revision}_blob_sha"]
            ), f"{case['id']} {revision} source hash mismatched"
            report, _, _ = runner.run(
                ["python", "--path", case["path"], "--complete-module"], content
            )
            expected = Counter((x["code"], x["line"]) for x in case["labels"][revision])
            found = Counter((x["code"], x.get("line")) for x in report["findings"])
            matched = sum((expected & found).values())
            missing = expected - found
            unexpected = found - expected
            totals.update(
                {
                    "snapshots": 1,
                    "expected": sum(expected.values()),
                    "matched": matched,
                    "missing": sum(missing.values()),
                    "unexpected": sum(unexpected.values()),
                    "exact": int(expected == found),
                }
            )
            records.append(
                {
                    "revision": revision,
                    "commit": (
                        case["parent"] if revision == "before" else case["commit"]
                    ),
                    "source_blob_sha": git_blob_sha(content),
                    "source_utf8_bytes": len(content),
                    "expected": case["labels"][revision],
                    "observed": [
                        {
                            k: f.get(k)
                            for k in (
                                "code",
                                "line",
                                "column",
                                "severity",
                                "evidence",
                                "message",
                            )
                        }
                        for f in report["findings"]
                    ],
                    "missing": [
                        {"code": code, "line": line}
                        for code, line in missing.elements()
                    ],
                    "unexpected": [
                        {"code": code, "line": line}
                        for code, line in unexpected.elements()
                    ],
                    "syntax_ok": report["syntax_ok"],
                }
            )
        output.append(
            {
                "id": case["id"],
                "repo": case["repo"],
                "path": case["path"],
                "commit_url": f"https://github.com/{case['repo']}/commit/{case['commit']}",
                "license_url": case["license_url"],
                "license_type": case["license_type"],
                "manual_notes": case["manual_notes"],
                "records": records,
            }
        )
    result = {
        "source_python_files_sha256": source_identity(project),
        "dataset": "Three manually selected fixed benign permissively licensed public commit file pairs, six complete source snapshots. Labels recorded before running the review. Not randomly sampled or representative.",
        "totals": dict(totals),
        "samples": output,
        "limitations": [
            "Only supported ordinary correctness/maintainability findings were hand-labeled. Commit intent confirms two removed unused imports; packaging metadata is a non-covered semantic change.",
            "Exact full source blobs and licenses verified; no source was executed and no project tests were run.",
            "Unexpected findings are candidates for manual adjudication, not automatically false positives. Results describe only these six snapshots; no general false-positive estimate.",
        ],
    }
    args.out.write_text(
        json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
