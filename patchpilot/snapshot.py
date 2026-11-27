"""Caller-supplied manifests and bounded changed-only review. No filesystem access."""
import hashlib
import json
import re
from typing import Any
from .analysis import (MAX_BYTES, MAX_FILES, MAX_FINDINGS, InputError, bounded, review_python)
from .json_review import review_json

MAX_BATCH_BYTES = 1024 * 1024
OPTIONAL_FIELDS = {"digest", "language", "complete", "start_line"}
DIGEST = re.compile(r"^[0-9a-f]{64}$")

def infer_language(path: str) -> str:
    suffix=path.lower().rsplit(".",1)[-1]
    return {"py":"python","pyi":"python","json":"json","js":"javascript",
            "jsx":"javascript","mjs":"javascript","cjs":"javascript",
            "ts":"typescript","tsx":"typescript"}.get(suffix,"unknown")

def hash_source(source: str) -> str:
    return hashlib.sha256(source.encode("utf-8")).hexdigest()

def _integer(value: Any, name: str, low: int, high: int) -> int:
    if type(value) is not int or not low <= value <= high:
        raise InputError(f"{name} must be an integer {low}–{high}")
    return value

def _normalize(entry: dict[str, Any], *, previous: bool = False) -> tuple[dict, str | None]:
    allowed = {"path","reviewed","review_profile",*OPTIONAL_FIELDS} if previous else {"path","source",*OPTIONAL_FIELDS}
    if not isinstance(entry,dict) or set(entry)-allowed:
        raise InputError("Unexpected manifest entry field")
    path=entry.get("path")
    if not isinstance(path,str) or not 1 <= len(path) <= 1024 or any(c in path for c in "\r\n\x00"):
        raise InputError("Path must be a bounded nonempty label")
    language=entry.get("language",infer_language(path))
    if language not in ("python","json","javascript","typescript","unknown"):
        raise InputError("Unsupported language label")
    complete=entry.get("complete",True)
    if type(complete) is not bool:
        raise InputError("complete must be a boolean")
    start=_integer(entry.get("start_line",1),"start_line",1,10**8)
    if complete and start!=1:
        raise InputError("A complete file must start at line 1")
    digest=entry.get("digest")
    if digest is not None and (not isinstance(digest,str) or not DIGEST.fullmatch(digest)):
        raise InputError("digest must be lowercase SHA-256 hex")
    source=entry.get("source")
    if source is not None:
        if not isinstance(source,str):
            raise InputError("source must be text")
        bounded(source,name="source")
        actual=hash_source(source)
        if digest is not None and actual!=digest:
            raise InputError("Supplied digest does not match source")
        digest=actual
    if digest is None:
        raise InputError("Each entry requires source text or SHA-256 digest")
    meta=dict(path=path,digest=digest,language=language,complete=complete,start_line=start)
    if previous:
        reviewed=entry.get("reviewed",False)
        profile=entry.get("review_profile","")
        if type(reviewed) is not bool or not isinstance(profile,str) or len(profile)>64:
            raise InputError("Invalid previous review metadata")
        meta.update(reviewed=reviewed,review_profile=profile)
    return (meta,source)

def attach_ids(findings: list[dict]) -> list[dict]:
    """IDs repeat for equal observations at equal source coordinates."""
    unique = {}
    for f in findings:
        components=[f.get(k) for k in ("code","path","line","column","message")]
        key=hashlib.sha256(json.dumps(components,ensure_ascii=True,separators=(",",":")).encode()).hexdigest()[:24]
        unique.setdefault(key,dict(f,id=f"pp-{key}"))
    return list(unique.values())

def _tests(entry: dict, status: str) -> list[str]:
    if status in ("unchanged","omitted_unknown"):
        return []
    if status=="removed":
        return ["Confirm intentional removal and test callers or consumers that depended on the old behavior."]
    if entry["language"]=="json":
        return ["Validate applicable schema separately and exercise consumers using changed configurations."]
    if entry["language"]=="python":
        return ["Run nearby unit tests; cover changed behavior and boundary cases.", "Check dependent callers using existing project conventions."]
    return ["Use the normal language-specific syntax checker and focus existing tests on changed behavior."]

