"""Undoable workbook commands.

Every user-visible mutation (cell edits, formatting, merges, sheet
operations, code edits, script-driven changes) is a :class:`Command` executed
through an :class:`UndoStack`.  Script edits are recorded one command per
change, each tagged with the script's execution id.
"""

from __future__ import annotations

from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from pysheet.kernel.addressing import format_cell, ranges_intersect

from .cell import CellContent
from .workbook import Key, Workbook, validate_sheet_name
from .worksheet import Region, Worksheet


class Command:
    label = "Edit"
    exec_id: Optional[str] = None      # set for changes made by scripts / callbacks / console
    exec_label: Optional[str] = None   # e.g. "Button 'Import data'"

    def do(self, wb: Workbook) -> None:
        raise NotImplementedError

    def undo(self, wb: Workbook) -> None:
        raise NotImplementedError

    def redo(self, wb: Workbook) -> None:
        self.do(wb)


class SetContents(Command):
    def __init__(self, changes: Sequence[Tuple[Key, CellContent]], label: Optional[str] = None,
                 exec_id: Optional[str] = None, origin: Optional[str] = None):
        self.changes = list(changes)
        self.old: Dict[Key, CellContent] = {}
        self.exec_id = exec_id
        self.origin = origin
        if label:
            self.label = label
        elif len(self.changes) == 1:
            k = self.changes[0][0]
            self.label = "Edit %s" % format_cell(k[1], k[2])
        else:
            self.label = "Edit %d cells" % len(self.changes)

    def do(self, wb: Workbook) -> None:
        self.old = wb.put_contents(self.changes, origin=self.origin)

    def undo(self, wb: Workbook) -> None:
        wb.put_contents(list(self.old.items()), origin="undo")

    def redo(self, wb: Workbook) -> None:
        self.old = wb.put_contents(self.changes, origin="redo")


class SetStyle(Command):
    """Apply style properties (None removes a property) to cells."""

    def __init__(self, keys: Iterable[Key], props: Dict[str, Any], label: str = "Format cells", exec_id: Optional[str] = None):
        self.keys = list(dict.fromkeys(keys))
        self.props = dict(props)
        self.label = label
        self.exec_id = exec_id
        self.old: Dict[Key, int] = {}

    def do(self, wb: Workbook) -> None:
        items = []
        for key in self.keys:
            cell = wb.cell(key)
            base = cell.style_id if cell is not None else 0
            items.append((key, wb.styles.derive(base, self.props)))
        self.old = wb.put_style_ids(items)

    def undo(self, wb: Workbook) -> None:
        wb.put_style_ids(list(self.old.items()))


class SetFlags(Command):
    """Update individual flag entries (e.g. ``{"chart": {...}}``; None deletes)."""

    def __init__(self, items: Sequence[Tuple[Key, Dict[str, Any]]], label: str = "Change options",
                 exec_id: Optional[str] = None):
        self.items = list(items)
        self.label = label
        self.exec_id = exec_id
        self.old: Dict[Key, Optional[dict]] = {}

    def do(self, wb: Workbook) -> None:
        new = []
        for key, updates in self.items:
            cell = wb.cell(key)
            flags = dict(cell.flags) if cell is not None and cell.flags else {}
            for name, value in updates.items():
                if value is None:
                    flags.pop(name, None)
                else:
                    flags[name] = value
            new.append((key, flags or None))
        self.old = wb.put_flags(new)

    def undo(self, wb: Workbook) -> None:
        wb.put_flags(list(self.old.items()))


class SetStyleIds(Command):
    def __init__(self, items: Iterable[Tuple[Key, int]], label: str = "Paste formats"):
        self.items = list(items)
        self.label = label
        self.old: Dict[Key, int] = {}

    def do(self, wb: Workbook) -> None:
        self.old = wb.put_style_ids(self.items)

    def undo(self, wb: Workbook) -> None:
        wb.put_style_ids(list(self.old.items()))


class Merge(Command):
    label = "Merge cells"

    def __init__(self, sheet_id: str, region: Region):
        self.sheet_id = sheet_id
        self.region = tuple(region)
        self.old: List[Region] = []
        self.cleared: Optional[SetContents] = None

    def do(self, wb: Workbook) -> None:
        sheet = wb.sheet(self.sheet_id)
        r1, c1, r2, c2 = self.region
        if (r1, c1) == (r2, c2):
            raise ValueError("select more than one cell to merge")
        # Content outside the top-left cell is cleared (Excel behaviour).
        changes = []
        for (r, c), cell in list(sheet.cells.items()):
            if r1 <= r <= r2 and c1 <= c <= c2 and (r, c) != (r1, c1) and not cell.is_blank:
                changes.append(((self.sheet_id, r, c), CellContent.blank()))
        if changes:
            self.cleared = SetContents(changes, "Clear merged")
            self.cleared.do(wb)
        merges = [m for m in sheet.merges if not ranges_intersect(m, self.region)]
        merges.append(self.region)
        self.old = wb.put_merges(self.sheet_id, merges)

    def undo(self, wb: Workbook) -> None:
        wb.put_merges(self.sheet_id, self.old)
        if self.cleared is not None:
            self.cleared.undo(wb)


