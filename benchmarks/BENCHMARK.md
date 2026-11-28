# PatchPilot v0.4.2 benchmark update

The v0.4.2 candidate reran the same authored 60-file/two-edit workload with eleven repetitions and two warmups after strict encoding changes. The raw result is [results-v042/results.json](results-v042/results.json), tied to aggregate runtime source SHA-256 `ca7db1b7b18ea2154650ab04ee05fe7181846c8f571742bc002466ac8928e9b1`.

- Full/incremental exact input bytes: 272,833 / 29,393 (89.227% reduction).
- Full/incremental exact o200k_base tokens, tiktoken 0.14.0: 76,427 / 11,149 (85.412% reduction). Not billed API usage.
- Full/incremental median sum of local CLI wall times: 402.489 / 149.987 ms (2.683× ratio). Not a cross-machine speed guarantee.
- Matching full/incremental manifests, open finding identities and common diff results; 60 vs 2 freshly checked files.
- Near-limit 261,888-byte valid JSON: 70.210 ms median, 77.410 ms p95 nearest-rank; 11 local repetitions.
- Sixteen hand-labeled synthetic fixtures matched all 13 expected observations without extras on this particular set. Not a real-world accuracy claim.

The earlier v0.4.0 evidence and complete reproducibility method appear below. The separate narrow comparison with selected Ruff and local Semgrep ordinary lint patterns is [comparison/README.md](comparison/README.md). These tools have substantially different rules and purposes.

---

# PatchPilot benchmark: explicit edit review

## Result at a glance

Measured on a **deterministic synthetic 60-file project** (48 Python modules,
8 JSON configurations, and 4 TypeScript modules), with two edited files.
The v0.4 changed-only path analyzed two supplied changed sources rather than
all 60, while receiving a complete digest inventory, the caller-retained
prior manifest and prior open findings. Both paths also received exactly
the same explicit four-line-churn unified diff.

| Same-workload metric | v0.4 full fresh review | v0.4 incremental review |
|---|---:|---:|
| Files freshly analyzed | 60 | 2 |
| Exact UTF-8 input bytes | 272,833 | 29,393 |
| Exact Unicode input characters | 272,246 | 29,371 |
| Input token count, `o200k_base` | 76,427 | 11,149 |
| Median end-to-end local CLI wall time | 330.924 ms | 106.526 ms |
| p95 nearest-rank local CLI wall time | 363.700 ms | 120.679 ms |

This measured workload sent **89.227% fewer input bytes**
and **85.412% fewer input tokens under the named tokenizer**,
and the full-to-incremental median local CLI latency ratio was
**3.107×**. These are results for the workload below, not general
guarantees for arbitrary repositories, model prompts or API bills.

A one-time initial full review was required to prime the manifest. Its
snapshot request was 272,076 UTF-8 bytes, or
76,202 tokens under the same tokenizer, and that single
cold CLI run measured 290.742 ms. This cost is explicitly separate
from the steady-state comparison.

## What was measured

- The generator makes 60 fictional files with ordinary inventory
  calculations and configuration data. The updated full source is
  253,795 UTF-8 bytes; the two edited complete sources are 7,610 bytes.
- The first review supplies all files. A known duplicate JSON object key
  is intentionally present and retained between reviews.
- The next edit changes one Python options dictionary (introducing a
  duplicate constant key) and a TypeScript calculation constant.
- Both measured paths supply the **same 758-byte diff** to the diff CLI.
  The full path additionally supplies all 60 complete updated sources
  in a new snapshot. The incremental path additionally supplies complete
  changed source for two files, digest-only entries for all 58 unchanged
  files, the entire previous manifest, and previous open findings.
- The harness asserts identical 60-file result manifests, identical
  explicit-diff reports, and identical two open-finding identities,
  paths and coordinates in both paths. It also asserts the incremental
  path marks the 58 unchanged paths `not_rechecked` and analyzes exactly
  the two changed files. The unchanged files were **not** freshly analyzed.
- JSON request strings use UTF-8, compact separators, literal Unicode and
  the final newline. Counts include the full snapshot stdin and separate
  diff stdin (both paths), including incremental metadata.
