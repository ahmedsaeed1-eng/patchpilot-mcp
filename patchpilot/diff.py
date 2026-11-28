"""Bounded unified diff parsing and review."""

import re
from dataclasses import dataclass, field
from .common import (
    MAX_FILES,
    MAX_FINDINGS,
    MAX_LINES,
    InputError,
    bounded,
    finding,
    no_input,
)

HUNK = re.compile(r"^@@ -(\d{1,9})(?:,(\d{1,9}))? \+(\d{1,9})(?:,(\d{1,9}))? @@(?:.*)$")


@dataclass
class ChangedFile:
    old: str
    new: str
    added: int = 0
    removed: int = 0
    hunks: int = 0
    added_lines: list[int] = field(default_factory=list)
    removed_lines: list[int] = field(default_factory=list)
    old_context: list[tuple[int, str]] = field(default_factory=list)
    new_context: list[tuple[int, str]] = field(default_factory=list)
    old_ranges: list[tuple[int, int]] = field(default_factory=list)
    new_ranges: list[tuple[int, int]] = field(default_factory=list)
    old_eof: int | None = None
    new_eof: int | None = None
    old_end: int = -1
    new_end: int = -1
    old_mode: str | None = None
    new_mode: str | None = None
    renamed: bool = False
    rename_from: str | None = None
    rename_to: str | None = None
    header_seen: bool = False
    git_header: bool = False
    new_file: bool = False
    deleted_file: bool = False

    @property
    def change_kind(self):
        if self.renamed:
            return "renamed"
        if self.old == "/dev/null" or self.new_file:
            return "added"
        if self.new == "/dev/null" or self.deleted_file:
            return "deleted"
        if not self.hunks and self.old_mode != self.new_mode:
            return "mode_changed"
        return "modified"

    @property
    def path(self) -> str:
        return self.new if self.new != "/dev/null" else self.old


def _path_escape(text, i):
    escapes = {
        "a": 7,
        "b": 8,
        "t": 9,
        "n": 10,
        "v": 11,
        "f": 12,
        "r": 13,
        '"': 34,
        "\\": 92,
    }
    if i >= len(text):
        raise InputError("Truncated quoted path escape")
    ch = text[i]
    i += 1
    if ch in escapes:
        return escapes[ch], i
    digits = ch + text[i : i + 2]
    if len(digits) == 3 and all(c in "01234567" for c in digits):
        value = int(digits, 8)
        if value <= 255:
            return value, i + 2
    raise InputError("Invalid Git C-style path escape")


def _quoted_token(text: str) -> tuple[str, str]:
    if not text.startswith('"'):
        raise InputError("Expected quoted path")
    raw = bytearray()
    i = 1
    while i < len(text):
        ch = text[i]
        i += 1
        if ch == '"':
            try:
                return raw.decode("utf-8"), text[i:]
            except UnicodeError as exc:
                raise InputError("Quoted path is not UTF-8") from exc
        if ch != "\\":
            raw.extend(ch.encode("utf-8"))
            continue
        value, i = _path_escape(text, i)
        raw.append(value)
    raise InputError("Unterminated quoted path")


def _decode_label(value, timestamp):
    if value.startswith('"'):
        value, rest = _quoted_token(value)
        if rest and not (timestamp and rest.startswith("\t")):
            raise InputError("Unexpected text after quoted path")
    elif timestamp:
        value = value.split("\t", 1)[0]
    return value


def label(value: str, side: str = "", *, timestamp: bool = True) -> str:
    value = _decode_label(value, timestamp)
    if not value or len(value) > 1024 or "\x00" in value:
        raise InputError("Empty, overlong or NUL-containing diff path")
    if side and value.startswith(side + "/"):
        value = value[2:]
    if not value:
        raise InputError("Empty diff path")
    return value


def _quoted_git_paths(text):
    old, rest = _quoted_token(text)
    if not rest.startswith(" "):
        raise InputError("Malformed Git file header")
    new = label(rest[1:], timestamp=False)
    old = label(old, "a", timestamp=False) if not old.startswith('"') else old
    return old, new[2:] if new.startswith("b/") else new


def _git_paths(text):
    if text.startswith('"'):
        return _quoted_git_paths(text)
    # Git leaves simple spaces unquoted. Prefer the split with identical paths;
    # rename metadata / actual file headers override the tentative path pair.
    positions = [m.start() for m in re.finditer(r' (?=b/|")', text)]
    if not positions:
        raise InputError("Malformed Git file header")
    candidates = []
    for pos in positions:
        try:
            old = label(text[:pos], "a", timestamp=False)
            new = label(text[pos + 1 :], "b", timestamp=False)
        except InputError:
            continue
        candidates.append((old, new))
    if not candidates:
        raise InputError("Malformed Git paths")
    return next((p for p in candidates if p[0] == p[1]), candidates[-1])


