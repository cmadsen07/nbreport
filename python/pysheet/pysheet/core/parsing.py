"""Turning typed text into cell content, and back.

Entry conventions (Excel-like, Python-first):

* ``=expr`` or multi-line code after ``=``  -> Formula cell
* ``'text``                                  -> literal string
* ``42``, ``-1.5e3``, ``1_000``              -> int / float
* ``True`` / ``False`` (any case)            -> bool
* ``2026-11-12`` / ``2026-11-12T10:30``      -> date / datetime
* ``[1, 2]``, ``{"a": 1}``, ``(1, 2)``       -> Python literal (``ast.literal_eval``)
* anything else                               -> string

Script and LaTeX cells are created with an explicit cell type; their text is
taken verbatim.
"""

from __future__ import annotations

import ast
import datetime as dt
import re
from typing import Any, Optional

from .cell import CellContent, CellType

_INT_RE = re.compile(r"^[+-]?\d[\d_]*$")
_FLOAT_RE = re.compile(r"^[+-]?(\d[\d_]*\.?\d*|\.\d+)([eE][+-]?\d+)?$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_DATETIME_RE = re.compile(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2}(\.\d+)?)?$")


def parse_literal(text: str) -> Any:
    stripped = text.strip()
    if stripped == "":
        return None
    if _INT_RE.match(stripped):
        return int(stripped.replace("_", ""))
    if _FLOAT_RE.match(stripped) and any(ch.isdigit() for ch in stripped):
        return float(stripped.replace("_", ""))
    low = stripped.lower()
    if low in ("true", "false"):
        return low == "true"
    if low in ("nan", "inf", "-inf", "+inf"):
        return float(low)
    if _DATE_RE.match(stripped):
        try:
            return dt.date.fromisoformat(stripped)
        except ValueError:
            return text
    if _DATETIME_RE.match(stripped):
        try:
            return dt.datetime.fromisoformat(stripped.replace(" ", "T"))
        except ValueError:
            return text
    if stripped[0] in "[{(" and stripped[-1] in "]})":
        try:
            return ast.literal_eval(stripped)
        except (ValueError, SyntaxError, MemoryError, RecursionError):
            return text
    return text


def parse_input(text: str, kind: Optional[CellType] = None, flags: Optional[dict] = None) -> CellContent:
    """Convert editor text into :class:`CellContent`.

    *kind* forces a cell type (used when editing an existing Script/LaTeX
    cell, or when the user picked a type explicitly).
    """
    if kind is CellType.SCRIPT:
        return CellContent(CellType.SCRIPT, text, None, flags)
    if kind is CellType.LATEX:
        return CellContent(CellType.LATEX, text, None, flags)
    if kind is CellType.FORMULA:
        src = text[1:] if text.startswith("=") else text
        return CellContent(CellType.FORMULA, src, None, flags)
    if text.startswith("="):
        return CellContent(CellType.FORMULA, text[1:].lstrip(" \t"), None, flags)
    if text.startswith("'"):
        return CellContent(CellType.VALUE, None, text[1:] or None, flags)
    return CellContent(CellType.VALUE, None, parse_literal(text), flags)


def edit_text(content: CellContent) -> str:
    """The text shown in the editor / formula bar for a cell."""
    if content.kind is CellType.FORMULA:
        return "=" + (content.source or "")
    if content.kind in (CellType.SCRIPT, CellType.LATEX):
        return content.source or ""
    v = content.value
    if v is None:
        return ""
    if isinstance(v, str):
        if parse_literal(v) != v or v.startswith(("=", "'")):
            return "'" + v
        return v
    if type(v).__name__ == "ImageValue":
        return ""  # pictures are not text-editable
    if isinstance(v, bool):
        return "True" if v else "False"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, (dt.date, dt.datetime)):
        return v.isoformat()
    if isinstance(v, (list, dict, tuple)):
        try:
            text = repr(v)
            if ast.literal_eval(text) == v:
                return text
        except Exception:
            pass
    return str(v)
