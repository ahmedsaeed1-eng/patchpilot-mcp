# Changelog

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