def _apply_rename(current):
    if bool(current.rename_from) != bool(current.rename_to):
        raise InputError("Incomplete rename metadata")
    if not current.rename_from or not current.rename_to:
        return
    current.renamed = True
    if current.header_seen and (
        current.old != current.rename_from or current.new != current.rename_to
    ):
        raise InputError("Rename metadata does not match file headers")
    current.old, current.new = current.rename_from, current.rename_to


def _validate_rename_modes(current):
    if current.renamed and (
        current.new_file
        or current.deleted_file
        or current.rename_from == current.rename_to
    ):
        raise InputError("Invalid rename metadata")


def _validate_modes(current):
    if current.new_file and current.deleted_file:
        raise InputError("Conflicting file modes")
    _validate_rename_modes(current)
    if (
        current.new_file
        and current.old_mode is not None
        or current.deleted_file
        and current.new_mode is not None
    ):
        raise InputError("Conflicting add/delete mode metadata")


def _validate_paired_modes(current):
    if (
        not current.new_file
        and not current.deleted_file
        and bool(current.old_mode) != bool(current.new_mode)
    ):
        raise InputError("Incomplete mode metadata")


def _validate_null_headers(current):
    if current.new_file:
        if current.header_seen and current.old != "/dev/null":
            raise InputError("New file metadata disagrees with header")
        current.old = "/dev/null"
    if current.deleted_file:
        if current.header_seen and current.new != "/dev/null":
            raise InputError("Deleted file metadata disagrees with header")
        current.new = "/dev/null"
    _validate_paired_modes(current)


def _require_file_change(current):
    if not current.hunks and not (
        current.renamed
        or current.new_file
        or current.deleted_file
        or current.old_mode != current.new_mode
    ):
        raise InputError(f"No hunks or supported metadata changes for {current.path}")


def _finish_file(current, files, seen_paths):
    if current is None:
        return
    _apply_rename(current)
    _validate_modes(current)
    _validate_null_headers(current)
    _require_file_change(current)
    if current.path == "/dev/null" or current.path in seen_paths:
        raise InputError("Invalid or repeated file section")
    seen_paths.add(current.path)
    files.append(current)
    if len(files) > MAX_FILES:
        raise InputError(f"Diff exceeds {MAX_FILES} files")


_METADATA = (
    "index ",
    "similarity index ",
    "dissimilarity index ",
    "rename from ",
    "rename to ",
    "old mode ",
    "new mode ",
    "new file mode ",
    "deleted file mode ",
)


def _metadata_mode(current, row):
    mode = row.rsplit(" ", 1)[1]
    if not re.fullmatch(r"[0-7]{6}", mode):
        raise InputError("Invalid Git mode")
    if row.startswith(("old mode ", "deleted file mode ")):
        if current.old_mode is not None:
            raise InputError("Repeated old mode")
        current.old_mode = mode
        current.deleted_file = row.startswith("deleted file mode ")
    else:
        if current.new_mode is not None:
            raise InputError("Repeated new mode")
        current.new_mode = mode
        current.new_file = row.startswith("new file mode ")


def _metadata_rename(current, row):
    side = "rename_from" if row.startswith("rename from ") else "rename_to"
    if getattr(current, side) is not None:
        raise InputError("Duplicate rename metadata")
    setattr(current, side, label(row.split(" ", 2)[2], timestamp=False))


def _require_metadata_section(current):
    if (
        current is None
        or not current.git_header
        or current.header_seen
        or current.hunks
    ):
        raise InputError("Unexpected Git metadata outside a file section")


def _metadata(current, row):
    _require_metadata_section(current)
    if row.startswith("index "):
        if not re.fullmatch(
            r"index [0-9a-fA-F]{4,64}\.\.[0-9a-fA-F]{4,64}(?: [0-7]{6})?", row
        ):
            raise InputError("Invalid Git index metadata")
    elif row.startswith(("similarity index ", "dissimilarity index ")):
        m = re.fullmatch(r"(?:similarity|dissimilarity) index ([0-9]{1,3})%", row)
        if m is None or int(m.group(1)) > 100:
            raise InputError("Invalid Git similarity metadata")
    elif row.startswith(("rename from ", "rename to ")):
        _metadata_rename(current, row)
    else:
        _metadata_mode(current, row)


