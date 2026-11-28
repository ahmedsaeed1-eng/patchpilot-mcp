"""Caller-supplied manifests and bounded changed-only review. No filesystem access."""

import hashlib
import json
import re
from typing import Any
from .analysis import (
    MAX_FILES,
    MAX_FINDINGS,
    InputError,
    bounded,
)

MAX_BATCH_BYTES = 1024 * 1024
OPTIONAL_FIELDS = {"digest", "language", "complete", "start_line"}
DIGEST = re.compile(r"^[0-9a-f]{64}$")


def infer_language(path: str) -> str:
    suffix = path.lower().rsplit(".", 1)[-1]
    return {
        "py": "python",
        "pyi": "python",
        "json": "json",
        "js": "javascript",
        "jsx": "jsx",
        "mjs": "javascript",
        "cjs": "javascript",
        "ts": "typescript",
        "tsx": "tsx",
        "go": "go",
        "java": "java",
        "cs": "csharp",
        "dart": "dart",
    }.get(suffix, "unknown")


def hash_source(source: str) -> str:
    return hashlib.sha256(source.encode("utf-8")).hexdigest()


def _integer(value: Any, name: str, low: int, high: int) -> int:
    if type(value) is not int or not low <= value <= high:
        raise InputError(f"{name} must be an integer {low}–{high}")
    return value


def _entry_identity(entry):
    path = entry.get("path")
    if (
        not isinstance(path, str)
        or not 1 <= len(path) <= 1024
        or any(c in path for c in "\r\n\x00")
    ):
        raise InputError("Path must be a bounded nonempty label")
    language = entry.get("language", infer_language(path))
    if language not in (
        "python",
        "json",
        "javascript",
        "jsx",
        "typescript",
        "tsx",
        "go",
        "java",
        "csharp",
        "dart",
        "unknown",
    ):
        raise InputError("Unsupported language label")
    complete = entry.get("complete", True)
    if type(complete) is not bool:
        raise InputError("complete must be a boolean")
    start = _integer(entry.get("start_line", 1), "start_line", 1, 10**8)
    if complete and start != 1:
        raise InputError("A complete file must start at line 1")
    return path, language, complete, start


def _entry_content(entry):
    digest = entry.get("digest")
    if digest is not None and (
        not isinstance(digest, str) or not DIGEST.fullmatch(digest)
    ):
        raise InputError("digest must be lowercase SHA-256 hex")
    source = entry.get("source")
    if source is not None:
        if not isinstance(source, str):
            raise InputError("source must be text")
        bounded(source, name="source")
        actual = hash_source(source)
        if digest is not None and actual != digest:
            raise InputError("Supplied digest does not match source")
        digest = actual
    if digest is None:
        raise InputError("Each entry requires source text or SHA-256 digest")
    return digest, source


def _previous_stamp(entry, meta):
    reviewed = entry.get("reviewed", False)
    profile = entry.get("review_profile", "")
    if type(reviewed) is not bool or not isinstance(profile, str) or len(profile) > 64:
        raise InputError("Invalid previous review metadata")
    meta.update(reviewed=reviewed, review_profile=profile)


def _normalize(
    entry: dict[str, Any], *, previous: bool = False
) -> tuple[dict, str | None]:
    allowed = (
        {"path", "reviewed", "review_profile", *OPTIONAL_FIELDS}
        if previous
        else {"path", "source", *OPTIONAL_FIELDS}
    )
    if not isinstance(entry, dict) or set(entry) - allowed:
        raise InputError("Unexpected manifest entry field")
    path, language, complete, start = _entry_identity(entry)
    digest, source = _entry_content(entry)
    meta = dict(
        path=path, digest=digest, language=language, complete=complete, start_line=start
    )
    if previous:
        _previous_stamp(entry, meta)
    return meta, source


def attach_ids(findings: list[dict]) -> list[dict]:
    """IDs repeat for equal observations at equal source coordinates."""
    unique = {}
    for f in findings:
        components = [f.get(k) for k in ("code", "path", "line", "column", "message")]
        key = hashlib.sha256(
            json.dumps(components, ensure_ascii=True, separators=(",", ":")).encode()
        ).hexdigest()[:24]
        unique.setdefault(key, dict(f, id=f"pp-{key}"))
    return list(unique.values())