def review_snapshot(entries: list[dict[str, Any]], previous_manifest: list[dict[str, Any]] | None = None,
                    complete_snapshot: bool = False, complexity_threshold: int = 10, recheck_unchanged: bool = False) -> dict:
    if not isinstance(entries,list) or not isinstance(previous_manifest,list) and previous_manifest is not None:
        raise InputError("entries and previous_manifest must be lists")
    if len(entries)>MAX_FILES or len(previous_manifest or [])>MAX_FILES:
        raise InputError(f"Each manifest is limited to {MAX_FILES} entries")
    _integer(complexity_threshold,"complexity_threshold",2,50)
    if type(recheck_unchanged) is not bool:
        raise InputError("recheck_unchanged must be a boolean")
    if type(complete_snapshot) is not bool:
        raise InputError("complete_snapshot must be a boolean")
    prior={}
    for raw in previous_manifest or []:
        meta,_=_normalize(raw,previous=True)
        if meta["path"] in prior:
            raise InputError("Repeated path in previous_manifest")
        prior[meta["path"]]=meta
    normalized={}
    total_bytes=0
    for raw in entries:
        meta,source=_normalize(raw)
        if meta["path"] in normalized:
            raise InputError("Repeated path in entries")
        if source is not None:
            total_bytes+=len(source.encode("utf-8"))
            if total_bytes>MAX_BATCH_BYTES:
                raise InputError(f"Batch source exceeds {MAX_BATCH_BYTES} bytes")
        normalized[meta["path"]]=(meta,source)

    report=[]
    manifest=[]
    findings=[]
    counts={"added":0,"changed":0,"unchanged":0,"removed":0,"omitted_unknown":0}
    checked=0
    profile=f"0.2.0/python-threshold={complexity_threshold}"
    for path,(meta,source) in sorted(normalized.items()):
        if path not in prior:
            status="added"
        elif all(prior[path].get(k)==v for k,v in meta.items()):
            status="unchanged"
        else:
            status="changed"
        counts[status]+=1
        previous_review=prior.get(path,{})
        reviewed=(status=="unchanged" and previous_review.get("reviewed") is True
                  and previous_review.get("review_profile")==profile)
        need_review=(status!="unchanged" or recheck_unchanged or not reviewed)
        outcome="not_rechecked"
        result=None
        if need_review:
            if source is None:
                outcome="unknown_digest_only"
            elif meta["language"]=="python":
                try:
                    result=review_python(source,path,meta["start_line"],complexity_threshold,meta["complete"])
                    outcome="checked_complete" if meta["complete"] else "checked_fragment"
                except InputError:
                    outcome="unknown_input_limit"
            elif meta["language"]=="json":
                try:
                    result=review_json(source,path,meta["start_line"])
                    outcome="checked_complete" if meta["complete"] else "checked_fragment"
                except InputError:
                    outcome="unknown_input_limit"
            else:
                outcome="unknown_unsupported_language"
        if result is not None:
            checked += 1
            reviewed=True
            findings.extend(result["findings"])
        elif need_review:
            reviewed=False
        manifest.append(dict(meta,reviewed=reviewed,review_profile=profile if reviewed else ""))
        item=dict(meta,status=status,coverage=outcome,syntax_ok=result.get("syntax_ok") if result else None,
                  finding_count=len(result["findings"]) if result else None,
                  test_plan=_tests(meta, "changed" if status=="unchanged" and need_review else status))
        report.append(item)
    for path,meta in sorted(prior.items()):
        if path in normalized:
            continue
        status="removed" if complete_snapshot else "omitted_unknown"
        counts[status]+=1
        if status=="omitted_unknown":
            manifest.append(meta)
        report.append(dict(meta,status=status,coverage="not_checked",syntax_ok=None,finding_count=None,
                           test_plan=_tests(meta,status)))
    if len(manifest)>MAX_FILES:
        raise InputError("Merged manifest exceeds supported file count")
    all_findings=attach_ids(findings)
    order={"error":0,"warning":1,"info":2}
    all_findings.sort(key=lambda f:(order.get(f["severity"],3),f["path"],f["line"] or 0,f.get("column",0),f["id"]))
    return dict(manifest=sorted(manifest,key=lambda x:x["path"]),complete_snapshot=complete_snapshot,
                counts=counts,checked_files=checked,files=sorted(report,key=lambda x:x["path"]),
                findings=all_findings[:MAX_FINDINGS],omitted_findings=max(0,len(all_findings)-MAX_FINDINGS),
                limitations=["Review stamps are caller-supplied, not independently verified. Digest equality is not proof of correctness.",
                    "Omitted paths are unknown unless complete_snapshot=true. Previous entries carry no findings.",
                    "Fragments are checked in isolation and unsupported languages have no syntax coverage.",
                    "No source contents are retained; callers must retain the manifest for the next review.",
                    "IDs are stable for equal code, label, coordinates and message, not across line moves.",
                    "No tests run; findings do not establish whole-project correctness."])
