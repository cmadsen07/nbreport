"""Structural edits: inserting / deleting rows and columns, moving cells.

Both rebuild the affected sheet(s) in one step and rewrite cell references in
all code of the workbook (formulas, scripts, sheet definitions, control
links) with :mod:`pysheet.core.refs`, so formulas keep pointing at the same
data.  Each edit is one undo step; undo restores the exact previous state.
"""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from pysheet.kernel.addressing import MAX_COLS, MAX_ROWS, AddressError, quote_sheet_name

from . import events as ev
from .cell import CalcState, Cell, CellType
from .commands import Command
from .refs import REF_ERROR, RefLiteral, Transform, move_transform, parse_ref_text, rewrite_source, structural_transform
from .workbook import Key, Workbook
from .worksheet import Region, Worksheet

ORIGIN = "structure"


class _SheetState:
    """Everything a structural edit can change on one sheet."""

    __slots__ = ("cells", "merges", "col_widths", "row_heights", "code", "cond_formats", "backgrounds")

    def __init__(self, cells, merges, col_widths, row_heights, code, cond_formats=None, backgrounds=None):
        self.cells: Dict[Tuple[int, int], Cell] = cells
        self.merges: List[Region] = merges
        self.col_widths: Dict[int, int] = col_widths
        self.row_heights: Dict[int, int] = row_heights
        self.code: str = code
        self.cond_formats: List[dict] = [dict(r) for r in (cond_formats or [])]
        self.backgrounds: List[Any] = list(backgrounds or [])   # immutable BackgroundPicture values

    @classmethod
    def of(cls, sheet: Worksheet) -> "_SheetState":
        return cls({rc: c.copy() for rc, c in sheet.cells.items()}, list(sheet.merges), dict(sheet.col_widths),
                   dict(sheet.row_heights), sheet.code, sheet.cond_formats, sheet.backgrounds)

    def copy(self) -> "_SheetState":
        return _SheetState({rc: c.copy() for rc, c in self.cells.items()}, list(self.merges), dict(self.col_widths),
                           dict(self.row_heights), self.code, self.cond_formats, self.backgrounds)


def _rewrite_ref_value(text: Any, transform: Transform) -> Any:
    if not isinstance(text, str) or not text:
        return text
    try:
        ref = parse_ref_text(text)
    except AddressError:
        return text
    new = transform(RefLiteral(0, 0, '"', text, ref))
    return text if new is None else new


def _rewrite_cell(cell: Cell, transform: Transform) -> int:
    """Rewrite references in a cell's code and control links; returns changes."""
    changed = 0
    if cell.kind in (CellType.FORMULA, CellType.SCRIPT) and cell.source:
        cell.source, n = rewrite_source(cell.source, transform)
        changed += n
    ctl = cell.flags.get("control") if cell.flags else None
    if isinstance(ctl, dict):
        new_ctl = dict(ctl)
        for field in ("link", "options_ref"):
            if ctl.get(field):
                new_ctl[field] = _rewrite_ref_value(ctl[field], transform)
        for field in ("callback", "code"):
            if isinstance(ctl.get(field), str) and ctl[field]:
                new_ctl[field], n = rewrite_source(ctl[field], transform)
                changed += n
        if new_ctl != ctl:
            changed += 1
            flags = dict(cell.flags)
            flags["control"] = new_ctl
            cell.flags = flags
    return changed