def _tests(entry: dict, status: str) -> list[str]:
    if status in ("unchanged", "omitted_unknown"):
        return []
    if status == "removed":
        return [
            "Confirm intentional removal and test callers or consumers that depended on the old behavior."
        ]
    if entry["language"] == "json":
        return [
            "Validate applicable schema separately and exercise consumers using changed configurations."
        ]
    if entry["language"] == "python":
        return [
            "Run nearby unit tests; cover changed behavior and boundary cases.",
            "Check dependent callers using existing project conventions.",
        ]
    return [
        "Use the normal language-specific syntax checker and focus existing tests on changed behavior."
    ]


def _validate_snapshot(
    entries,
    previous_manifest,
    complexity_threshold,
    recheck_unchanged,
    complete_snapshot,
):
    if (
        not isinstance(entries, list)
        or not isinstance(previous_manifest, list)
        and previous_manifest is not None
    ):
        raise InputError("entries and previous_manifest must be lists")
    if len(entries) > MAX_FILES or len(previous_manifest or []) > MAX_FILES:
        raise InputError(f"Each manifest is limited to {MAX_FILES} entries")
    _integer(complexity_threshold, "complexity_threshold", 2, 50)
    if type(recheck_unchanged) is not bool:
        raise InputError("recheck_unchanged must be a boolean")
    if type(complete_snapshot) is not bool:
        raise InputError("complete_snapshot must be a boolean")


def _prior_findings(previous_findings):
    prior_open = []
    if previous_findings is not None:
        if (
            not isinstance(previous_findings, list)
            or len(previous_findings) > MAX_FINDINGS
        ):
            raise InputError(f"previous_findings limited to {MAX_FINDINGS} entries")
        for raw in previous_findings:
            prior_open.append(normalize_finding(raw))
    return prior_open


def _prior_manifest(previous_manifest):
    prior = {}

    for raw in previous_manifest or []:
        meta, _ = _normalize(raw, previous=True)
        if meta["path"] in prior:
            raise InputError("Repeated path in previous_manifest")
        prior[meta["path"]] = meta
    return prior


def _batch_entries(entries):
    normalized = {}
    total_bytes = 0
    for raw in entries:
        meta, source = _normalize(raw)
        if meta["path"] in normalized:
            raise InputError("Repeated path in entries")
        if source is not None:
            total_bytes += len(source.encode("utf-8"))
            if total_bytes > MAX_BATCH_BYTES:
                raise InputError(f"Batch source exceeds {MAX_BATCH_BYTES} bytes")
        normalized[meta["path"]] = (meta, source)

    return normalized


def _entry_status(path, meta, prior):
    if path not in prior:
        return "added"
    if all(prior[path].get(k) == v for k, v in meta.items()):
        return "unchanged"
    return "changed"


def _review_needed(status, previous_review, profile, recheck_unchanged):
    reviewed = (
        status == "unchanged"
        and previous_review.get("reviewed") is True
        and previous_review.get("review_profile") == profile
    )
    return reviewed, status != "unchanged" or recheck_unchanged or not reviewed


def _run_entry_review(meta, source, need_review, config_toml, complexity_threshold):
    from .changed import review_source

    if not need_review:
        return "not_rechecked", None
    if source is None:
        return "unknown_digest_only", None
    try:
        result = review_source(
            source,
            meta["path"],
            meta["language"],
            config_toml,
            meta["start_line"],
            meta["complete"],
            complexity_threshold,
        )
        return result["coverage"], result
    except InputError:
        return "unknown_input_limit", None


def _report_entry(meta, status, outcome, result, need_review):
    return dict(
        meta,
        status=status,
        coverage=outcome,
        syntax_ok=result.get("syntax_ok") if result else None,
        finding_count=len(result["findings"]) if result else None,
        original_finding_count=result.get("original_finding_count") if result else None,
        omitted_source_findings=result.get("omitted_findings", 0) if result else 0,
        test_plan=_tests(
            meta, "changed" if status == "unchanged" and need_review else status
        ),
    )


def _add_omitted(prior, normalized, complete_snapshot, counts, manifest, report):
    for path, meta in sorted(prior.items()):
        if path in normalized:
            continue
        status = "removed" if complete_snapshot else "omitted_unknown"
        counts[status] += 1
        if status == "omitted_unknown":
            manifest.append(meta)
        report.append(
            dict(
                meta,
                status=status,
                coverage="not_checked",
                syntax_ok=None,
                finding_count=None,
                test_plan=_tests(meta, status),
            )
        )


