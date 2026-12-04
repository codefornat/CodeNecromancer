"""Side-by-side diff rows for the Workshop diff viewer (Requirements 7.2, 7.3).

Row shape (one dict per displayed line)::

    {
        "left_line":  int | None,   # 1-based line number on the original side, None if absent
        "right_line": int | None,   # 1-based line number on the proposed side, None if absent
        "kind":       "added" | "removed" | "unchanged" | "changed",
        "left_text":  str | None,   # original text without its line terminator, None if absent
        "right_text": str | None,   # proposed text without its line terminator, None if absent
    }

``removed`` rows have only a left side, ``added`` rows only a right side, ``changed`` rows
pair one original line with one replacement line, ``unchanged`` rows have both sides equal.
Lines are compared including their terminator, so adding a missing final newline shows as
``changed`` even though both texts look the same. Output size is bounded by ``MAX_ROWS``.
"""

from __future__ import annotations

import difflib
import re
from typing import Any

MAX_ROWS = 5000
Row = dict[str, Any]


def _lines(text: object) -> list[str]:
    if not isinstance(text, str):
        text = "" if text is None else str(text)
    return text.splitlines(keepends=True)[: MAX_ROWS + 1]


def _strip(line: str) -> str:
    return line.rstrip("\r\n")


def _row(left: int | None, right: int | None, kind: str, left_text: str | None, right_text: str | None) -> Row:
    return {"left_line": left, "right_line": right, "kind": kind, "left_text": left_text, "right_text": right_text}


def diff_rows(original_text: str, proposed_text: str, start_line: int = 1) -> tuple[list[Row], bool]:
    """Return ``(rows, truncated)``. Line numbers start at ``start_line`` on both sides. Never raises."""
    try:
        return _diff_rows(_lines(original_text), _lines(proposed_text), max(1, int(start_line)))
    except Exception:  # defensive: odd input must not break the viewer
        return [], False


CONTEXT = 3
NO_EOL = "  [no newline at end of file]"
_LINE = re.compile(r"[^\n]*\n|[^\n]+")


def _split(text: str) -> list[str]:
    """Split on ``\n`` only (as the repair engine does) so a lone CR or form feed never starts a new line."""
    return _LINE.findall(text)


def _display(line: str, mark_missing: bool) -> str:
    """Strip the terminator; mark a missing final newline when ``mark_missing``."""
    text = line.rstrip("\r\n")
    return text + NO_EOL if mark_missing and not line.endswith("\n") else text


def full_text_rows(old_text: str, new_text: str, context: int = CONTEXT) -> tuple[list[Row], bool]:
    """Rows for the changed hunks of two full file texts, with ``context`` unchanged lines around each.

    Lines compare with their terminators, so a changed line ending or an added final newline shows as
    ``changed``; a missing final newline is marked on the line that lacks it. Never raises.
    """
    try:
        old, new = _split(old_text), _split(new_text)
        rows: list[Row] = []
        matcher = difflib.SequenceMatcher(None, old, new, autojunk=False)
        for group in matcher.get_grouped_opcodes(context):
            for tag, i1, i2, j1, j2 in group:
                if tag == "equal":
                    for k in range(i2 - i1):
                        text = old[i1 + k].rstrip("\r\n")
                        rows.append(_row(i1 + k + 1, j1 + k + 1, "unchanged", text, text))
                    continue
                paired = min(i2 - i1, j2 - j1) if tag == "replace" else 0
                for k in range(paired):
                    rows.append(_row(i1 + k + 1, j1 + k + 1, "changed",
                                     _display(old[i1 + k], True), _display(new[j1 + k], True)))
                for k in range(i1 + paired, i2):
                    rows.append(_row(k + 1, None, "removed", _display(old[k], True), None))
                for k in range(j1 + paired, j2):
                    rows.append(_row(None, k + 1, "added", None, _display(new[k], True)))
            if len(rows) > MAX_ROWS:
                return rows[:MAX_ROWS], True
        return rows, False
    except Exception:  # defensive: odd input must not break the viewer
        return [], False


def _diff_rows(old: list[str], new: list[str], start: int) -> tuple[list[Row], bool]:
    rows: list[Row] = []
    matcher = difflib.SequenceMatcher(None, old, new, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            for k in range(i2 - i1):
                text = _strip(old[i1 + k])
                rows.append(_row(start + i1 + k, start + j1 + k, "unchanged", text, text))
        else:
            paired = min(i2 - i1, j2 - j1) if tag == "replace" else 0
            for k in range(paired):
                rows.append(_row(start + i1 + k, start + j1 + k, "changed", _strip(old[i1 + k]), _strip(new[j1 + k])))
            for k in range(i1 + paired, i2):
                rows.append(_row(start + k, None, "removed", _strip(old[k]), None))
            for k in range(j1 + paired, j2):
                rows.append(_row(None, start + k, "added", None, _strip(new[k])))
        if len(rows) > MAX_ROWS:
            return rows[:MAX_ROWS], True
    return rows, False
