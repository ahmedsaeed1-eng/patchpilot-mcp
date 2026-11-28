# Contributing to PatchPilot

PatchPilot reviews explicitly supplied text for ordinary correctness and
maintainability. Keep proposals within this contract: no directory discovery,
source execution, automatic edits, network calls, credential access, security
scanning or autonomous review-and-fix loops.

## Local development

Use Python 3.10+ and a virtual environment.

```sh
python -m venv .venv
# Activate using your shell's documented method.
python -m pip install -e ".[test]"
ruff check patchpilot tests
black --check patchpilot tests
python -m unittest discover -s tests -v
```

For each change, add an isolated test using small, original fixture text.
Use deterministic observations, precise locations and conservative diagnostics;
be explicit when input or coverage is incomplete. Don't claim a clean report
proves that the source is correct. Keep new dependencies narrowly justified.

## First contributions

These are starting points, not assigned or already-open issues:

- Add an Arabic or other Unicode display-label fixture to an existing test.
- Improve a CLI example using original, short sample code.
- Clarify an error message or document a parser limitation.
- Add a test for a documented supported syntax case.

Open a focused issue before proposing substantial behavioral changes. Explain
the problem, expected behavior, supplied input (synthetic and non-confidential),
and how the proposed tests show the improvement. For a pull request, include
the exact checks run and disclose any checks you could not run.