def _file_headers(lines, i, current, files, seen_paths):
    if i + 1 >= len(lines) or not lines[i + 1].startswith("+++ "):
        raise InputError(f"Missing new-file header at diff line {i+1}")
    if current is None or current.header_seen:
        _finish_file(current, files, seen_paths)
        current = ChangedFile("", "")
    current.old = label(lines[i][4:], "a")
    current.new = label(lines[i + 1][4:], "b")
    current.header_seen = True
    if current.old == current.new == "/dev/null":
        raise InputError("Invalid null paths")
    return current


def _hunk_ranges(current, match):
    if current is None or not current.header_seen:
        raise InputError("Hunk must follow file headers")
    old, old_count, new, new_count = (
        int(v) if v is not None else 1 for v in match.groups()
    )
    _validate_ranges(old, old_count, new, new_count)
    if old < current.old_end or new < current.new_end:
        raise InputError("Hunks overlap or are out of order")
    current.old_end, current.new_end = old + old_count, new + new_count
    current.old_ranges.append((old, old_count))
    current.new_ranges.append((new, new_count))
    current.hunks += 1
    return old, old_count, new, new_count


def _validate_range_starts(old, old_count, new, new_count):
    if (old == 0 and old_count) or (new == 0 and new_count):
        raise InputError("Nonempty ranges must begin at line 1 or later")


def _validate_ranges(old, old_count, new, new_count):
    if (
        old_count > MAX_LINES
        or new_count > MAX_LINES
        or old + old_count > 10**8
        or new + new_count > 10**8
        or not (old_count or new_count)
    ):
        raise InputError("Hunk count or line number is outside supported bounds")
    _validate_range_starts(old, old_count, new, new_count)


@dataclass
class _HunkCursor:
    old: int
    old_left: int
    new: int
    new_left: int
    last_kind: str | None = None
    prior_line: bool = False

    def eof_marker(self, current):
        if self.last_kind in (" ", "-"):
            current.old_eof = self.old - 1
        if self.last_kind in (" ", "+"):
            current.new_eof = self.new - 1

    def old_line(self, current, kind, value):
        current.old_context.append((self.old, value))
        if kind == "-":
            current.removed_lines.append(self.old)
            current.removed += 1
        self.old += 1
        self.old_left -= 1

    def new_line(self, current, kind, value, issues):
        current.new_context.append((self.new, value))
        if kind == "+":
            current.added += 1
            current.added_lines.append(self.new)
            if value.endswith((" ", "\t")):
                issues.append(
                    finding(
                        "TRAILING_WHITESPACE",
                        "info",
                        "fact",
                        current.path,
                        self.new,
                        "Added line ends in whitespace.",
                        "Consider removing it only if the format permits; Markdown or string contents may require it.",
                    )
                )
        self.new += 1
        self.new_left -= 1

    def line(self, current, row, issues, i):
        if not row or row[0] not in " +-":
            raise InputError(f"Invalid hunk body at diff line {i+1}")
        kind, value = row[0], row[1:]
        self.last_kind = kind
        if kind in " -":
            self.old_line(current, kind, value)
        if kind in " +":
            self.new_line(current, kind, value, issues)
        if self.old_left < 0 or self.new_left < 0:
            raise InputError(f"Hunk counts do not match at diff line {i+1}")
        self.prior_line = True


_EOF_MARKER = "\\ No newline at end of file"


def _consume_hunk(lines, i, current, match, issues):
    cursor = _HunkCursor(*_hunk_ranges(current, match))
    i += 1
    while cursor.old_left or cursor.new_left:
        if i >= len(lines):
            raise InputError("Truncated hunk")
        row = lines[i]
        if row == _EOF_MARKER and cursor.prior_line:
            cursor.eof_marker(current)
            cursor.prior_line = False
        else:
            cursor.line(current, row, issues, i)
        i += 1
    if i < len(lines) and lines[i] == _EOF_MARKER and cursor.prior_line:
        cursor.eof_marker(current)
        i += 1
    return i


