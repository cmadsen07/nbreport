"""Exceptions visible to (and catchable by) user code, plus internal signals.

Internal control-flow signals derive from ``BaseException`` so that user code
written as ``try: ... except Exception: ...`` cannot swallow them.
"""

from __future__ import annotations

from typing import Optional, Sequence, Tuple

Key = Tuple[str, int, int]


class PySheetError(Exception):
    """Base class for errors raised by the workbook API."""


class CellReferenceError(PySheetError):
    """A formula read a cell whose value is an error (or unavailable)."""

    def __init__(self, message: str, origin: Optional[Key] = None):
        super().__init__(message)
        self.origin = origin


class WorkbookWriteError(PySheetError):
    """A workbook write was attempted from a context that may not write."""


class ReferenceNotFound(PySheetError, KeyError):
    """Unknown sheet or malformed reference."""

    def __str__(self) -> str:  # KeyError would add quotes
        return str(self.args[0]) if self.args else ""


class SpillError(PySheetError):
    pass


class _Signal(BaseException):
    """Base for internal control flow; never shown to users."""


class NeedsDependency(_Signal):
    def __init__(self, key: Key):
        super().__init__(key)
        self.key = key


class CycleSignal(_Signal):
    def __init__(self, target: Key, path: Sequence[Key]):
        super().__init__(target)
        self.target = target
        self.path = list(path)