class _WorkbookEdit(Command):
    """Base: computes the new state of every touched sheet once, then swaps."""

    sheet_ids: List[str]

    def __init__(self, label: str):
        self.label = label
        self._before: Optional[Dict[str, _SheetState]] = None
        self._after: Optional[Dict[str, _SheetState]] = None
        self.references_changed = 0

    def compute(self, wb: Workbook, states: Dict[str, _SheetState]) -> None:  # pragma: no cover - abstract
        raise NotImplementedError

    def do(self, wb: Workbook) -> None:
        if self._before is None:
            self._before = {s.id: _SheetState.of(s) for s in wb.sheets}
            after = {sid: st.copy() for sid, st in self._before.items()}
            self.compute(wb, after)
            # keep only sheets that actually changed
            self._after = {sid: st for sid, st in after.items() if _differs(self._before[sid], st)}
            self._before = {sid: self._before[sid] for sid in self._after}
        self._apply(wb, self._after, self._before)

    def undo(self, wb: Workbook) -> None:
        self._apply(wb, self._before, self._after)

    @staticmethod
    def _apply(wb: Workbook, target: Dict[str, _SheetState], previous: Dict[str, _SheetState]) -> None:
        changed_keys: Set[Key] = set()
        flag_keys: Set[Key] = set()
        old_contents = {}
        for sid, state in target.items():
            sheet = wb.sheet(sid)
            prev = previous[sid]
            # Spills are recomputed by the engine; drop them now.
            for anchor in list(sheet.spill_regions):
                wb.put_spill((sid, anchor[0], anchor[1]), None, None)
            for rc in set(prev.cells) | set(state.cells):
                a, b = prev.cells.get(rc), state.cells.get(rc)
                if a is None or b is None or a.kind != b.kind or a.source != b.source or a.value is not b.value \
                        or a.flags != b.flags or (b.kind is CellType.FORMULA):
                    changed_keys.add((sid, rc[0], rc[1]))
                    old_contents[(sid, rc[0], rc[1])] = a.content() if a is not None else None
                if (a is not None and a.flags) or (b is not None and b.flags):
                    flag_keys.add((sid, rc[0], rc[1]))
            sheet.cells = {rc: c.copy() for rc, c in state.cells.items()}
            for cell in sheet.cells.values():
                if cell.kind is CellType.FORMULA:
                    cell.state = CalcState.PENDING
                    cell.error = None
            sheet.merges = list(state.merges)
            sheet.col_widths = dict(state.col_widths)
            sheet.row_heights = dict(state.row_heights)
            code_changed = sheet.code != state.code
            sheet.code = state.code
            if sheet.cond_formats != state.cond_formats:
                sheet.cond_formats = [dict(r) for r in state.cond_formats]
                wb.emit(ev.CondFormatsChanged(sid))
            if sheet.backgrounds != state.backgrounds:
                sheet.backgrounds = list(state.backgrounds)
                wb.emit(ev.BackgroundsChanged(sid))
            wb.emit(ev.LayoutChanged(sid, "merges"))
            wb.emit(ev.LayoutChanged(sid, "sizes"))
            if code_changed:
                wb.emit(ev.CodeChanged("sheet", sid))
        if changed_keys:
            from .cell import CellContent

            old = {k: (v if v is not None else CellContent.blank()) for k, v in old_contents.items()}
            wb.emit(ev.CellsChanged(frozenset(changed_keys), True, ORIGIN, old))
        if flag_keys:
            wb.emit(ev.FlagsChanged(frozenset(flag_keys)))


def _differs(a: _SheetState, b: _SheetState) -> bool:
    if a.merges != b.merges or a.col_widths != b.col_widths or a.row_heights != b.row_heights or a.code != b.code \
            or a.cond_formats != b.cond_formats or a.backgrounds != b.backgrounds:
        return True
    if a.cells.keys() != b.cells.keys():
        return True
    for rc, x in a.cells.items():
        y = b.cells[rc]
        if x.kind != y.kind or x.source != y.source or x.flags != y.flags or x.style_id != y.style_id \
                or x.value is not y.value:
            return True
    return False


def _rewrite_everywhere(wb: Workbook, states: Dict[str, _SheetState],
                        make: Callable[[str], Transform], skip: Optional[Set[Tuple[str, int, int]]] = None) -> int:
    """Rewrite references in every sheet state (context = that sheet's name)."""
    total = 0
    for sid, state in states.items():
        name = wb.sheet(sid).name
        transform = make(name)
        for rc, cell in state.cells.items():
            if skip and (sid, rc[0], rc[1]) in skip:
                continue
            total += _rewrite_cell(cell, transform)
        if state.code:
            state.code, n = rewrite_source(state.code, transform)
            total += n
        if state.cond_formats:
            from .condformat import rewrite_rules

            state.cond_formats, n = rewrite_rules(state.cond_formats, transform, name)
            total += n
    return total