class Unmerge(Command):
    label = "Unmerge cells"

    def __init__(self, sheet_id: str, region: Region):
        self.sheet_id = sheet_id
        self.region = tuple(region)
        self.old: List[Region] = []

    def do(self, wb: Workbook) -> None:
        sheet = wb.sheet(self.sheet_id)
        merges = [m for m in sheet.merges if not ranges_intersect(m, self.region)]
        self.old = wb.put_merges(self.sheet_id, merges)

    def undo(self, wb: Workbook) -> None:
        wb.put_merges(self.sheet_id, self.old)


class Resize(Command):
    def __init__(self, sheet_id: str, axis: str, sizes: Dict[int, Optional[int]]):
        self.sheet_id = sheet_id
        self.axis = axis
        self.sizes = dict(sizes)
        self.old: Dict[int, Optional[int]] = {}
        self.label = "Resize %s" % ("columns" if axis == "col" else "rows")

    def do(self, wb: Workbook) -> None:
        self.old = wb.put_sizes(self.sheet_id, self.axis, self.sizes)

    def undo(self, wb: Workbook) -> None:
        wb.put_sizes(self.sheet_id, self.axis, self.old)


class AddSheet(Command):
    def __init__(self, sheet: Worksheet, index: Optional[int] = None, exec_id: Optional[str] = None):
        self.sheet = sheet
        self.index = index
        self.exec_id = exec_id
        self.label = "Add sheet %s" % sheet.name

    def do(self, wb: Workbook) -> None:
        wb.put_sheet(self.sheet, self.index)

    def undo(self, wb: Workbook) -> None:
        wb.pop_sheet(self.sheet.id)


class RemoveSheet(Command):
    def __init__(self, sheet_id: str):
        self.sheet_id = sheet_id
        self.sheet: Optional[Worksheet] = None
        self.index = 0
        self.label = "Delete sheet"

    def do(self, wb: Workbook) -> None:
        self.sheet, self.index = wb.pop_sheet(self.sheet_id)
        self.label = "Delete sheet %s" % self.sheet.name

    def undo(self, wb: Workbook) -> None:
        wb.put_sheet(self.sheet, self.index)
        # Restored cells need recalculation / redisplay.
        keys = frozenset((self.sheet.id, r, c) for (r, c) in self.sheet.cells)
        if keys:
            from .events import CellsChanged

            wb.emit(CellsChanged(keys, True, "undo"))


class RenameSheet(Command):
    def __init__(self, sheet_id: str, name: str, exec_id: Optional[str] = None):
        self.sheet_id = sheet_id
        self.name = validate_sheet_name(name)
        self.old = ""
        self.exec_id = exec_id
        self.label = "Rename sheet to %s" % self.name

    def do(self, wb: Workbook) -> None:
        self.old = wb.put_sheet_name(self.sheet_id, self.name)

    def undo(self, wb: Workbook) -> None:
        wb.put_sheet_name(self.sheet_id, self.old)


class MoveSheet(Command):
    label = "Move sheet"

    def __init__(self, sheet_id: str, index: int):
        self.sheet_id = sheet_id
        self.index = index
        self.old = 0

    def do(self, wb: Workbook) -> None:
        self.old = wb.put_sheet_index(self.sheet_id, self.index)

    def undo(self, wb: Workbook) -> None:
        wb.put_sheet_index(self.sheet_id, self.old)


class SetCode(Command):
    def __init__(self, scope: str, target: Optional[str], source: Optional[str], label: Optional[str] = None):
        self.scope = scope
        self.target = target
        self.source = source
        self.old: Optional[str] = None
        self.label = label or ("Edit %s code" % scope)

    def do(self, wb: Workbook) -> None:
        self.old = wb.put_code(self.scope, self.target, self.source)

    def undo(self, wb: Workbook) -> None:
        wb.put_code(self.scope, self.target, self.old)


class SetSettings(Command):
    label = "Change workbook settings"

    def __init__(self, values: Dict[str, Any]):
        self.values = dict(values)
        self.old: Dict[str, Any] = {}

    def do(self, wb: Workbook) -> None:
        self.old = wb.put_settings(self.values)

    def undo(self, wb: Workbook) -> None:
        wb.put_settings(self.old)


