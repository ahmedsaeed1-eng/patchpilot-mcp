# Version 0.4.1 release evidence

Local verification of the source in Linux x86-64, Python 3.12, with declared parser and MCP dependencies installed:

- 86/86 unittest tests passed, including actual MCP stdio calls and result schema validation.
- Ruff 0.17.6 and Black 26.10.1 passed all 30 Python files.
- The strict repository self-review passed all 30 Python files: zero findings, coverage failures, omissions or suppressions; default branch threshold 10, no exceptions or allowlist. This is a bounded static review, not proof that the software is error-free.
- An independent focused regression run passed the five UTF-8, empty input, finding-cap, scope and compatibility tests present at review time. A separate diff-parser differential check compared 2,247 benign fixtures against the prior implementation (4,494 exact parser/report comparisons passed).
- Branch-inclusive coverage: 85.45% (1,891/2,176 statements and 746/910 branches; 22 coverage files combined, 3 skipped duplicate files). The CLI subprocesses were included; the real stdio MCP subprocess did not save coverage at termination, though its protocol tests passed.
- The generated versioned result contracts are valid Draft 2020-12 JSON Schema, and `server.json` validates against the official MCP Registry schema.
- Verified v0.4.1 CLI demonstration: 86 decoded frames, 960×540, 19.78 seconds, actual changed/preexisting, compact and TypeScript diagnostics.
- A fresh three-repeat synthetic benchmark smoke confirmed the same 60-file/two-edit workload, identical full/incremental open findings, and 60 versus 2 source reviews. Published timing/token measurements in `benchmarks/` remain explicitly attributed to v0.4.0, not extrapolated to this release.
- Local wheel and source archive builds and Twine checks passed; isolated wheel import and CLI smoke passed.

Remote CI, Docker, desktop host integration and pre-commit runner execution are not established by these local results. No package or registry publication is implied by this source evidence.
