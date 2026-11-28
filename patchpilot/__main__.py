"""Explicit stdin review; never discovers files or invokes source-control commands."""

import argparse
import json
import sys
from .analysis import MAX_BYTES, InputError, review_diff, review_python
from .json_review import review_json
from .js_review import review_javascript
from .sarif import export_sarif
from .snapshot import review_snapshot, attach_ids, MAX_BATCH_BYTES
from .changed import review_source, review_changed
from .signatures import compare_call_signature
from .external_sarif import import_external_sarif
from .compact import compact_report
from .formatting import suggest_formatting_patch


def main() -> int:
    parser = argparse.ArgumentParser(prog="patchpilot")
    sub = parser.add_subparsers(dest="action", required=True)
    diff = sub.add_parser("diff", help="Read unified diff from stdin")
    diff.add_argument("--change-budget", type=int, default=300)
    diff.add_argument("--file-budget", type=int, default=10)
    source = sub.add_parser("python", help="Read Python source from stdin")
    source.add_argument("--path", default="snippet.py")
    source.add_argument("--start-line", type=int, default=1)
    source.add_argument("--complexity-threshold", type=int, default=10)
    source.add_argument("--complete-module", action="store_true")
    json_parser = sub.add_parser("json", help="Read JSON document from stdin")
    json_parser.add_argument("--path", default="document.json")
    json_parser.add_argument("--start-line", type=int, default=1)
    js = sub.add_parser(
        "javascript", help="Read JavaScript/JSX/TypeScript/TSX source from stdin"
    )
    js.add_argument("--path", default="snippet.js")
    js.add_argument("--start-line", type=int, default=1)
    js.add_argument(
        "--language",
        choices=["javascript", "jsx", "typescript", "tsx"],
        default="javascript",
    )
    sub.add_parser(
        "sarif",
        help="Convert supplied findings array or report JSON from stdin to SARIF",
    )
    sub.add_parser("snapshot", help="Read snapshot request JSON from stdin")
    for action in [
        "source",
        "changed",
        "signature",
        "import-sarif",
        "compact",
        "formatting",
    ]:
        sub.add_parser(
            action, help="Read an explicit structured JSON request from stdin"
        )
    args = parser.parse_args()
    try:
        limit = (
            MAX_BATCH_BYTES * 6 + MAX_BYTES
            if args.action
            in {
                "snapshot",
                "sarif",
                "source",
                "changed",
                "signature",
                "import-sarif",
                "compact",
                "formatting",
            }
            else MAX_BYTES
        )
        raw = sys.stdin.buffer.read(limit + 1)
        if len(raw) > limit:
            raise InputError(f"Input exceeds {limit} UTF-8 bytes")
        text = raw.decode("utf-8")
        if args.action == "diff":
            report = review_diff(text, args.change_budget, args.file_budget)
        elif args.action == "python":
            report = review_python(
                text,
                args.path,
                args.start_line,
                args.complexity_threshold,
                args.complete_module,
            )
        elif args.action == "json":
            report = review_json(text, args.path, args.start_line)
            report["findings"] = attach_ids(report["findings"])
        elif args.action == "javascript":
            report = review_javascript(text, args.path, args.start_line, args.language)
        elif args.action == "sarif":
            request = json.loads(text)
            if isinstance(request, dict):
                request = request.get("open_findings", request.get("findings"))
            print(json.dumps(export_sarif(request), indent=2, ensure_ascii=True))
            return 0
        elif args.action in {
            "source",
            "changed",
            "signature",
            "import-sarif",
            "compact",
            "formatting",
        }:
            request = json.loads(text)
            if not isinstance(request, dict):
                raise InputError("Expected request object")
            required, optional, fn = {
                "source": (
                    {"source"},
                    {
                        "path",
                        "language",
                        "config_toml",
                        "start_line",
                        "complete",
                        "complexity_threshold",
                    },
                    review_source,
                ),
                "changed": ({"diff", "entries"}, {"config_toml"}, review_changed),
                "signature": (
                    {"call_source", "signature"},
                    {"language"},
                    compare_call_signature,
                ),
                "import-sarif": ({"sarif_text"}, {"diff"}, import_external_sarif),
                "compact": ({"report"}, {"max_findings"}, compact_report),
                "formatting": ({"diff", "entries"}, set(), suggest_formatting_patch),
            }[args.action]
            if not required <= request.keys() or set(request) - required - optional:
                raise InputError("Invalid request fields")
            report = fn(**request)
            if args.action in {"signature", "import-sarif", "compact", "formatting"}:
                print(json.dumps(report, indent=2, ensure_ascii=True))
                return int(
                    args.action == "signature" and report["status"] == "mismatch"
                )
        else:
            request = json.loads(text)
            if (
                not isinstance(request, dict)
                or "entries" not in request
                or set(request)
                - {
                    "entries",
                    "previous_manifest",
                    "complete_snapshot",
                    "complexity_threshold",
                    "recheck_unchanged",
                    "previous_findings",
                    "config_toml",
                }
            ):
                raise InputError("Malformed snapshot request")
            report = review_snapshot(**request)
        if args.action in {"diff", "python", "javascript"}:
            report["findings"] = attach_ids(report["findings"])
        print(json.dumps(report, indent=2, ensure_ascii=True))
        if (
            args.action in {"source", "changed"}
            and not any(f["severity"] == "error" for f in report["findings"])
            and (
                report.get("syntax_ok", True) is None
                or report.get("coverage_complete", True) is False
            )
        ):
            return 3
        return (
            1
            if (
                any(f["severity"] == "error" for f in report["findings"])
                or any(f.get("syntax_ok") is False for f in report.get("files", []))
            )
            else 0
        )
    except (InputError, UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