class Macro(Command):
    """Several commands undone/redone as one step."""

    def __init__(self, label: str, commands: Optional[List[Command]] = None):
        self.label = label
        self.commands: List[Command] = commands or []

    def do(self, wb: Workbook) -> None:
        done: List[Command] = []
        try:
            for cmd in self.commands:
                cmd.do(wb)
                done.append(cmd)
        except Exception:
            for cmd in reversed(done):
                cmd.undo(wb)
            raise

    def undo(self, wb: Workbook) -> None:
        for cmd in reversed(self.commands):
            cmd.undo(wb)

    def redo(self, wb: Workbook) -> None:
        for cmd in self.commands:
            cmd.redo(wb)


class UndoStack:
    def __init__(self, workbook: Workbook, limit: int = 1000):
        self.workbook = workbook
        self.limit = limit
        self._undo: List[Command] = []
        self._redo: List[Command] = []
        self._clean_index: Optional[int] = 0
        self._listeners: List[Callable[[], None]] = []

    def subscribe(self, fn: Callable[[], None]) -> None:
        self._listeners.append(fn)

    def _changed(self) -> None:
        for fn in list(self._listeners):
            fn()

    def push(self, command: Command) -> Command:
        """Execute *command* and record it.  Exceptions leave the stack unchanged."""
        command.do(self.workbook)
        if self._clean_index is not None and self._clean_index > len(self._undo):
            self._clean_index = None  # clean state was in the discarded redo branch
        self._undo.append(command)
        self._redo.clear()
        if len(self._undo) > self.limit:
            drop = len(self._undo) - self.limit
            del self._undo[:drop]
            if self._clean_index is not None:
                self._clean_index -= drop
                if self._clean_index < 0:
                    self._clean_index = None
        self._changed()
        return command

    def can_undo(self) -> bool:
        return bool(self._undo)

    def can_redo(self) -> bool:
        return bool(self._redo)

    def undo_label(self) -> str:
        return self._undo[-1].label if self._undo else ""

    def redo_label(self) -> str:
        return self._redo[-1].label if self._redo else ""

    def undo(self) -> Optional[Command]:
        if not self._undo:
            return None
        cmd = self._undo.pop()
        cmd.undo(self.workbook)
        self._redo.append(cmd)
        self._changed()
        return cmd

    def redo(self) -> Optional[Command]:
        if not self._redo:
            return None
        cmd = self._redo.pop()
        cmd.redo(self.workbook)
        self._undo.append(cmd)
        self._changed()
        return cmd

    def entries(self):
        """(undo list oldest first, redo list next-to-redo first)."""
        return list(self._undo), list(reversed(self._redo))

    def undo_group(self) -> int:
        """Undo every consecutive change of the most recent script run."""
        if not self._undo or self._undo[-1].exec_id is None:
            return 1 if self.undo() is not None else 0
        exec_id = self._undo[-1].exec_id
        n = 0
        while self._undo and self._undo[-1].exec_id == exec_id:
            cmd = self._undo.pop()
            cmd.undo(self.workbook)
            self._redo.append(cmd)
            n += 1
        self._changed()
        return n

    def redo_group(self) -> int:
        if not self._redo or self._redo[-1].exec_id is None:
            return 1 if self.redo() is not None else 0
        exec_id = self._redo[-1].exec_id
        n = 0
        while self._redo and self._redo[-1].exec_id == exec_id:
            cmd = self._redo.pop()
            cmd.redo(self.workbook)
            self._undo.append(cmd)
            n += 1
        self._changed()
        return n

    def go_to(self, index: int) -> None:
        """Undo/redo until exactly *index* commands are applied."""
        while len(self._undo) > index and self._undo:
            self.undo()
        while len(self._undo) < index and self._redo:
            self.redo()

    def rollback(self, n: int) -> None:
        """Undo the last *n* commands without making them redoable."""
        for _ in range(min(n, len(self._undo))):
            cmd = self._undo.pop()
            cmd.undo(self.workbook)
        self._changed()

    def history(self) -> List[Command]:
        return list(self._undo)

    def mark_clean(self) -> None:
        self._clean_index = len(self._undo)
        self._changed()

    def mark_dirty(self) -> None:
        """No undo position corresponds to the saved file (e.g. after recovery)."""
        self._clean_index = None
        self._changed()

    @property
    def is_clean(self) -> bool:
        return self._clean_index == len(self._undo)

    def clear(self) -> None:
        self._undo.clear()
        self._redo.clear()
        self._clean_index = 0
        self._changed()
