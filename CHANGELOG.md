# Changelog

## Unreleased

- Add the opt-in, read-only `git-staged` CLI for reviewing staged regular-file changes and their baselines in one command; MCP inputs are unchanged.

## 0.4.2

- Provide stable `INPUT_ENCODING` classification and zero-based raw-byte offset on invalid UTF-8 CLI input, retaining exit 2 and the human-readable error.
- Add cross-platform byte-exact regression cases distinguishing raw invalid bytes, valid UTF-8 replacement text and binary file redirection.
- Add a small, fixed ordinary code-quality comparison and v0.4.2 benchmark evidence; document scope and limitations without general superiority claims.

## 0.4.1

- Split `analysis.py` into compatible public facade, shared primitives, diff parser and Python review implementation.
- Decompose changed-file and compact report validation/classification into focused helpers; fix false unused-local hints caused by Python 3.12 inlined comprehensions.
- Reject invalid UTF-8 bytes explicitly, and distinguish no input from intentionally supplied empty complete files.
- Count exact source finding omissions, propagate incomplete coverage to changed/snapshot/compact and preserve prior observations rather than stamping a truncated review complete.
- Add versioned additive result schemas, independent self-review quality ratchet and regression coverage; streamline README quick start.

## 0.4.0

- Verify supplied post-change text and optional baseline against diff/path/hunk coordinates, including complete added files; separate changed, preexisting, unknown and immutable full-file parse findings.
- Add explicit TOML severity and complexity policies and reasoned heuristic-only inline suppression; report capped observations and policy diagnostics.
- Add Go/Java/C#/Dart static grammar checks and conservative JS/TS lexical/reachability hints.
- Compare caller-supplied simple Python and JS/TS call contracts, reporting unknown dynamic cases.
- Import already-generated external SARIF metadata without executing or discovering anything; preserve per-result/location identity and provenance.
- Add compact severity-aware projection and context-verified formatting-only suggestions, six tools and a manually selected MCP prompt.
- Generate versioned JSON result schemas and verify them with the real MCP client; optional manual integration examples.
- Previous manifest review stamps require revalidation under the new version/policy.

## 0.3.0

- Added JavaScript/JSX/TypeScript/TSX static syntax checks using Tree-sitter.
- Added conservative Python mutable-default, bare-except, builtin-shadowing and unused-local hints.
- Extended Git diff review to rename, C-style quoted paths and mode-only records.
- Added caller-supplied open findings with explicit coverage, changed-only compatibility and SARIF export.
- Added 4 Hypothesis property checks and Ruff/Black CI gates.
- Prepared registry metadata and a manual, opt-in trusted-publishing workflow; no package publication claimed.

## 0.2.0

- Added strict JSON grammar and decoded duplicate-key checks with line and column coordinates.
- Added explicit metadata-only snapshot review, source digests, changed-only processing, unknown coverage, review profile invalidation, and optional forced rechecks.
- Added stable finding IDs and deduplication; snapshot reports sort errors first.
- Added removed-line mappings and separate old/new test targets.
- Added typed MCP request schemas and standalone JSON/snapshot CLI commands.
- Existing `review_diff` and `review_python` arguments remain supported.
- JavaScript and TypeScript are explicitly not syntax checked; no parser dependency or external command is invoked.

## 0.1.0

- Initial unified-diff review, change budgets, Python syntax/context and maintainability checks, CLI, and MCP stdio.
