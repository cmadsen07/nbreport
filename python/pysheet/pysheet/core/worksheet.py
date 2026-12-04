"""Worksheets: sparse cell storage plus layout data."""

from __future__ import annotations

from typing import Any, Dict, Iterator, List, Optional, Tuple

from pysheet.kernel.addressing import ranges_intersect

from .cell import Cell

Region = Tuple[int, int, int, int]

DEFAULT_COL_WIDTH = 90
DEFAULT_ROW_HEIGHT = 24


class Worksheet:
    """A sheet.  Only populated or explicitly styled cells are stored."""

    def __init__(self, sheet_id: str, name: str):
        self.id = sheet_id
        self.name = name
        self.cells: Dict[Tuple[int, int], Cell] = {}
        self.merges: List[Region] = []
        self.col_widths: Dict[int, int] = {}
        self.row_heights: Dict[int, int] = {}
        self.code: str = ""
        # Conditional formatting rules (saved) and their computed result (display only)
        self.cond_formats: List[Dict[str, Any]] = []
        self.cf_styles: Dict[Tuple[int, int], Dict[str, Any]] = {}
        # Pictures drawn behind the cells (core.backgrounds.BackgroundPicture), paint order (saved).
        self.backgrounds: List[Any] = []
        # Spilled results: anchor (r, c) -> region; cell -> anchor; cell -> value
        self.spill_regions: Dict[Tuple[int, int], Region] = {}
        self.spill_owner: Dict[Tuple[int, int], Tuple[int, int]] = {}
        self.spill_values: Dict[Tuple[int, int], Any] = {}

    # -- cells ---------------------------------------------------------------
    def get(self, row: int, col: int) -> Optional[Cell]:
        return self.cells.get((row, col))

    def iter_cells(self) -> Iterator[Tuple[Tuple[int, int], Cell]]:
        return iter(list(self.cells.items()))

    def used_extent(self) -> Tuple[int, int]:
        """(rows, cols) needed to show all content, merges and spills."""
        rows = cols = 0
        for (r, c) in self.cells:
            rows = max(rows, r + 1)
            cols = max(cols, c + 1)
        for (r, c) in self.spill_owner:
            rows = max(rows, r + 1)
            cols = max(cols, c + 1)
        for m in self.merges:
            rows = max(rows, m[2] + 1)
            cols = max(cols, m[3] + 1)
        return rows, cols

    def display_value(self, row: int, col: int) -> Tuple[bool, Any]:
        """(has_value, value) for display, including spilled values."""
        cell = self.cells.get((row, col))
        if cell is not None and not cell.is_blank:
            return True, cell.value
        if (row, col) in self.spill_owner:
            return True, self.spill_values.get((row, col))
        return False, None

    # -- merges --------------------------------------------------------------
    def merge_at(self, row: int, col: int) -> Optional[Region]:
        for m in self.merges:
            if m[0] <= row <= m[2] and m[1] <= col <= m[3]:
                return m
        return None

    def overlapping_merges(self, region: Region) -> List[Region]:
        return [m for m in self.merges if ranges_intersect(m, region)]

    # -- spills --------------------------------------------------------------
    def set_spill(self, anchor: Tuple[int, int], region: Optional[Region], grid: Optional[List[List[Any]]]) -> Optional[Region]:
        old = self.spill_regions.pop(anchor, None)
        if old is not None:
            for r in range(old[0], old[2] + 1):
                for c in range(old[1], old[3] + 1):
                    if self.spill_owner.get((r, c)) == anchor:
                        del self.spill_owner[(r, c)]
                        self.spill_values.pop((r, c), None)
        if region is not None and grid is not None:
            self.spill_regions[anchor] = region
            for i, row in enumerate(grid):
                for j in range(region[3] - region[1] + 1):
                    if i == 0 and j == 0:
                        continue
                    key = (anchor[0] + i, anchor[1] + j)
                    self.spill_owner[key] = anchor
                    self.spill_values[key] = row[j] if j < len(row) else None
        return old

    def __repr__(self) -> str:
        return "Worksheet(%r, %d cells)" % (self.name, len(self.cells))