# ----------------------------------------------------------- insert / delete
class InsertDelete(_WorkbookEdit):
    """Insert (*count* > 0) or delete (*count* < 0) rows or columns at *at*."""

    def __init__(self, sheet_id: str, axis: str, at: int, count: int):
        if axis not in ("row", "col") or count == 0 or at < 0:
            raise ValueError("invalid structural edit")
        what = ("row" if axis == "row" else "column") + ("s" if abs(count) > 1 else "")
        super().__init__(("Insert %d %s" if count > 0 else "Delete %d %s") % (abs(count), what))
        self.sheet_id, self.axis, self.at, self.count = sheet_id, axis, at, count

    def _shift(self, i: int) -> Optional[int]:
        at, n = self.at, self.count
        if n > 0:
            j = i + n if i >= at else i
            return j if j < (MAX_ROWS if self.axis == "row" else MAX_COLS) else None
        if i < at:
            return i
        if i < at - n:
            return None
        return i + n

    def compute(self, wb: Workbook, states: Dict[str, _SheetState]) -> None:
        sheet = wb.sheet(self.sheet_id)
        state = states[self.sheet_id]
        sheet_name = sheet.name
        self.references_changed = _rewrite_everywhere(
            wb, states, lambda ctx: structural_transform(sheet_name, ctx, self.axis, self.at, self.count))
        row_axis = self.axis == "row"
        new_cells: Dict[Tuple[int, int], Cell] = {}
        for (r, c), cell in state.cells.items():
            idx = self._shift(r if row_axis else c)
            if idx is None:
                continue
            ch = cell.flags.get("chart") if cell.flags else None
            if isinstance(ch, dict) and ch.get("anchor"):
                anchor = list(ch["anchor"])
                k = 0 if row_axis else 1
                moved = self._shift(anchor[k])
                anchor[k] = moved if moved is not None else max(0, self.at)
                flags = dict(cell.flags)
                flags["chart"] = dict(ch, anchor=anchor)
                cell.flags = flags
            new_cells[(idx, c) if row_axis else (r, idx)] = cell
        state.cells = new_cells
        merges = []
        for m in state.merges:
            lo, hi = (m[0], m[2]) if row_axis else (m[1], m[3])
            if self.count > 0:
                lo2 = self._shift(lo)
                hi2 = hi + self.count if hi >= self.at else hi
            else:
                gone_lo, gone_hi = self.at, self.at - self.count - 1
                if gone_lo <= lo and hi <= gone_hi:
                    continue
                lo2 = lo if lo < gone_lo else (gone_lo if lo <= gone_hi else lo + self.count)
                hi2 = hi + self.count if hi > gone_hi else (gone_lo - 1 if hi >= gone_lo else hi)
            if lo2 is None:
                continue
            nm = (lo2, m[1], hi2, m[3]) if row_axis else (m[0], lo2, m[2], hi2)
            if (nm[0], nm[1]) != (nm[2], nm[3]):
                merges.append(nm)
        state.merges = merges
        sizes = state.row_heights if row_axis else state.col_widths
        new_sizes = {}
        for i, size in sizes.items():
            j = self._shift(i)
            if j is not None:
                new_sizes[j] = size
        if row_axis:
            state.row_heights = new_sizes
        else:
            state.col_widths = new_sizes
        # Background pictures move with their anchor cell; a deleted anchor
        # moves to the first row / column after the deleted ones.
        if state.backgrounds:
            from dataclasses import replace

            moved = []
            for pic in state.backgrounds:
                i = pic.row if row_axis else pic.col
                j = self._shift(i)
                if j is None:
                    j = max(0, self.at) if self.count < 0 else i
                moved.append(replace(pic, row=j) if row_axis else replace(pic, col=j))
            state.backgrounds = moved