def parse_diff(text: str) -> tuple[list[ChangedFile], list[dict]]:
    lines = bounded(text, name="diff")
    files, issues = [], []
    current = None
    i = 0
    seen_paths = set()
    while i < len(lines):
        row = lines[i]
        if row.startswith("diff --git "):
            _finish_file(current, files, seen_paths)
            old, new = _git_paths(row[11:])
            current = ChangedFile(old, new, git_header=True)
            i += 1
        elif row.startswith(
            ("Binary files ", "GIT binary patch", "copy from ", "copy to ")
        ):
            raise InputError("Binary and copy diffs are unsupported")
        elif row.startswith(_METADATA):
            _metadata(current, row)
            i += 1
        elif row.startswith("--- "):
            current = _file_headers(lines, i, current, files, seen_paths)
            i += 2
        elif match := HUNK.fullmatch(row):
            i = _consume_hunk(lines, i, current, match, issues)
        elif not row.strip():
            i += 1
        else:
            raise InputError(f"Unsupported diff syntax at input line {i+1}")
    _finish_file(current, files, seen_paths)
    if not files:
        raise InputError("Expected one or more supported diff file sections")
    return files, issues


def _test_path(path: str) -> bool:
    parts = path.lower().replace("\\", "/").split("/")
    base = parts[-1]
    return (
        any(p in {"test", "tests", "__tests__"} for p in parts[:-1])
        or base.startswith("test_")
        or base.endswith(("_test.py", ".test.js", ".spec.js", ".test.ts", ".spec.ts"))
    )


def _review_findings(files, issues, exceeded):
    if exceeded:
        issues.insert(
            0,
            finding(
                "CHANGE_BUDGET",
                "warning",
                "fact",
                "",
                None,
                "Supplied change exceeds at least one review budget.",
                "Split independent changes or explain why they need one patch.",
            ),
        )
    tests = [f.path for f in files if _test_path(f.path)]
    ordinary = [f.path for f in files if not _test_path(f.path)]
    if ordinary and not tests:
        issues.append(
            finding(
                "NO_TEST_PATH",
                "info",
                "heuristic",
                "",
                None,
                "No paths matching common test naming conventions in this diff.",
                "Consider focused regression coverage and existing nearby tests; test changes may not be necessary.",
            )
        )
    return tests


def _test_plan(f):
    return dict(
        path=f.path,
        targets=f.added_lines[:30],
        omitted_targets=max(0, len(f.added_lines) - 30),
        old_targets=f.removed_lines[:30],
        omitted_old_targets=max(0, len(f.removed_lines) - 30),
        suggestions=(
            [
                "Review renamed paths, import references, or intended mode change and related tests."
            ]
            if not f.hunks
            else (
                ["Review updated assertions and run this test module."]
                if _test_path(f.path)
                else [
                    "Exercise intended behavior and unchanged neighboring behavior.",
                    "Cover relevant edge cases and error handling; use existing project conventions.",
                ]
            )
        ),
    )


def _file_report(f):
    return dict(
        path=f.path,
        old_path=f.old,
        new_path=f.new,
        added=f.added,
        removed=f.removed,
        hunks=f.hunks,
        added_lines=f.added_lines,
        removed_lines=f.removed_lines,
        change_kind=f.change_kind,
        old_mode=f.old_mode,
        new_mode=f.new_mode,
    )


def review_diff(diff: str, change_budget: int = 300, file_budget: int = 10) -> dict:
    if not 1 <= change_budget <= 10000 or not 1 <= file_budget <= MAX_FILES:
        raise InputError("Budget is outside supported bounds")
    if diff == "":
        return dict(
            no_input(""),
            totals=dict(files=0, added=0, removed=0, churn=0),
            budget=dict(changed_lines=change_budget, files=file_budget, exceeded=False),
            review_effort="routine",
            files=[],
            test_paths=[],
            test_plan=[],
            omitted_findings=0,
        )
    files, issues = parse_diff(diff)
    added = sum(f.added for f in files)
    removed = sum(f.removed for f in files)
    churn = added + removed
    exceeded = churn > change_budget or len(files) > file_budget
    tests = _review_findings(files, issues, exceeded)
    return dict(
        totals=dict(files=len(files), added=added, removed=removed, churn=churn),
        budget=dict(changed_lines=change_budget, files=file_budget, exceeded=exceeded),
        review_effort="elevated" if exceeded else "routine",
        files=list(map(_file_report, files)),
        test_paths=tests,
        test_plan=[_test_plan(f) for f in files],
        findings=issues[:MAX_FINDINGS],
        omitted_findings=max(0, len(issues) - MAX_FINDINGS),
        limitations=[
            "Only supplied unified-diff text was reviewed, not the project.",
            "Effort describes change size, not security or correctness.",
            "Test path matching is heuristic; no tests were executed.",
            f"Findings are capped at {MAX_FINDINGS}.",
        ],
    )