- Timing is the sum of two local CLI subprocess wall times (snapshot and
  diff), including launch and output serialization. Input preparation and
  result parsing are outside the timing. Both paths ran two warmups and
  eleven measured repetitions, alternating path order. The report includes
  all measured times; with eleven repetitions p95 nearest-rank is the
  maximum observed time, not a stable production tail estimate.
- Token counts were calculated locally by the actual `tiktoken` package
  **0.14.0**, encoding **`o200k_base`**. Each exact stdin string was
  encoded separately and counts summed. PatchPilot did not call a model
  or provider, and these are not actual API usage or billable token counts.

Environment: Python 3.12.14, Linux
x86_64. The toolkit used the supplied checkout
and its installed grammar dependencies; no remote project discovery or
user source was sent anywhere.

## v0.3 comparison

The exact same synthetic workload also ran against public v0.3.0. These
are separate measurements in the same cloud environment, not a controlled
cross-version regression claim.

| Metric | v0.3.0 | v0.4.0 |
|---|---:|---:|
| Full input bytes | 272,833 | 272,833 |
| Incremental input bytes | 28,373 | 29,393 |
| Byte reduction | 89.601% | 89.227% |
| Character reduction | 89.586% | 89.212% |
| Full / incremental tokenizer input | 76,427 / 10,189 | 76,427 / 11,149 |
| Tokenizer input reduction | 86.668% | 85.412% |
| Full / incremental median local CLI wall time | 292.634 / 97.256 ms | 330.924 / 106.526 ms |
| Full-to-incremental median ratio | 3.009× | 3.107× |

Source identity:

- v0.3.0: public commit `5bc8c68fef657060bb3e1a1e30b00b7e623eb1ca`. Each of its nine local
  Python modules was compared against the commit's GitHub blob SHA before
  measurement. Aggregate Python source SHA-256:
  `b88c219f4f446aa5dd1ae4558470344703e6c49592dd447f76fa4dc242996849`.
- v0.4.0: final corrected local core (80 tests passed), measured before publication.
  Aggregate Python source SHA-256:
  `ec84f64a3cc12cca8de7dc2dcf566aa8a8c06dee36e1bc1c9bf7a8efd5788003`.
  This is the source identity measured, not a claim about unmeasured
  future revisions. The harness computes this identity from sorted
  Python module filenames and bytes separated by NULs.

## Near-input-limit latency

The benchmark also supplies a **valid 261,888-byte structured JSON document**
with 1,200 fictional inventory objects and deterministic padding. This is
99.902% of the documented 262,144-byte (256 KiB) cap. It is an ordinary valid
document, not malformed-input stress testing. All warmups and measured
runs returned syntax success and no findings.

| Local JSON review | v0.3.0 | v0.4.0 |
|---|---:|---:|
| Measured repeats | 11 | 11 |
| Median CLI wall time | 50.583 ms | 54.264 ms |
| p95 nearest-rank | 71.283 ms | 55.719 ms |

## Ordinary quality check fixtures

The hand-labeled dataset contains **16 deliberately selected synthetic
fixtures**, including three clean controls, covering repeated dictionary
and JSON keys, direct unreachable statements, duplicate definitions, unused
imports/locals, mutable defaults, bare except, built-in shadowing, branch
score and Python/JSON/TypeScript syntax.

Both versions matched the expected code and one-based line observations on
all 16 of 16 fixtures: 13 expected observations matched, zero missing and
zero unexpected. The complete labels and observed reports are retained.
These are targeted rule-contract checks, **not** a representative
real-world corpus, and this result does not establish a real-world
false-positive rate, precision, recall, or full code correctness. These synthetic fixtures are separate from the small public commit
sample below.

## Independent public commit checks

Three official, permissively licensed public commits were selected before
running the tool. Each changed file was retrieved in its entirety at the
fixed parent and commit revisions and manually reviewed for supported
ordinary correctness/maintainability observations. Labels were written
before evaluation. Original source blob SHAs and license blob SHAs were
verified against GitHub; sample sources were supplied as text only,
never imported or executed.

