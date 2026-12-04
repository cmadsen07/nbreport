"""Model change notifications.

Listeners receive these synchronously on the thread that mutated the model
(always the owner/GUI thread).  ``CellsChanged.content`` distinguishes edits
that affect calculation (source / value / type) from presentation-only
changes (style), and ``ResultsChanged`` reports new calculation results.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import FrozenSet, Optional, Tuple

Key = Tuple[str, int, int]


@dataclass(frozen=True)
class CellsChanged:
    keys: FrozenSet[Key]
    content: bool = True
    origin: Optional[str] = None  # None = user edit; "control", "script:<id>", "undo", "redo"
    old: Optional[dict] = field(default=None, compare=False, hash=False)  # key -> previous CellContent


@dataclass(frozen=True)
class FlagsChanged:
    """Presentation metadata (controls, chart options) changed; no recalculation."""

    keys: FrozenSet[Key]


@dataclass(frozen=True)
class ResultsChanged:
    keys: FrozenSet[Key]


@dataclass(frozen=True)
class SpillChanged:
    anchor: Key
    old_region: Optional[Tuple[int, int, int, int]]
    new_region: Optional[Tuple[int, int, int, int]]


@dataclass(frozen=True)
class SheetsChanged:
    kind: str  # added | removed | renamed | moved
    sheet_id: str
    index: Optional[int] = None


@dataclass(frozen=True)
class LayoutChanged:
    sheet_id: str
    what: str  # merges | sizes


@dataclass(frozen=True)
class BackgroundsChanged:
    """The background pictures of a sheet changed (presentation only)."""
    sheet_id: str


@dataclass(frozen=True)
class CondFormatsChanged:
    """The conditional formatting rules of a sheet changed."""
    sheet_id: str


@dataclass(frozen=True)
class FormatsComputed:
    """New computed conditional formatting for cells of a sheet (display only)."""
    sheet_id: str
    keys: frozenset


@dataclass(frozen=True)
class CodeChanged:
    scope: str  # global | sheet | module
    target: Optional[str] = None  # sheet id or module name
    removed: bool = False


@dataclass(frozen=True)
class SettingsChanged:
    keys: FrozenSet[str] = field(default_factory=frozenset)
