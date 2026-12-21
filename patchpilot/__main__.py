"""Explicit stdin review and opt-in staged Git review."""

import argparse
import json
import sys
from .analysis import MAX_BYTES, InputError, review_diff, review_python
from .common import EncodingError, no_input
from .json_review import review_json
from .js_review import review_javascript
from .sarif import export_sarif
from .snapshot import review_snapshot, attach_ids, MAX_BATCH_BYTES
from .changed import review_source, review_changed
from .signatures import compare_call_signature
from .external_sarif import import_external_sarif
from .compact import compact_report
from .formatting import suggest_formatting_patch


def _snapshot_unknown(report):
    if not report["files"] and not report.get("complete_snapshot"):
        return True
    return any(
        f["coverage"].startswith("unknown_")
        or f["coverage"] in {"checked_incomplete_findings", "checked_fragment"}
        or f.get("status") == "omitted_unknown"
        for f in report["files"]
    )


def _has_errors(report):
    return any(f["severity"] == "error" for f in report["findings"]) or any(
        f.get("syntax_ok") is False for f in report.get("files", [])
    )


def _omitted(report):
    return any(
        report.get(field, 0)
        for field in (
            "omitted_findings",
            "omitted_open_findings",
            "omitted_policy_diagnostics",
            "omitted_suppressed_findings",
            "omitted_outside_findings",
        )
    )


def _review_exit(report, action):
    if _has_errors(report):
        return 1
    if (
        report.get("syntax_ok", True) is None
        or report.get("coverage_complete", True) is False
        or _omitted(report)
    ):
        return 3
    if action == "snapshot" and _snapshot_unknown(report):
        return 3
    return 0


def _parser():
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
    sub.add_parser(
        "git-staged", help="Review staged Git changes without modifying files"
    )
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
    return parser


def _read_input(action):
    limit = (
        MAX_BATCH_BYTES * 6 + MAX_BYTES
        if action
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
    try:
        text = raw.decode("utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        raise EncodingError(
            f"Invalid UTF-8 encoding at byte offset {exc.start}; supply valid UTF-8 text.",
            byte_offset=exc.start,
        ) from exc
    return raw, text


def _direct_review(args, text):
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
    report["findings"] = attach_ids(report["findings"])
    return report


def _structured_request(action, text):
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
    }[action]
    if not required <= request.keys() or set(request) - required - optional:
        raise InputError("Invalid request fields")
    report = fn(**request)
    return report


def _snapshot_request(text):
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
    return review_snapshot(**request)


def _json_review(action, text):
    if action == "sarif":
        request = json.loads(text)
        if isinstance(request, dict):
            request = request.get("open_findings", request.get("findings"))
        return export_sarif(request), 0
    if action == "snapshot":
        report = _snapshot_request(text)
        return report, _review_exit(report, action)
    report = _structured_request(action, text)
    if action in {"signature", "import-sarif", "compact", "formatting"}:
        return report, int(action == "signature" and report["status"] == "mismatch")
    return report, _review_exit(report, action)


def _execute(args, raw, text):
    if not raw and args.action not in {"python", "json", "javascript", "diff"}:
        report = no_input(getattr(args, "path", ""))
        report["findings"] = attach_ids(report["findings"])
        return report, 3
    if args.action in {"diff", "python", "json", "javascript"}:
        report = _direct_review(args, text)
        return report, _review_exit(report, args.action)
    return _json_review(args.action, text)


def _dispatch(args):
    if args.action == "git-staged":
        from .git_review import review_staged_git

        report = review_staged_git()
        return report, _review_exit(report, args.action)
    raw, text = _read_input(args.action)
    return _execute(args, raw, text)


def main() -> int:
    args = _parser().parse_args()
    try:
        report, status = _dispatch(args)
        print(json.dumps(report, indent=2, ensure_ascii=True))
        return status
    except EncodingError as exc:
        print(
            json.dumps(
                {
                    "error": str(exc),
                    "error_code": "INPUT_ENCODING",
                    "byte_offset": exc.byte_offset,
                }
            ),
            file=sys.stderr,
        )
        return 2
    except (InputError, UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
