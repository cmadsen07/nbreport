"""The workbook model.

The model is GUI-independent and usable headlessly.  User-level edits go
through :mod:`pysheet.core.commands` (undoable); the low-level ``put_*``
methods here perform the mutation and emit events and are used by commands,
the persistence layer and the calculation engine (results only).
"""

from __future__ import annotations

import re
import uuid
from collections import OrderedDict
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from pysheet.kernel.addressing import Ref, parse_ref

from . import events as ev
from .cell import CalcState, Cell, CellContent, CellType
from .styles import StyleTable
from .worksheet import Region, Worksheet

Key = Tuple[str, int, int]
Listener = Callable[[object], None]

FORMAT_VERSION = 1
_MODULE_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)*$")
_FORBIDDEN_SHEET_CHARS = set("[]:*?/\\")

DEFAULT_SETTINGS: Dict[str, Any] = {
    "auto_recalc": True,
    "python_executable": None,   # per-workbook environment override
    "parallel_workers": 0,       # 0 = auto (cpu count - 1, max 4)
    "module_paths": [],          # extra import folders (relative to the workbook file)
}


def new_id(prefix: str) -> str:
    return "%s-%s" % (prefix, uuid.uuid4().hex[:12])


def validate_sheet_name(name: str) -> str:
    name = (name or "").strip()
    if not name:
        raise ValueError("sheet name must not be empty")
    if len(name) > 100:
        raise ValueError("sheet name too long")
    if any(ch in _FORBIDDEN_SHEET_CHARS for ch in name):
        raise ValueError("sheet name must not contain any of %s" % "".join(sorted(_FORBIDDEN_SHEET_CHARS)))
    return name


def validate_module_name(name: str) -> str:
    if not _MODULE_NAME_RE.match(name or "") or len(name) > 100:
        raise ValueError("invalid module name %r" % name)
    return name