def _retained_state(row):
    if row is None:
        return "carried_unknown"
    if row["status"] == "removed":
        return None
    if (
        row["coverage"] == "checked_complete"
        and (row.get("original_finding_count") or 0) < MAX_FINDINGS
        and row["syntax_ok"] is True
    ):
        return None
    if row["coverage"] == "not_rechecked":
        return "carried_unchanged"
    return "carried_unknown"


def _ordered_findings(findings):
    order = {"error": 0, "warning": 1, "info": 2}
    return sorted(
        attach_ids(findings),
        key=lambda f: (
            order.get(f["severity"], 3),
            f["path"],
            f["line"] or 0,
            f.get("column", 0),
            f["id"],
        ),
    )


def _open_findings(prior_open, report, all_findings):
    by_path = {row["path"]: row for row in report}
    still_open = []
    for previous in prior_open:
        state = _retained_state(by_path.get(previous["path"]))
        if state is not None:
            still_open.append(dict(previous, state=state))
    # New observations take precedence over retained caller observations with same stable identity.
    open_by_id = {f["id"]: f for f in attach_ids(still_open)}
    for f in all_findings:
        open_by_id[f["id"]] = dict(f, state="current")
    order = {"error": 0, "warning": 1, "info": 2}
    return sorted(
        open_by_id.values(),
        key=lambda f: (order.get(f["severity"], 3), f["path"], f["line"] or 0, f["id"]),
    )


def _current_entries(
    normalized, prior, profile, recheck_unchanged, config_toml, complexity_threshold
):
    report = []
    manifest = []
    findings = []
    suppressed = []
    policy_diagnostics = []
    counts = {
        "added": 0,
        "changed": 0,
        "unchanged": 0,
        "removed": 0,
        "omitted_unknown": 0,
    }
    checked = 0
    source_omissions = 0
    for path, (meta, source) in sorted(normalized.items()):
        status = _entry_status(path, meta, prior)
        counts[status] += 1
        reviewed, need_review = _review_needed(
            status,
            prior.get(path, {}),
            profile,
            recheck_unchanged,
        )
        outcome, result = _run_entry_review(
            meta,
            source,
            need_review,
            config_toml,
            complexity_threshold,
        )
        if result is not None:
            checked += int(result["syntax_ok"] is not None)
            reviewed = result["syntax_ok"] is not None and not result.get(
                "omitted_findings", 0
            )
            source_omissions += result.get("omitted_findings", 0)
            findings.extend(result["findings"])
            suppressed.extend(result.get("suppressed_findings", []))
            policy_diagnostics.extend(
                dict(x, path=path) for x in result.get("policy_diagnostics", [])
            )
        elif need_review:
            reviewed = False
        manifest.append(
            dict(meta, reviewed=reviewed, review_profile=profile if reviewed else "")
        )
        report.append(_report_entry(meta, status, outcome, result, need_review))
    return (
        report,
        manifest,
        findings,
        suppressed,
        policy_diagnostics,
        counts,
        checked,
        source_omissions,
    )


