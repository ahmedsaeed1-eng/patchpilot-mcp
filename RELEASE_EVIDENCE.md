# Version 0.4.2 release evidence

Local independent source candidate based on GitHub main `9dcd7f79a6b137442321c6256595a5b08e4e5fc4`. Runtime aggregate source SHA-256 `ca7db1b7b18ea2154650ab04ee05fe7181846c8f571742bc002466ac8928e9b1` matches the measured benchmark result.

- 89/89 unittest tests passed on Linux x86-64 Python 3.12, including actual MCP stdio calls and result schema validation. Binary stdin `FF`, binary file redirection and nonserializable surrogate inputs reject as encoding errors; valid UTF-8 replacement text remains a Python syntax error and Arabic text parses successfully.
- Ruff 0.17.6, Black 26.10.1 and strict self-review all pass for 32 Python files, including the fixed comparison harness. Zero findings, coverage failures, omissions or suppressions with default threshold 10 and no allowlist.
- Branch-inclusive coverage 85.48% (1,898/2,183 statements and 746/910 branches; 24 coverage files combined, five duplicate files skipped). CLI subprocesses are included; the real stdio MCP subprocess still did not save coverage at termination, though protocol tests passed.
- Existing generated result-contract check and official MCP registry server metadata validation passed. No successful result API shape changes; the new CLI error fields are additive.
- [Measured v0.4.2 changed-only result](benchmarks/results-v042/results.json): 60 synthetic files, two edits, equal complete manifests/open finding identities, 11 repetitions and two warmups, 89.227% fewer exact request bytes, 85.412% fewer o200k_base tokenizer tokens, 2.683× local median latency ratio. This is not billed API usage or a real-world performance guarantee.
- [Fixed comparison](benchmarks/comparison/README.md) executed the stated versions of PatchPilot, Ruff and Semgrep on 14 authored ordinary lint fixtures with narrow selected rules. PatchPilot detected 8/9, Ruff 9/9, local Semgrep patterns 4/5 covered positives. No covered clean controls produced findings. Unequal rule scopes and small convenience sample prohibit broad superiority, security or generalized false-positive claims.

The historical v0.4.1 release evidence follows; its demo remains labeled 0.4.1, and the prior v0.4.0 benchmark slide remains historical. Cloud host integration and actual Windows execution are not established by the local byte-exact Linux tests; the regression uses Python subprocess bytes rather than shell text pipelines.

---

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
