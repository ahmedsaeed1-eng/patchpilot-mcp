"""Maintainer-only review of this repository's explicitly selected Python sources."""

from pathlib import Path

from patchpilot.changed import review_source

ROOT = Path(__file__).resolve().parents[1]
SOURCE_DIRS = ("patchpilot", "tests", "tools", "benchmarks", "benchmarks/comparison")


def source_paths():
    for directory in SOURCE_DIRS:
        yield from sorted((ROOT / directory).glob("*.py"))


def evaluate(report, label):
    """Reject every finding, incomplete coverage, or suppression."""
    failures = []
    if report["syntax_ok"] is not True or report.get("omitted_findings"):
        failures.append(f"{label}: incomplete syntax/finding coverage")
    if report.get("suppressed_findings") or report.get("policy_diagnostics"):
        failures.append(f"{label}: unexpected suppression or policy diagnostic")
    for finding in report["findings"]:
        failures.append(
            f"{label}:{finding['line']} {finding['code']}: {finding['message']}"
        )
    return failures


def main():
    failures = []
    paths = list(source_paths())
    for path in paths:
        label = path.relative_to(ROOT).as_posix()
        report = review_source(path.read_text(encoding="utf-8"), label)
        failures.extend(evaluate(report, label))
    for error in failures:
        print(error)
    print(
        f"Self-review: {len(paths)} Python files, {len(failures)} findings or coverage failures; no suppression or exceptions configured."
    )
    return int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(main())