def review_snapshot(
    entries: list[dict[str, Any]],
    previous_manifest: list[dict[str, Any]] | None = None,
    complete_snapshot: bool = False,
    complexity_threshold: int = 10,
    recheck_unchanged: bool = False,
    previous_findings: list[dict] | None = None,
    config_toml: str | None = None,
) -> dict:
    _validate_snapshot(
        entries,
        previous_manifest,
        complexity_threshold,
        recheck_unchanged,
        complete_snapshot,
    )
    from .config import parse_policy

    parse_policy(config_toml, complexity_threshold)
    prior_open = _prior_findings(previous_findings)
    prior = _prior_manifest(previous_manifest)
    normalized = _batch_entries(entries)
    profile = (
        f"0.4.1/t={complexity_threshold}/policy={hash_source(config_toml or '')[:24]}"
    )
    (
        report,
        manifest,
        findings,
        suppressed,
        policy_diagnostics,
        counts,
        checked,
        source_omissions,
    ) = _current_entries(
        normalized,
        prior,
        profile,
        recheck_unchanged,
        config_toml,
        complexity_threshold,
    )
    _add_omitted(prior, normalized, complete_snapshot, counts, manifest, report)
    if len(manifest) > MAX_FILES:
        raise InputError("Merged manifest exceeds supported file count")
    all_findings = _ordered_findings(findings)
    open_findings = _open_findings(prior_open, report, all_findings)
    return dict(
        manifest=sorted(manifest, key=lambda x: x["path"]),
        complete_snapshot=complete_snapshot,
        counts=counts,
        checked_files=checked,
        files=sorted(report, key=lambda x: x["path"]),
        findings=all_findings[:MAX_FINDINGS],
        omitted_findings=max(0, len(all_findings) - MAX_FINDINGS) + source_omissions,
        omitted_source_findings=source_omissions,
        suppressed_findings=suppressed[:MAX_FINDINGS],
        omitted_suppressed_findings=max(0, len(suppressed) - MAX_FINDINGS),
        policy_diagnostics=policy_diagnostics[:MAX_FINDINGS],
        omitted_policy_diagnostics=max(0, len(policy_diagnostics) - MAX_FINDINGS),
        open_findings=open_findings[:MAX_FINDINGS],
        omitted_open_findings=max(0, len(open_findings) - MAX_FINDINGS)
        + source_omissions,
        limitations=[
            "Review stamps are caller-supplied, not independently verified. Digest equality is not proof of correctness.",
            "Omitted paths are unknown unless complete_snapshot=true. Prior open findings are retained only when explicitly supplied.",
            "Only a complete error-free syntax review below the per-file cap replaces prior findings; stale observations are labeled carried_unknown.",
            "Fragments are checked in isolation and unsupported languages have no syntax coverage.",
            "No source contents are retained; callers must retain the manifest for the next review.",
            "IDs are stable for equal code, label, coordinates and message, not across line moves.",
            "No tests run; findings do not establish whole-project correctness.",
        ],
    )


def _validate_finding(raw):
    if not isinstance(raw, dict) or set(raw) - {
        "code",
        "severity",
        "evidence",
        "path",
        "line",
        "column",
        "message",
        "recommendation",
        "id",
        "state",
        "change_scope",
        "original_severity",
        "suppression",
        "evidence_source",
    }:
        raise InputError("Invalid supplied finding fields")
    allowed_codes = {
        "TRAILING_WHITESPACE",
        "CHANGE_BUDGET",
        "NO_TEST_PATH",
        "NO_INPUT",
        "PYTHON_SYNTAX",
        "DUPLICATE_DEFINITION",
        "UNREACHABLE_STATEMENT",
        "DUPLICATE_LITERAL_KEY",
        "BRANCH_COMPLEXITY",
        "POSSIBLY_UNUSED_IMPORT",
        "JSON_SYNTAX",
        "JSON_DUPLICATE_KEY",
        "MUTABLE_DEFAULT",
        "BARE_EXCEPT",
        "BUILTIN_SHADOWING",
        "POSSIBLY_UNUSED_LOCAL",
        "JS_TS_SYNTAX",
        "STATIC_SYNTAX",
        "JS_DUPLICATE_LEXICAL",
        "JS_UNREACHABLE_STATEMENT",
    }
    if not isinstance(raw.get("code"), str) or raw["code"] not in allowed_codes:
        raise InputError("Unsupported ordinary review finding code")


def _finding_text(raw):
    result = {}
    for field, limit in (
        ("code", 80),
        ("path", 1024),
        ("message", 2048),
        ("recommendation", 2048),
    ):
        value = raw.get(field)
        if (
            not isinstance(value, str)
            or len(value) > limit
            or (field != "path" and not value)
        ):
            raise InputError(f"Invalid finding {field}")
        if "\x00" in value:
            raise InputError(f"NUL in finding {field}")
        try:
            value.encode("utf-8")
        except UnicodeError as exc:
            raise InputError(f"Invalid UTF-8 finding {field}") from exc
        result[field] = value
    return result


def _finding_classes(raw):
    if (
        not isinstance(raw.get("severity"), str)
        or raw["severity"] not in {"error", "warning", "info"}
        or not isinstance(raw.get("evidence"), str)
        or raw["evidence"] not in {"fact", "heuristic"}
    ):
        raise InputError("Invalid finding severity/evidence")
    return {"severity": raw["severity"], "evidence": raw["evidence"]}


def normalize_finding(raw: dict) -> dict:
    _validate_finding(raw)
    result = _finding_text(raw)
    result.update(_finding_classes(raw))
    result["line"] = (
        None if raw.get("line") is None else _integer(raw["line"], "line", 1, 10**9)
    )
    if raw.get("column") is not None:
        result["column"] = _integer(raw["column"], "column", 1, 10**9)
    # Recompute identity; never trust IDs attached by callers.
    return attach_ids([result])[0]
