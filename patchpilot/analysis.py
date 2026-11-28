"""Backward-compatible public interface; implementation lives in focused modules."""

from .common import (
    MAX_BYTES as MAX_BYTES,
    MAX_LINES as MAX_LINES,
    MAX_FILES as MAX_FILES,
    MAX_FINDINGS as MAX_FINDINGS,
    MAX_AST_NODES as MAX_AST_NODES,
    InputError as InputError,
    bounded as bounded,
    finding as finding,
)
from .diff import (
    ChangedFile as ChangedFile,
    HUNK as HUNK,
    label as label,
    parse_diff as parse_diff,
    review_diff as review_diff,
)
from .python_review import review_python as review_python
