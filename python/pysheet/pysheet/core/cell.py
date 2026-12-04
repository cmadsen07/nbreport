"""Cell records."""

from __future__ import annotations

from enum import Enum
from typing import Any, Optional

from pysheet.kernel import protocol as P


class CellType(str, Enum):
    VALUE = P.KIND_VALUE
    FORMULA = P.KIND_FORMULA
    SCRIPT = P.KIND_SCRIPT
    LATEX = P.KIND_LATEX


class CalcState(str, Enum):
    NONE = "none"          # value / latex / script cells
    CACHED = "cached"      # formula result loaded from file, not yet recomputed
    PENDING = "pending"    # needs (re)calculation
    RUNNING = "running"    # dispatched to the runtime
    FRESH = "fresh"        # computed in this session
    ERROR = "error"        # computed, raised an error


class Cell:
    """A populated cell.

    * ``kind`` – one of :class:`CellType`
    * ``source`` – code (formula/script) or LaTeX text; ``None`` for values
    * ``value`` – literal value (VALUE) or cached result (FORMULA)
    * ``error`` – error dict from the runtime (FORMULA)
    * ``style_id`` – id in the workbook's style table
    * ``state`` – :class:`CalcState`
    * ``flags`` – small dict of options (e.g. ``{"parallel": True}``) or None
    """

    __slots__ = ("kind", "source", "value", "error", "style_id", "state", "flags")

    def __init__(self, kind: CellType = CellType.VALUE, source: Optional[str] = None, value: Any = None,
                 error: Optional[dict] = None, style_id: int = 0, state: CalcState = CalcState.NONE,
                 flags: Optional[dict] = None):
        self.kind = CellType(kind)
        self.source = source
        self.value = value
        self.error = error
        self.style_id = style_id
        self.state = state
        self.flags = flags

    @property
    def is_formula(self) -> bool:
        return self.kind is CellType.FORMULA

    @property
    def is_blank(self) -> bool:
        """No content (may still carry a style)."""
        return self.kind is CellType.VALUE and self.value is None

    @property
    def is_empty(self) -> bool:
        """No content and default style – such cells are not stored."""
        return self.is_blank and self.style_id == 0 and not self.flags

    def content(self) -> "CellContent":
        return CellContent(self.kind, self.source, self.value if self.kind is CellType.VALUE else None, self.flags)

    def copy(self) -> "Cell":
        return Cell(self.kind, self.source, self.value, self.error, self.style_id, self.state,
                    dict(self.flags) if self.flags else None)

    def __repr__(self) -> str:
        return "Cell(%s, source=%r, value=%r, state=%s)" % (self.kind.value, self.source, self.value, self.state.value)


class CellContent:
    """The user-editable part of a cell (what undo/redo and scripts change)."""

    __slots__ = ("kind", "source", "value", "flags")

    def __init__(self, kind: CellType, source: Optional[str] = None, value: Any = None, flags: Optional[dict] = None):
        self.kind = CellType(kind)
        self.source = source
        self.value = value
        self.flags = flags

    @classmethod
    def blank(cls) -> "CellContent":
        return cls(CellType.VALUE)

    @property
    def is_blank(self) -> bool:
        return self.kind is CellType.VALUE and self.value is None

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, CellContent):
            return NotImplemented
        if self.kind != other.kind or self.source != other.source or self.flags != other.flags:
            return False
        if type(self.value) is not type(other.value):
            return False  # True, 1 and 1.0 are different cell values
        try:
            same = self.value is other.value or bool(self.value == other.value)
        except Exception:  # arrays, frames: ambiguous truth value
            same = False
        return same

    def __repr__(self) -> str:
        return "CellContent(%s, %r, %r)" % (self.kind.value, self.source, self.value)
