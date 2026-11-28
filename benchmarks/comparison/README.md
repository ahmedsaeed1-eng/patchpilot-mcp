# Fixed Python maintainability comparison

This is a **narrow, synthetic fixture comparison**, not a vulnerability assessment, general scanner evaluation, speed benchmark, or claim of tool superiority. The 14 small modules in `cases.json` are authored for this experiment. Each fixture has one hand-labeled category, an expected issue/no-issue outcome, and (for positive cases) a label line. Modules are supplied as text and never executed. The runner has no target-file or repository input option; it materializes only these fixed fixtures.

## Actual measured results

PatchPilot 0.4.2, Ruff 0.17.6, Semgrep 1.187.0 (local custom syntax patterns). Dataset: 9 issue cases and 5 clean controls.

| Selected configuration | Detected issue cases | Missed issue cases | Clean controls clear | Extra findings on clean controls | Category not covered |
| --- | ---: | ---: | ---: | ---: | ---: |
| PatchPilot four mapped rules | 8 | 1 | 5 | 0 | 0 |
| Ruff B006, E722, F601, F401 | 9 | 0 | 5 | 0 | 0 |
| Semgrep three local patterns, two categories only | 4 | 1 | 2 | 0 | 7 |

All three columns describing detection are **case counts**, not total finding counts. Semgrep's denominator is intentionally different: its local rules cover the five positive and two negative cases for mutable defaults and bare exceptions only. Its selected patterns are not Semgrep's entire rule ecosystem. Do not interpret the seven uncovered cases as missed detections.

The extra positive factory-default case (`list()`) is detected by Ruff's selected rule but not by PatchPilot's literal/comprehension heuristic or the two literal-only Semgrep patterns. The two Semgrep bare-exception matches begin at the surrounding `try` statement rather than the labeled `except` line; the associated match still detects the intended category. PatchPilot and Ruff reported the labeled line in every detected positive fixture.

## Mappings and scope

| Fixture category | PatchPilot | Ruff | Local Semgrep |
| --- | --- | --- | --- |
| Mutable default argument | `MUTABLE_DEFAULT` | `B006` | Literal list/dictionary patterns only |
| Bare exception handler | `BARE_EXCEPT` | `E722` | Bare-handler structural pattern |
| Repeated literal dictionary key | `DUPLICATE_LITERAL_KEY` | `F601` | Not included |
| Possibly unused import, complete module | `POSSIBLY_UNUSED_IMPORT` | `F401` | Not included |

PatchPilot review is called with explicit complete source for every fixture and requires confirmed syntax/coverage. Ruff runs with only the four listed rule codes, isolated configuration, and no cache. Semgrep uses the included YAML with metrics and version checks disabled, and asserts that every fixed fixture was scanned without processing errors. No security rules, external target discovery, external rule downloads, or exploit checks participate.

The cases are a convenience sample authored by us, not a representative corpus or independently sampled labels. Passing clean controls does not establish a real-world false-positive rate. The categories cover different semantics and pattern precision. No performance, security effectiveness, universal accuracy, or direct superiority inference is justified.

## Reproduce

From the PatchPilot checkout, install the project's normal dependencies and the comparison tool versions (Ruff 0.17.6; optionally Semgrep 1.187.0). Ensure the tool executables are on PATH. Then:

```sh
PYTHONPATH=. RUFF_COMMAND=ruff SEMGREP_COMMAND=semgrep \
  python benchmarks/comparison/compare.py > comparison-local.json
```

Omit `SEMGREP_COMMAND` for PatchPilot and Ruff only. If the installed Semgrep distribution exposes a separate `pysemgrep` entry point, that is also supported. The output retains raw PatchPilot/Ruff reports, case-partitioned Semgrep findings, the complete Semgrep response, tool versions, dataset hash and computed counts. Temporary filenames and other transient tool metadata may vary; compare `summary`, not byte equality of raw tool output. The archived actual run is `results.json`.
