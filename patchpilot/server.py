"""Official MCP stdio server, no filesystem or shell tools."""

from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field
from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations
from .analysis import review_diff as _review_diff, review_python as _review_python
from .json_review import review_json as _review_json
from .js_review import review_javascript as _review_js
from .sarif import export_sarif as _export_sarif
from .snapshot import review_snapshot as _review_snapshot, attach_ids

mcp = FastMCP(
    "patchpilot-mcp",
    instructions="Review only supplied unified diff, source, JSON and manifests. Findings are bounded facts or maintainability heuristics; no repository access, security analysis, test execution, or edits.",
)


class SnapshotEntry(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    path: str = Field(
        min_length=1, max_length=1024, description="Display label only; never opened"
    )
    source: str | None = Field(
        default=None, description="Complete source or explicit fragment text"
    )
    digest: str | None = Field(
        default=None, description="Optional lowercase SHA-256 hex of UTF-8 source"
    )
    language: (
        Literal["python", "json", "javascript", "jsx", "typescript", "tsx", "unknown"]
        | None
    ) = None
    complete: bool = True
    start_line: int = Field(default=1, ge=1, le=100000000)


class ManifestEntry(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    path: str = Field(min_length=1, max_length=1024)
    digest: str
    language: (
        Literal["python", "json", "javascript", "jsx", "typescript", "tsx", "unknown"]
        | None
    ) = None
    complete: bool = True
    start_line: int = Field(default=1, ge=1, le=100000000)
    reviewed: bool = False
    review_profile: str = ""


READ_ONLY = ToolAnnotations(
    readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False
)


@mcp.tool(annotations=READ_ONLY, structured_output=True)
def review_diff(
    diff: str, change_budget: int = 300, file_budget: int = 10
) -> dict[str, Any]:
    """Count changed lines, report budget, and plan focused tests from supplied unified diff. No tests run."""
    result = _review_diff(diff, change_budget, file_budget)
    result["findings"] = attach_ids(result["findings"])
    return result


@mcp.tool(annotations=READ_ONLY, structured_output=True)
def review_python(
    source: str,
    path: str = "snippet.py",
    start_line: int = 1,
    complexity_threshold: int = 10,
    complete_module: bool = False,
) -> dict[str, Any]:
    """Analyze supplied Python text for syntax and maintainability. Set complete_module only for a full module. Path is a label only."""
    result = _review_python(
        source, path, start_line, complexity_threshold, complete_module
    )
    result["findings"] = attach_ids(result["findings"])
    return result


@mcp.tool(annotations=READ_ONLY, structured_output=True)
def review_json(
    source: str, path: str = "document.json", start_line: int = 1
) -> dict[str, Any]:
    """Inspect strict JSON syntax and repeated object keys, with exact source coordinates."""
    result = _review_json(source, path, start_line)
    result["findings"] = attach_ids(result["findings"])
    return result


@mcp.tool(annotations=READ_ONLY, structured_output=True)
def review_snapshot(
    entries: list[SnapshotEntry],
    previous_manifest: list[ManifestEntry] | None = None,
    complete_snapshot: bool = False,
    complexity_threshold: int = 10,
    recheck_unchanged: bool = False,
    previous_findings: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Review added, changed and previously unchecked supplied source; return a metadata-only manifest for next time. Paths are labels. Missing paths are unknown unless complete_snapshot is true."""
    return _review_snapshot(
        [e.model_dump(exclude_none=True) for e in entries],
        [e.model_dump(exclude_none=True) for e in previous_manifest or []],
        complete_snapshot,
        complexity_threshold,
        recheck_unchanged,
        previous_findings,
    )


@mcp.tool(annotations=READ_ONLY, structured_output=True)
def review_javascript(
    source: str,
    path: str = "snippet.js",
    start_line: int = 1,
    language: Literal["javascript", "jsx", "typescript", "tsx"] = "javascript",
) -> dict[str, Any]:
    """Static JS/JSX/TS/TSX grammar diagnostics; no type check or execution; unavailable parser yields unknown."""
    result = _review_js(source, path, start_line, language)
    result["findings"] = attach_ids(result["findings"])
    return result


@mcp.tool(annotations=READ_ONLY, structured_output=True)
def export_sarif(findings: list[dict[str, Any]]) -> dict[str, Any]:
    """Convert explicit ordinary correctness and maintainability findings into SARIF 2.1.0."""
    return _export_sarif(findings)


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