| Public project and fixed commit | Changed file | Manual label and observed result |
|---|---|---|
| [Click: remove unused import](https://github.com/pallets/click/commit/73a3eba573d19265820b3184137fecde1e3afc77) | `click/exceptions.py` | Before: unused `sys` at line 1, detected. After: no finding; upstream removes the import. |
| [jsonschema: remove unused import](https://github.com/python-jsonschema/jsonschema/commit/e5f12dde9e5769020e8f0625c64bbf875e83e8fd) | `jsonschema/tests/test_cli.py` | Before: unused `os` at line 5, detected. After: no finding. |
| [PyPA sampleproject: keyword metadata](https://github.com/pypa/sampleproject/commit/45225b8095590e6f03790dd77ccb92671bc3c788) | `setup.py` | Non-covered packaging metadata edit, valid Python; no supported observation expected or reported before or after. |

The v0.4 result: six complete source snapshots, two expected observations,
two matched at their labeled lines, zero missing, zero unexpected. Both
post-edit files and the two metadata-control snapshots had no findings.
All six parsed successfully. Thus there were **zero observed unexpected
findings on this tiny selected sample**, not an estimated general
false-positive rate. Two known unused-import edits cannot establish
broader detection quality or real-world precision, recall, or specificity.
The sample intentionally avoids security changes and does not represent
the toolkit's full set of languages or checks.

Attribution and revision-specific licenses:

- Click: copyright Armin Ronacher and contributors; the
  [fixed revision license](https://github.com/pallets/click/blob/73a3eba573d19265820b3184137fecde1e3afc77/LICENSE)
  uses BSD-style three-condition redistribution terms.
  Parent `ba3f66f1f6ddab5f8e4b9e0f2e94f588315f878f`.
- jsonschema: copyright Julian Berman; [MIT license](https://github.com/python-jsonschema/jsonschema/blob/e5f12dde9e5769020e8f0625c64bbf875e83e8fd/COPYING).
  Parent `18510ad3e5fe640c8f7a4ab375788aa45c2c0536`.
- PyPA sampleproject: copyright Python Packaging Authority; [MIT license](https://github.com/pypa/sampleproject/blob/45225b8095590e6f03790dd77ccb92671bc3c788/LICENSE.txt).
  Parent `3b0207a3396b634e41af20e82e0c710194d5f5dd`.

The exact before and after source SHA identities, manual labels, license
hashes and observed results are in `public-samples.json` and
`results-v04-final/public-samples-results.json`. The optional evidence
archive includes the six complete source texts with their original
license notices. No endorsement by the source projects is implied.

To reproduce independently, retrieve each labeled file exactly at the
listed parent and commit (for example, from a local checkout using
`git show <revision>:<path>`), and the fixed commit's license text. Place
them as `public-samples/<sample-id>/before.py`, `after.py` and
`LICENSE.txt`. The evaluator rejects any byte difference from the
recorded Git blob identities. Run:

```sh
python public_samples.py --project-dir /path/to/patchpilot-checkout \
  --samples-dir public-samples --out public-samples-results.json
```

## Reproduce

Use Python 3.10 or later and a checkout of the version being measured.
Install that checkout's documented dependencies in a separate environment.
The optional named tokenizer is independently installed if you want input
token counts; its public vocabulary must be available locally.

```sh
python -m pip install tiktoken==0.14.0
python benchmark.py \
  --project-dir /path/to/patchpilot-checkout \
  --out results \
  --repeats 11 --warmups 2 \
  --tokenizer o200k_base \
  --source-ref <measured-commit-or-source-label>
```

Omit `--tokenizer` for byte and character counts only. The script makes its
own synthetic sources and explicit diff and saves the exact raw stdin
payloads, the snapshot and diff results, the near-limit request and result,
plus `results.json`. It never discovers repository files or invokes a
scanner against external targets. Only the specified local checkout's CLI
entry point is invoked. The harness generates the workload deterministically;
runtime naturally varies with hardware and environment.

## Limitations

This is a local, synthetic comparison with a one-time baseline and matching
known finding identities, not a model benchmark. The tool does not
freshly analyze unchanged files, certify correctness or run project tests.
Real workflows incur file-reading, digest construction and tracking
costs, which are not timed. Message framing, MCP schemas, output/model
tokens, prompts, caching, provider billing, API latency, and agent
reasoning are outside the counts. No actual LLM calls, billing simulations,
or provider-cost estimates were made. Different edit sizes, manifest
sizes, input languages, and machines will change the results.
