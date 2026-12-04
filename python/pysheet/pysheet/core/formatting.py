"""Display formatting of cell values.

``number_format`` is either ``None`` (General), a Python format spec applied
to numbers (``".2f"``, ``",.0f"``, ``".1%"``, ``".3e"``), or a ``strftime``
pattern (contains ``%``) applied to dates/datetimes.
"""

from __future__ import annotations

import datetime as dt
import math
from typing import Any, Optional

from pyshared.kernel.values import OpaqueValue, bounded_repr, type_name

PRESETS = [
    ("General", None),
    ("Number (1,234.56)", ",.2f"),
    ("Integer (1,235)", ",.0f"),
    ("Fixed 3 decimals", ".3f"),
    ("Percent (12.3%)", ".1%"),
    ("Scientific (1.235e+03)", ".3e"),
    ("Engineering-style (1.23k)", "eng"),
    ("Date (2026-11-12)", "%Y-%m-%d"),
    ("Date & time", "%Y-%m-%d %H:%M"),
]

_ENG_PREFIX = {-12: "p", -9: "n", -6: "µ", -3: "m", 0: "", 3: "k", 6: "M", 9: "G", 12: "T"}
COMPACT_LIMIT = 80


def engineering(value: float, digits: int = 3) -> str:
    if value == 0 or not math.isfinite(value):
        return format(value, "g")
    exp = int(math.floor(math.log10(abs(value)) / 3) * 3)
    exp = max(-12, min(12, exp))
    mant = value / 10 ** exp
    return "%s%s" % (format(mant, ".%dg" % digits), _ENG_PREFIX[exp])


def format_number(value: Any, spec: Optional[str]) -> Optional[str]:
    if spec is None or isinstance(value, bool):
        return None
    try:
        if spec == "eng":
            return engineering(float(value))
        if "%" in spec and isinstance(value, (dt.date, dt.datetime)):
            return value.strftime(spec)
        if isinstance(value, (int, float)) or type(value).__module__ == "numpy":
            if "%" in spec and not spec.endswith("%"):
                return None
            return format(value, spec)
    except (ValueError, TypeError, OverflowError):
        return None
    return None


def _first_line(text: str, limit: int) -> str:
    line, sep, _ = text.partition("\n")
    if len(line) > limit:
        return line[: limit - 1] + "…"
    if sep:
        return line + " …"
    return line


def compact(value: Any, number_format: Optional[str] = None, limit: int = COMPACT_LIMIT) -> str:
    """One-line representation for the grid."""
    if value is None:
        return ""
    formatted = format_number(value, number_format)
    if formatted is not None:
        return formatted
    if isinstance(value, bool):
        return "True" if value else "False"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if value.is_integer() and abs(value) < 1e15:
            return format(value, ".1f")
        return format(value, ".10g")
    if isinstance(value, str):
        return _first_line(value, limit)
    if isinstance(value, dt.datetime):
        return value.isoformat(sep=" ", timespec="seconds" if value.microsecond == 0 else "auto")
    if isinstance(value, dt.date):
        return value.isoformat()
    if isinstance(value, OpaqueValue):
        return _first_line(value.repr_text, limit)
    root = type(value).__module__.partition(".")[0]
    if root == "numpy":
        import numpy as np

        if isinstance(value, np.ndarray):
            if value.size <= 8 and value.ndim <= 1:
                return _first_line(np.array2string(value, separator=", ", threshold=8), limit)
            return "array %s %s" % ("×".join(str(s) for s in value.shape) or "()", value.dtype)
        if isinstance(value, np.generic):
            return compact(value.item(), number_format, limit)
    if root == "pandas":
        import pandas as pd

        if isinstance(value, pd.DataFrame):
            return "DataFrame %d×%d" % value.shape
        if isinstance(value, pd.Series):
            name = "" if value.name is None else " %s" % value.name
            return "Series%s (%d)" % (name, len(value))
        if isinstance(value, pd.Timestamp):
            return str(value)
    if isinstance(value, (list, tuple, dict, set, frozenset)):
        return _first_line(bounded_repr(value, limit * 2), limit)
    return _first_line(bounded_repr(value, limit * 2), limit)


def expanded(value: Any, limit: int = 20000) -> str:
    """Multi-line representation for the details panel."""
    if value is None:
        return "None"
    if isinstance(value, OpaqueValue):
        return "%s\n\n(type %s; the live object exists only in the Python session)" % (value.repr_text, value.type_name)
    root = type(value).__module__.partition(".")[0]
    if root == "pandas":
        import pandas as pd

        if isinstance(value, (pd.DataFrame, pd.Series)):
            with pd.option_context("display.max_rows", 60, "display.max_columns", 30, "display.width", 200):
                text = str(value)
            return text[:limit]
    if root == "numpy":
        import numpy as np

        if isinstance(value, np.ndarray):
            with np.printoptions(threshold=1000, linewidth=160):
                text = "%s, shape=%s, dtype=%s\n%s" % (type_name(value), value.shape, value.dtype, value)
            return text[:limit]
    return bounded_repr(value, limit)


def is_numeric(value: Any) -> bool:
    if isinstance(value, bool):
        return False
    if isinstance(value, (int, float)):
        return True
    return type(value).__module__ == "numpy" and hasattr(value, "dtype") and getattr(value, "ndim", 1) == 0 and value.dtype.kind in "iuf"