class Workbook:
    def __init__(self, workbook_id: Optional[str] = None, *, empty: bool = False):
        self.id = workbook_id or new_id("wb")
        self.sheets: List[Worksheet] = []
        self.styles = StyleTable()
        self.global_code: str = ""
        self.modules: "OrderedDict[str, str]" = OrderedDict()
        self.settings: Dict[str, Any] = dict(DEFAULT_SETTINGS)
        self.revision = 0
        self.content_revision = 0
        self._listeners: List[Listener] = []
        self._muted = 0
        if not empty:
            self.put_sheet(Worksheet(new_id("s"), "Sheet1"))

    # ------------------------------------------------------------- events
    def subscribe(self, listener: Listener) -> None:
        self._listeners.append(listener)

    def unsubscribe(self, listener: Listener) -> None:
        if listener in self._listeners:
            self._listeners.remove(listener)

    def emit(self, event: object) -> None:
        self.revision += 1
        if isinstance(event, (ev.CellsChanged,)) and event.content:
            self.content_revision += 1
        if self._muted:
            return
        for listener in list(self._listeners):
            listener(event)

    # ------------------------------------------------------------- sheets
    def sheet(self, ref: str) -> Worksheet:
        """Look up a sheet by id or (case-insensitive) name."""
        for s in self.sheets:
            if s.id == ref:
                return s
        for s in self.sheets:
            if s.name == ref:
                return s
        lowered = ref.lower()
        for s in self.sheets:
            if s.name.lower() == lowered:
                return s
        raise KeyError("no sheet %r" % ref)

    def __getitem__(self, ref: str) -> Worksheet:
        return self.sheet(ref)

    def has_sheet_name(self, name: str, exclude_id: Optional[str] = None) -> bool:
        lowered = name.lower()
        return any(s.name.lower() == lowered and s.id != exclude_id for s in self.sheets)

    def unique_sheet_name(self, base: str = "Sheet") -> str:
        i = len(self.sheets) + 1
        while self.has_sheet_name("%s%d" % (base, i)):
            i += 1
        return "%s%d" % (base, i)

    def sheet_index(self, sheet_id: str) -> int:
        for i, s in enumerate(self.sheets):
            if s.id == sheet_id:
                return i
        raise KeyError(sheet_id)

    def put_sheet(self, sheet: Worksheet, index: Optional[int] = None) -> None:
        validate_sheet_name(sheet.name)
        if self.has_sheet_name(sheet.name, exclude_id=sheet.id):
            raise ValueError("a sheet named %r already exists" % sheet.name)
        if any(s.id == sheet.id for s in self.sheets):
            raise ValueError("duplicate sheet id %r" % sheet.id)
        if index is None:
            index = len(self.sheets)
        self.sheets.insert(index, sheet)
        self.emit(ev.SheetsChanged("added", sheet.id, index))

    def pop_sheet(self, sheet_id: str) -> Tuple[Worksheet, int]:
        idx = self.sheet_index(sheet_id)
        if len(self.sheets) == 1:
            raise ValueError("a workbook must contain at least one sheet")
        sheet = self.sheets.pop(idx)
        self.emit(ev.SheetsChanged("removed", sheet_id, idx))
        return sheet, idx

    def put_sheet_name(self, sheet_id: str, name: str) -> str:
        name = validate_sheet_name(name)
        if self.has_sheet_name(name, exclude_id=sheet_id):
            raise ValueError("a sheet named %r already exists" % name)
        sheet = self.sheet(sheet_id)
        old = sheet.name
        sheet.name = name
        self.emit(ev.SheetsChanged("renamed", sheet_id))
        return old

    def put_sheet_index(self, sheet_id: str, index: int) -> int:
        old = self.sheet_index(sheet_id)
        sheet = self.sheets.pop(old)
        index = max(0, min(index, len(self.sheets)))
        self.sheets.insert(index, sheet)
        self.emit(ev.SheetsChanged("moved", sheet_id, index))
        return old

    # -------------------------------------------------------------- cells
    def cell(self, key: Key) -> Optional[Cell]:
        return self.sheet(key[0]).cells.get((key[1], key[2]))

    def content(self, key: Key) -> CellContent:
        cell = self.cell(key)
        return cell.content() if cell is not None else CellContent.blank()

    def resolve(self, ref: str, default_sheet: Optional[str] = None) -> Tuple[Worksheet, Ref]:
        r = parse_ref(ref)
        if r.sheet is not None:
            return self.sheet(r.sheet), r
        if default_sheet is None:
            return self.sheets[0], r
        return self.sheet(default_sheet), r

    def key(self, ref: str, default_sheet: Optional[str] = None) -> Key:
        sheet, r = self.resolve(ref, default_sheet)
        return (sheet.id, r.r1, r.c1)

    def put_contents(self, changes: Iterable[Tuple[Key, CellContent]], origin: Optional[str] = None) -> Dict[Key, CellContent]:
        """Set cell contents; returns the previous contents (for undo)."""
        old: Dict[Key, CellContent] = {}
        changed = set()
        for key, content in changes:
            sheet = self.sheet(key[0])
            rc = (key[1], key[2])
            cell = sheet.cells.get(rc)
            if key not in old:
                old[key] = cell.content() if cell is not None else CellContent.blank()
            if cell is None:
                if content.is_blank and not content.flags:
                    continue
                cell = Cell()
                sheet.cells[rc] = cell
            cell.kind = content.kind
            cell.source = content.source
            cell.flags = dict(content.flags) if content.flags else None
            cell.error = None
            if content.kind is CellType.VALUE:
                cell.value = content.value
                cell.state = CalcState.NONE
            elif content.kind is CellType.FORMULA:
                cell.value = None
                cell.state = CalcState.PENDING
            else:
                cell.value = None
                cell.state = CalcState.NONE
            if cell.is_empty:
                del sheet.cells[rc]
            changed.add(key)
        if changed:
            self.emit(ev.CellsChanged(frozenset(changed), True, origin, {k: old[k] for k in changed}))
        return old

    def put_style_ids(self, items: Iterable[Tuple[Key, int]]) -> Dict[Key, int]:
        old: Dict[Key, int] = {}
        changed = set()
        for key, style_id in items:
            sheet = self.sheet(key[0])
            rc = (key[1], key[2])
            cell = sheet.cells.get(rc)
            if key not in old:
                old[key] = cell.style_id if cell is not None else 0
            if cell is None:
                if style_id == 0:
                    continue
                cell = Cell()
                sheet.cells[rc] = cell
            cell.style_id = style_id
            if cell.is_empty:
                del sheet.cells[rc]
            changed.add(key)
        if changed:
            self.emit(ev.CellsChanged(frozenset(changed), False))
        return old

    def put_flags(self, items: Iterable[Tuple[Key, Optional[dict]]]) -> Dict[Key, Optional[dict]]:
        """Replace cells' flags without touching content (no recalculation)."""
        old: Dict[Key, Optional[dict]] = {}
        changed = set()
        for key, flags in items:
            sheet = self.sheet(key[0])
            rc = (key[1], key[2])
            cell = sheet.cells.get(rc)
            if key not in old:
                old[key] = dict(cell.flags) if cell is not None and cell.flags else None
            if cell is None:
                if not flags:
                    continue
                cell = Cell()
                sheet.cells[rc] = cell
            cell.flags = dict(flags) if flags else None
            if cell.is_empty:
                del sheet.cells[rc]
            changed.add(key)
        if changed:
            self.emit(ev.FlagsChanged(frozenset(changed)))
        return old

    def style_of(self, key: Key):
        cell = self.cell(key)
        return self.styles.get(cell.style_id if cell is not None else 0)

    # ------------------------------------------------------------ results
    def put_result(self, key: Key, value: Any, error: Optional[dict], state: CalcState) -> None:
        cell = self.cell(key)
        if cell is None or cell.kind is not CellType.FORMULA:
            return
        cell.value = value
        cell.error = error
        cell.state = state

    def put_state(self, keys: Iterable[Key], state: CalcState) -> None:
        for key in keys:
            cell = self.cell(key)
            if cell is not None and cell.kind is CellType.FORMULA:
                cell.state = state

    def put_spill(self, anchor: Key, region: Optional[Region], grid: Optional[List[List[Any]]]) -> Optional[Region]:
        sheet = self.sheet(anchor[0])
        old = sheet.set_spill((anchor[1], anchor[2]), region, grid)
        if old != region:
            self.emit(ev.SpillChanged(anchor, old, region))
        return old

    def notify_results(self, keys: Iterable[Key]) -> None:
        keys = frozenset(keys)
        if keys:
            self.emit(ev.ResultsChanged(keys))

    # ------------------------------------------------------------- layout
    def put_merges(self, sheet_id: str, merges: List[Region]) -> List[Region]:
        sheet = self.sheet(sheet_id)
        old = list(sheet.merges)
        sheet.merges = list(merges)
        self.emit(ev.LayoutChanged(sheet_id, "merges"))
        return old

    def put_sizes(self, sheet_id: str, axis: str, sizes: Dict[int, Optional[int]]) -> Dict[int, Optional[int]]:
        sheet = self.sheet(sheet_id)
        store = sheet.col_widths if axis == "col" else sheet.row_heights
        old = {}
        for idx, size in sizes.items():
            old[idx] = store.get(idx)
            if size is None:
                store.pop(idx, None)
            else:
                store[idx] = max(2, min(int(size), 2000))
        self.emit(ev.LayoutChanged(sheet_id, "sizes"))
        return old

    def put_backgrounds(self, sheet_id: str, pictures: List[Any]) -> List[Any]:
        """Replace a sheet's background pictures; returns the old list."""
        sheet = self.sheet(sheet_id)
        old = sheet.backgrounds
        sheet.backgrounds = list(pictures)
        self.emit(ev.BackgroundsChanged(sheet_id))
        return old

    # --------------------------------------------------------------- code
    def put_code(self, scope: str, target: Optional[str], source: Optional[str]) -> Optional[str]:
        if scope == "global":
            old = self.global_code
            self.global_code = source or ""
        elif scope == "sheet":
            sheet = self.sheet(target)
            old = sheet.code
            sheet.code = source or ""
        elif scope == "module":
            validate_module_name(target)
            old = self.modules.get(target)
            if source is None:
                self.modules.pop(target, None)
            else:
                self.modules[target] = source
        else:
            raise ValueError("unknown code scope %r" % scope)
        self.emit(ev.CodeChanged(scope, target, removed=source is None))
        return old

    def put_settings(self, values: Dict[str, Any]) -> Dict[str, Any]:
        old = {k: self.settings.get(k) for k in values}
        self.settings.update(values)
        self.emit(ev.SettingsChanged(frozenset(values)))
        return old

    # ---------------------------------------------------------- utilities
    def iter_formula_keys(self):
        for sheet in self.sheets:
            for (r, c), cell in sheet.cells.items():
                if cell.kind is CellType.FORMULA:
                    yield (sheet.id, r, c)

    def put_cf_styles(self, sheet_id: str, styles: Dict[Tuple[int, int], Dict[str, Any]]) -> None:
        """Install newly computed conditional formatting (display only)."""
        sheet = self.sheet(sheet_id)
        old = sheet.cf_styles
        if old == styles:
            return
        changed = {k for k in set(old) | set(styles) if old.get(k) != styles.get(k)}
        sheet.cf_styles = styles
        self.emit(ev.FormatsComputed(sheet_id, frozenset((sheet_id, r, c) for r, c in changed)))

    def executable_items(self) -> List[Tuple[str, str]]:
        """Every piece of executable content (used for trust fingerprints)."""
        items = [("global", self.global_code)]
        for name, src in self.modules.items():
            items.append(("module:" + name, src))
        for sheet in self.sheets:
            items.append(("sheet:" + sheet.id, sheet.code))
            for rule in sheet.cond_formats:
                items.append(("format:%s:%s" % (sheet.id, rule["range"]), rule["code"]))
            for (r, c), cell in sorted(sheet.cells.items()):
                if cell.kind in (CellType.FORMULA, CellType.SCRIPT):
                    items.append(("%s:%s!%d,%d" % (cell.kind.value, sheet.id, r, c), cell.source or ""))
                ctl = cell.flags.get("control") if cell.flags else None
                if isinstance(ctl, dict) and (ctl.get("callback") or ctl.get("code")):
                    # callbacks are executable content too
                    items.append(("control:%s!%d,%d" % (sheet.id, r, c),
                                  "%s\n%s" % (ctl.get("callback") or "", ctl.get("code") or "")))
        return items

    def has_executable_content(self) -> bool:
        if self.global_code.strip() or any(s.strip() for s in self.modules.values()):
            return True
        for sheet in self.sheets:
            if sheet.code.strip() or sheet.cond_formats:
                return True
            if any(c.kind in (CellType.FORMULA, CellType.SCRIPT) for c in sheet.cells.values()):
                return True
            for c in sheet.cells.values():
                ctl = c.flags.get("control") if c.flags else None
                if isinstance(ctl, dict) and (ctl.get("callback") or ctl.get("code")):
                    return True
        return False
