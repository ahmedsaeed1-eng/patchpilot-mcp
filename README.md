# PatchPilot MCP

<!-- mcp-name: io.github.ahmedsaeed1-eng/patchpilot-mcp -->

![PatchPilot — review the change, not the entire project](assets/patchpilot.svg)

**A focused review loop, not a fresh repository scan.**

[![Version](https://img.shields.io/badge/source-v0.3.0-315d85?style=flat-square)](CHANGELOG.md) [![Local tests](https://img.shields.io/badge/local%20tests-55%20passed-238636?style=flat-square)](tests/) [![GitHub Actions](https://github.com/ahmedsaeed1-eng/patchpilot-mcp/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/ahmedsaeed1-eng/patchpilot-mcp/actions/workflows/ci.yml) [![GitHub stars](https://img.shields.io/github/stars/ahmedsaeed1-eng/patchpilot-mcp?style=flat-square&color=e8b04b)](https://github.com/ahmedsaeed1-eng/patchpilot-mcp/stargazers)

[![Python](https://img.shields.io/badge/Python-3.10%2B-3776ab?style=flat-square&logo=python&logoColor=white)](pyproject.toml) [![Protocol](https://img.shields.io/badge/MCP-stdio-7047b5?style=flat-square)](https://modelcontextprotocol.io/) [![CLI](https://img.shields.io/badge/CLI-stdin%20%2F%20JSON-e8b04b?style=flat-square)](#quick-start-explicit-cli) [![License](https://img.shields.io/badge/license-MIT-087f8c?style=flat-square)](LICENSE)

PatchPilot helps coding agents and developers inspect *explicitly supplied changes* after an edit. It extracts changed line locations, highlights ordinary Python correctness and maintainability issues, strict JSON syntax and duplicate object keys, JavaScript/JSX/TypeScript/TSX grammar diagnostics, tracks a change budget and guides targeted testing. A caller-retained manifest allows repeated reviews to skip unchanged, previously reviewed source. It does not execute project code, edit files, inspect the workspace, perform security analysis or contact external services.

> **Review contract:** your agent supplies the diff and the affected source, PatchPilot returns observations and next actions. The agent decides what to fix and runs the relevant project tests.

## Watch the local review loop

![Live PatchPilot v0.3 CLI demo](assets/demo.gif)

The demonstration uses the actual v0.3 CLI with [before](examples/before.json) and [after](examples/after.json) snapshot fixtures, including a TypeScript grammar diagnostic and changed-only recheck. Local fixture data only; results are not a remote project audit.

## Review a change in four steps

1. **Capture.** Supply a unified diff of only the current edit.
2. **Locate.** Read the reported added-line locations and budget. Include removed behavior in your review.
3. **Inspect.** Supply affected Python modules or complete syntactic snippets for correctness/maintainability checks; set the starting source line so findings map to the original file.
4. **Close the loop.** Address findings in context, rerun the focused review after each edit, and run relevant project tests.

Use the same module or changed scope, not a new full-repository read, when the next patch is small. PatchPilot cannot observe your editor automatically and does not know what was changed unless the caller provides it.

### Quick start: MCP

Requires Python 3.10+; the installed package includes the official MCP Python SDK and Tree-sitter grammar dependencies.

```sh
git clone https://github.com/ahmedsaeed1-eng/patchpilot-mcp.git
cd patchpilot-mcp
python -m pip install .
```

Register the installed entry point with Codex:

```sh
codex mcp add patchpilot -- patchpilot-mcp
codex mcp list
```

If the entry point is not available on your PATH, configure the absolute path to the Python executable in your environment and use the module invocation.

Codex MCP configuration:

```toml
[mcp_servers.patchpilot]
command = "/absolute/path/to/python"
args = ["-m", "patchpilot.server"]
```

Claude Desktop MCP configuration (use the same installed Python environment):

```json
{
  "mcpServers": {
    "patchpilot": {
      "command": "/absolute/path/to/python",
      "args": ["-m", "patchpilot.server"]
    }
  }
}
```

Restart or reconnect the host if required. All six tools use stdio and expose structured JSON results.

### Quick start: explicit CLI

From the checkout, Python/JSON/diff operations need only the Python standard library; JavaScript/TypeScript grammar checks require the listed static parser dependencies. The caller supplies text via stdin.

```sh
python -m patchpilot diff < examples/inventory.diff
python -m patchpilot python --path inventory.py --complete-module < inventory.py
python -m patchpilot json < examples/settings.json
python -m patchpilot snapshot < examples/snapshot.json
python -m patchpilot javascript --language typescript --path examples/sample.ts < examples/sample.ts
python -m patchpilot sarif < report.json
```

Replace the illustrative filename with an actual affected source file. The tool itself never opens a path; redirection is performed by the calling shell. You can also install the project and call `patchpilot` instead of `python -m patchpilot`.

For a caller-controlled Git workflow, supply the particular staged diff:

```sh
git diff --cached --no-color | python -m patchpilot diff
```

The tool never invokes Git; that command is a separate explicit action by the caller. CLI output is JSON on stdout. Exit code 0 means there is no detected error-level finding (warnings may still exist), 1 means a Python or JSON syntax/context error was found, and 2 means malformed or rejected input.

## What the review reports

| Finding | Severity | Evidence |
|:--|:--|:--|
| PYTHON_SYNTAX | error | fact about supplied text in isolation |
| JS_TS_SYNTAX | error | selected static grammar reports a missing/error node |
| MUTABLE_DEFAULT | warning | heuristic: literal mutable function default |
| BARE_EXCEPT | warning | heuristic: broad exception handler |
| BUILTIN_SHADOWING | info | heuristic: binding shadows a builtin name |
| POSSIBLY_UNUSED_LOCAL | info | heuristic: no lexical reference in supplied function |
| JSON_SYNTAX | error | grammar error in supplied JSON text |
| JSON_DUPLICATE_KEY | warning | repeated decoded key in one JSON object |
| DUPLICATE_LITERAL_KEY | warning | fact: repeated constant dict key |
| CHANGE_BUDGET | warning | fact: changed lines or files exceed selected budget |
| TRAILING_WHITESPACE | info | fact about the added line; removal may be inappropriate |
| UNREACHABLE_STATEMENT | warning | heuristic: direct statement after unconditional terminator |
| DUPLICATE_DEFINITION | warning | heuristic: repeated sibling definition |
| BRANCH_COMPLEXITY | warning | heuristic: branch score meets or exceeds threshold |
| POSSIBLY_UNUSED_IMPORT | info | heuristic: no explicit read in complete supplied module |
| NO_TEST_PATH | info | heuristic: common test-path naming conventions |

Each MCP/CLI finding contains `id`, `code`, `severity`, `evidence`, `path`, `line`, `message` and `recommendation`. JSON findings and repeated Python literal keys also include a one-based Unicode-character column. IDs deduplicate equal observations and are stable only when label, code, position and message remain equal. They are not guaranteed across line moves. A null line means the observation applies to the diff as a whole. Python checks never execute the submitted source: AST parsing and syntax compilation are used only to validate the supplied text; compiled objects are discarded.

The example diff reports two changed files, four additions, one deletion and churn of five. Its test plan points to new lines in `inventory.py` and `tests/test_inventory.py`.

## Tools

### `review_diff`

| Argument | Meaning | Default / range |
|:--|:--|:--|
| diff | Unified diff text (required) | text |
| change_budget | Combined additions and removals | 300 / 1–10000 |
| file_budget | Number of file sections | 10 / 1–100 |

Returns counts, per-file added and removed line coordinates, common test paths, focused review suggestions, and budget status. The review effort label describes change size only, not security or a correctness pass. Git rename metadata, quoted UTF-8 paths with C-style escaping, file addition/deletion and mode-only changes are parsed. Each file now includes `change_kind`, `old_mode` and `new_mode`. Binary/copy/combined diffs remain unsupported.

### `review_python`

| Argument | Meaning | Default / range |
|:--|:--|:--|
| source | Python text (required) | text |
| path | Display label, not a file path to open | snippet.py |
| start_line | First original source line represented in snippet | 1 / 1–100000000 |
| complexity_threshold | Warning threshold of simple branch score | 10 / 2–50 |
| complete_module | Allow best-effort unused import hints | false |

The AST branch score starts at one, then counts selected control-flow branches, boolean transitions, match cases and comprehensions; nested callable bodies are scored independently.

### `review_javascript`

Supply `source`, optional `path`, `start_line` (1), and `language` (javascript, jsx, typescript, tsx). The Tree-sitter JavaScript grammar also recognizes JSX; TypeScript/TSX use their respective grammar entry points. Returns `syntax_ok`, `coverage`, bounded diagnostic findings and coordinates. The parser checks grammar, not semantics, types, framework validity or project configuration. If an installed grammar is missing/incompatible, `syntax_ok: null` and `coverage: unknown_parser_unavailable` prevent a false pass.

Python checks now also report mutable literal defaults, bare except, builtin name shadowing and possibly unused local bindings. Unused-local hints use compiler symbol tables plus conservative closure and reflection exclusions; they do not establish dead code. No source is executed.

### `review_json`

Supply `source` (strict JSON text), optional `path` and `start_line` (defaults `document.json`, 1). Grammar checks include arrays, objects, literals, strings and numbers, including valid large-exponent numbers. Repeated keys are identified per object using their decoded names and exact one-based line/column coordinates. The tool does not validate schemas; duplicate object keys are a warning because different readers may retain different values.

### `review_snapshot` — incremental review

A manifest is a small source-identity record, not a storage layer or attestation. Pass a batch of explicit source entries, then retain the returned metadata-only `manifest` for the next invocation.

```json
{
  "entries": [
    {"path":"inventory.py","source":"def count(): return 3"},
    {"path":"settings.json","source":"{\"quantity\":3}"}
  ],
  "complete_snapshot": true
}
```

Next, supply entries from the current edit and the previous response's `manifest` as `previous_manifest`. You may omit unchanged paths in a partial batch, or supply a previously computed SHA-256 digest instead of source. The tool never generates digests by opening files.

| Entry field | Meaning |
|:--|:--|
| path | Logical display label, unique per batch |
| source | Explicit UTF-8 file content or fragment |
| digest | Optional lowercase SHA-256 of exact UTF-8 text; required without source |
| language | Optional python, json, javascript, jsx, typescript, tsx, unknown; inferred from extension otherwise |
| complete | True for full files (default); false for fragments |
| start_line | Original line represented by first line; default 1, must equal 1 for complete files |

A supplied source and digest must match. Same-digest entries additionally need matching language, completeness, offset and review profile to skip an already reviewed file. Missing review stamp triggers analysis when source is supplied. Use `recheck_unchanged: true` to request another pass, and `complexity_threshold` to change the Python heuristic (2–50, default 10).

| Status / coverage | Meaning |
|:--|:--|
| added, changed | Identity metadata differs from previous manifest |
| unchanged | Identity metadata matches; may be checked if previously unchecked |
| removed | Not included in an explicitly complete inventory |
| omitted_unknown | Missing from a partial batch; prior metadata retained, current identity unknown |
| checked_complete / checked_fragment | Source was analyzed in this call; fragment results only cover text supplied |
| not_rechecked | Previously supplied review stamp and matching profile/digest; no analysis this call |
| unknown_digest_only / unknown_unsupported_language / unknown_input_limit / unknown_parser_unavailable | No syntax result available |

Outputs include per-file coverage, syntax status or null, finding counts, targeted test suggestions, deduplicated findings sorted by severity, and an updated metadata-only manifest.

**New in 0.3:** provide the previous report's `open_findings` array as `previous_findings` alongside `previous_manifest`. The existing `findings` array remains changed-only for backward compatibility. A separate `open_findings` array contains new findings (`state: current`) and supplied prior findings that remain relevant or uncertain (`carried_unchanged`, `carried_unknown`). A complete successful syntax review below the per-file finding cap replaces prior findings for that file; explicit removal clears them. Partial/unknown/invalid reviews preserve prior observations conservatively. `omitted_open_findings` reports the aggregate cap; preserve uncapped records separately if needed. A stamp saying `reviewed: true` means reviewed, **not clean**; stamps from callers are not independently verified. A null syntax result never means a pass.

Use `complete_snapshot: true` only when the supplied list represents the full inventory; otherwise omission never means deletion. Snapshot requests cap each manifest at 100 entries, each source at 256 KiB/6,000 LF-delimited lines, and combined raw source at 1 MiB. JSON nesting is capped at 100. Up to 100 distinct findings are returned per review; snapshot reports aggregate omitted findings from available per-source results. Run a focused direct review if a source's own cap is reached.

Example stdin request: `examples/snapshot.json`. The host can retain the returned manifest between calls; PatchPilot does not persist it.

### `export_sarif`

Converts an explicitly supplied `findings` array (including snapshot `open_findings`) to SARIF 2.1.0. Ordinary review rule identifiers, severity, source labels/locations, evidence designation and stable fingerprints are retained. The CLI `patchpilot sarif` accepts a findings array or a report object from stdin and writes SARIF JSON to stdout. No reports are written to disk automatically and no vulnerabilities or security claims are generated.

## Instruction template for coding agents

Add the following to your project-specific Codex/Claude instructions if you want a review after every edit:

```text
After each edit (including new code):
1. Supply only the current unified diff to PatchPilot review_diff.
2. For changed Python snippets, supply complete affected definitions or the
   affected module to review_python, with path label and correct line offset.
   Mark complete_module only if the entire module was supplied.
3. Review changed JSON with review_json and JS/TS/JSX/TSX with
   review_javascript. For repeated batches, carry the
   review_snapshot manifest forward and inspect previously unknown coverage.
4. Report error-level findings first; validate warnings and heuristics
   against the surrounding behavior before changing anything.
5. Fix verified problems, preserving existing behavior and scope.
   Re-run both reviews on the revised change. Run the smallest relevant
   project test set using the project's normal test tooling.
6. Finish with a summary of findings addressed, remaining limitations,
   and actual test results. Never claim tests passed unless they ran.
```

This is a caller-side convention, not an automatic watcher or enforcement hook. Python, JSON and JS/JSX/TS/TSX have the documented language-specific checks. Other languages retain diff tracking and test planning only; unknown coverage is not a syntax pass.

## Boundaries

- Each input is capped at 256 KiB and 6,000 lines. Diff sections: 100. Python AST: 20,000 nodes. Findings: 100. Test-plan line targets: first 30 added and first 30 removed lines per file, separately.
- Standard text unified diffs with file headers and hunks, Git C-style quoted UTF-8 labels, rename and mode-only metadata are supported. Binary, copy, non-UTF-8 labels and combined diffs are unsupported. File labels are never opened; timestamps are supported only when tab-separated.
- Syntactically valid code can still be wrong. Code fragments depending on omitted context may report syntax errors in isolation. Import hints are conservative, cannot resolve dynamic references or side effects, and must not be interpreted as proof of dead code.
- No type checking, dependency analysis, whole-project context, runtime behavior validation, security checks, test execution, automatic editing or formatting. Trailing whitespace is reported, not automatically deleted.
- Do not supply secrets or personal data. PatchPilot works with input text only, but the caller controls how text reaches its MCP host.

## Development

```sh
python -m pip install ".[test]"
ruff check patchpilot tests
black --check patchpilot tests
python -m unittest discover -s tests -v
```

Tests cover diff parsing, exact line mapping, malformed and bounded inputs, Python syntax/context, branch score, dictionary keys, definition and import hints, JSON grammar and duplicate coordinates, changed-only snapshot behavior, profile changes, digest-only coverage, findings caps and stable IDs, CLI output and the official MCP client over a real stdio session. Static JS/TS parsers and 4 Hypothesis property checks (75 generated examples each) were added. Local Linux Python 3.12 verification: 55/55 tests, Ruff and Black passed. The GitHub Actions workflow is configured for Python 3.10 and 3.12 on Linux, Windows and macOS; consult actual workflow results.

## Distribution status and migration

Version 0.3.0 preserves the existing four MCP tools and CLI commands, adds two tools, and keeps the old manifest fields. Review profiles now use 0.3.0, so old review stamps will not skip a changed-rule review; resupply source for full coverage. See [CHANGELOG.md](CHANGELOG.md).

The [server.json](server.json) follows the [official MCP Registry schema](https://static.modelcontextprotocol.io/schemas/2025-12-11/server.schema.json) and prepares future distribution through PyPI. It is metadata only; the package has not been published or listed in the registry. Install from source as shown above. A manually dispatched release workflow is prepared for future PyPI trusted publishing; it does not publish on pushes and requires an explicitly enabled publish input plus authorized PyPI trusted-publisher configuration.

MIT licensed. See [LICENSE](LICENSE) and [THIRD_PARTY.md](THIRD_PARTY.md).