# --------------------------------------------------------------------- move
class MoveCells(_WorkbookEdit):
    """Move a block (contents, formats, controls) to another position.

    References to the moved cells follow them; whatever was at the
    destination is overwritten."""

    def __init__(self, src_sheet: str, region: Region, dst_sheet: str, dst_row: int, dst_col: int):
        super().__init__("Move cells")
        self.src, self.region, self.dst = src_sheet, tuple(region), dst_sheet
        self.dr = dst_row - region[0]
        self.dc = dst_col - region[1]
        r1, c1, r2, c2 = region
        if not (0 <= r1 + self.dr and r2 + self.dr < MAX_ROWS and 0 <= c1 + self.dc and c2 + self.dc < MAX_COLS):
            raise ValueError("the cells cannot be moved outside the sheet")

    @property
    def dest_region(self) -> Region:
        r1, c1, r2, c2 = self.region
        return (r1 + self.dr, c1 + self.dc, r2 + self.dr, c2 + self.dc)

    def compute(self, wb: Workbook, states: Dict[str, _SheetState]) -> None:
        src_name = wb.sheet(self.src).name
        dst_name = wb.sheet(self.dst).name
        r1, c1, r2, c2 = self.region
        src_state, dst_state = states[self.src], states[self.dst]
        moving = {rc: cell for rc, cell in src_state.cells.items() if r1 <= rc[0] <= r2 and c1 <= rc[1] <= c2}
        moving_keys = {(self.src, rc[0], rc[1]) for rc in moving}
        cross = self.src != self.dst

        def make(ctx: str) -> Transform:
            inner = move_transform(src_name, ctx, self.region, self.dr, self.dc)

            def transform(lit: RefLiteral) -> Optional[str]:
                new = inner(lit)
                if new is None or not cross or new == REF_ERROR:
                    return new
                body = new.split("!")[-1]
                return body if ctx.lower() == dst_name.lower() else quote_sheet_name(dst_name) + "!" + body

            return transform

        self.references_changed = _rewrite_everywhere(wb, states, make, skip=moving_keys)
        # the moved cells: references into the block follow; on another sheet,
        # other unqualified references keep pointing at the source sheet
        inner_moving = move_transform(src_name, src_name, self.region, self.dr, self.dc)

        def moving_transform(lit: RefLiteral) -> Optional[str]:
            new = inner_moving(lit)
            if not cross:
                return new
            if new is not None:
                return new.split("!")[-1] if lit.ref.sheet is None else quote_sheet_name(dst_name) + "!" + new.split("!")[-1]
            if lit.ref.sheet is None and lit.chained_sheet is None:
                return quote_sheet_name(src_name) + "!" + lit.value
            return None

        for cell in moving.values():
            self.references_changed += _rewrite_cell(cell, moving_transform)
            ch = cell.flags.get("chart") if cell.flags else None
            if isinstance(ch, dict) and ch.get("anchor"):
                flags = dict(cell.flags)
                flags["chart"] = dict(ch, anchor=[ch["anchor"][0] + self.dr, ch["anchor"][1] + self.dc])
                cell.flags = flags
        for rc in moving:
            del src_state.cells[rc]
        d1, e1, d2, e2 = self.dest_region
        for rc in [rc for rc in dst_state.cells if d1 <= rc[0] <= d2 and e1 <= rc[1] <= e2]:
            del dst_state.cells[rc]
        for (r, c), cell in moving.items():
            dst_state.cells[(r + self.dr, c + self.dc)] = cell
        # merges entirely inside the block move with it
        from pysheet.kernel.addressing import ranges_intersect

        inside = [m for m in src_state.merges if r1 <= m[0] and m[2] <= r2 and c1 <= m[1] and m[3] <= c2]
        src_state.merges = [m for m in src_state.merges if m not in inside]
        dst_state.merges = [m for m in dst_state.merges if not ranges_intersect(m, self.dest_region)]
        dst_state.merges += [(m[0] + self.dr, m[1] + self.dc, m[2] + self.dr, m[3] + self.dc) for m in inside]
