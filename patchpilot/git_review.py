"""Opt-in, read-only review of regular files in the Git index."""

import os
import re
import subprocess
from threading import Timer
from time import monotonic

from .changed import MAX_TOTAL, review_changed
from .common import MAX_BYTES, MAX_FILES, EncodingError, InputError

MODES = {b"000000", b"100644", b"100755"}
OID = re.compile(rb"(?:[0-9a-f]{40}|[0-9a-f]{64})")


def _git(args, limit, deadline):
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise InputError("Staged Git review timed out")
    env = dict(
        os.environ,
        GIT_NO_LAZY_FETCH="1",
        GIT_TERMINAL_PROMPT="0",
        GIT_OPTIONAL_LOCKS="0",
    )
    command = ["git", "--no-pager", "-c", "core.fsmonitor=false", *args]
    try:
        runner = subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env=env,
        )
    except OSError as exc:
        raise InputError("Could not start Git; install it and check PATH") from exc
    with runner:
        timer = Timer(remaining, runner.kill)
        timer.start()
        try:
            data = runner.stdout.read(limit + 1)
            if len(data) > limit:
                runner.kill()
                raise InputError("Git output exceeds the staged review size limit")
            if runner.wait() != 0:
                raise InputError("Git could not read this index or its local objects")
            return data
        finally:
            timer.cancel()


def _decode(data):
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise EncodingError(
            f"Invalid UTF-8 in staged Git input at byte offset {exc.start}",
            byte_offset=exc.start,
        ) from exc


def _changes(raw):
    if not raw:
        return []
    parts = raw.split(b"\0")
    if parts[-1] or len(parts) % 2 != 1 or len(parts) // 2 > MAX_FILES:
        raise InputError("Malformed or oversized Git index change list")
    return [_record(header, path) for header, path in zip(parts[:-1:2], parts[1::2])]


def _record(header, raw_path):
    fields = header.removeprefix(b":").split()
    if len(fields) != 5 or not header.startswith(b":"):
        raise InputError("Unexpected Git index record")
    old_mode, new_mode, old, new, status = fields
    if not (old_mode in MODES and new_mode in MODES):
        raise InputError("Only regular files can be reviewed from Git")
    if status not in {b"A", b"M", b"D"} or not (
        OID.fullmatch(old) and OID.fullmatch(new)
    ):
        raise InputError("Unsupported or unresolved staged Git change")
    return _decode(raw_path), old, new


def _blob(oid, deadline):
    raw = _git(["cat-file", "blob", oid.decode("ascii")], MAX_BYTES, deadline)
    if b"\0" in raw:
        raise InputError("Binary blobs are not supported by staged review")
    return _decode(raw), len(raw)


def _entries(changes, deadline):
    entries, total = [], 0
    for path, old, new in changes:
        if not new.strip(b"0"):
            continue
        source, size = _blob(new, deadline)
        entry = {"path": path, "source": source}
        total += size
        if old.strip(b"0"):
            entry["previous_source"], size = _blob(old, deadline)
            total += size
        if total > MAX_TOTAL:
            raise InputError("Combined staged source exceeds 1 MiB")
        entries.append(entry)
    return entries


def review_staged_git():
    """Review staged files from local blobs; never open working-tree files."""
    deadline = monotonic() + 25
    flags = [
        "diff",
        "--cached",
        "--no-renames",
        "--ignore-submodules=none",
        "--no-ext-diff",
        "--no-textconv",
    ]
    raw_args = [*flags, "--raw", "-z", "--no-abbrev", "--"]
    raw = _git(raw_args, MAX_BYTES, deadline)
    changes = _changes(raw)
    if not changes:
        return review_changed("", [])
    diff = _git(
        [
            *flags,
            "--patch",
            "--no-color",
            "--full-index",
            "--src-prefix=a/",
            "--dst-prefix=b/",
            "--output-indicator-new=+",
            "--output-indicator-old=-",
            "--output-indicator-context= ",
            "--",
        ],
        MAX_BYTES,
        deadline,
    )
    entries = _entries(changes, deadline)
    if _git(raw_args, MAX_BYTES, deadline) != raw:
        raise InputError("Git index or HEAD changed during review; retry")
    if not diff:
        raise InputError("Staged changes have no reviewable Git diff")
    return review_changed(_decode(diff), entries)
