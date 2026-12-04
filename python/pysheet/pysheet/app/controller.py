"""Workbook controller: the GUI-independent façade used by the window.

It owns the workbook, its undo stack and calculation engine, and turns
user intentions (edit a cell, apply bold, paste a block, trust the file)
into commands.  Keeping this Qt-free makes the editing logic testable
headlessly.
"""

from __future__ import annotations

import os
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from pysheet.calculation.engine import Engine
from pysheet.core import commands as C
from pysheet.core.cell import CellContent, CellType
from pysheet.core.parsing import edit_text, parse_input
from pysheet.core.refs import has_relative_references, offset_transform, rewrite_source
from pysheet.core.structure import InsertDelete, MoveCells
from pysheet.core.workbook import Key, Workbook, new_id
from pysheet.core.worksheet import Region, Worksheet
from pysheet.persistence.workbook_file import load_workbook, save_workbook
from pysheet.security.trust import TrustStore

from .settings import AppSettings


class EditError(Exception):
    """User-facing validation error."""


class WorkbookController:
    def __init__(self, settings: AppSettings, trust_store: TrustStore, notify: Optional[Callable[[], None]] = None):
        self.settings = settings
        self.trust_store = trust_store
        self.notify = notify
        self.path: Optional[str] = None
        self.wb: Workbook
        self.stack: C.UndoStack
        self.engine: Engine
        self._listeners: List[Callable[[str], None]] = []
        # GUI hook: rendered height (px) of a LaTeX cell, used to grow rows to fit.
        self.latex_height: Optional[Callable[[Key, str], Optional[int]]] = None
        self._attach(Workbook(), trusted=True)

    # ------------------------------------------------------------ lifecycle
    def subscribe(self, fn: Callable[[str], None]) -> None:
        """Called with 'workbook' when a different workbook is attached."""
        self._listeners.append(fn)

    def _attach(self, wb: Workbook, trusted: bool) -> None:
        if getattr(self, "engine", None) is not None:
            self.engine.shutdown()
        self.wb = wb
        self.stack = C.UndoStack(wb)
        # Counts undo-stack changes, so a background save can tell whether the
        # workbook was edited while it was being written.
        self._stack_version = 0
        self.stack.subscribe(self._bump_stack_version)
        self.engine = Engine(
            wb, self.stack, trusted=trusted,
            global_python=self.settings.get("python_executable"),
            notify=self.notify,
            cancel_grace=float(self.settings.get("cancel_grace_seconds") or 5.0),
        )
        self.engine.base_dir = os.path.dirname(self.path) if self.path else None
        for fn in list(self._listeners):
            fn("workbook")

    def _bump_stack_version(self) -> None:
        self._stack_version += 1

    def new_workbook(self) -> None:
        self.path = None
        self._attach(Workbook(), trusted=True)

    def open(self, path: str) -> bool:
        """Open *path*; returns True when the workbook is trusted."""
        wb = load_workbook(path)
        trusted = self.trust_store.is_trusted(wb)
        self.path = os.path.abspath(path)
        self._attach(wb, trusted=trusted)
        self.settings.add_recent(self.path)
        return trusted

    def restore_recovered(self, entry, wb=None) -> bool:
        """Open a recovery snapshot; the workbook keeps its original file name
        but counts as unsaved.  Returns True when it is trusted."""
        from pysheet.security.trust import fingerprint

        from .recovery import RecoveryManager

        wb = wb or RecoveryManager.load(entry)
        trusted = (entry.trusted and fingerprint(wb) == entry.fingerprint) or self.trust_store.is_trusted(wb)
        self.path = entry.original_path
        self._attach(wb, trusted=trusted)
        self.stack.mark_dirty()
        return trusted

    def save(self, path: Optional[str] = None) -> str:
        """Save now (blocking).  The window saves in the background with
        prepare_save() / write_save() / finish_save() instead."""
        job = self.prepare_save(path)
        self.write_save(job)
        return self.finish_save(job)

    def prepare_save(self, path: Optional[str] = None) -> "SaveJob":
        """Snapshot the workbook for saving (fast; GUI thread)."""
        from pysheet.persistence.workbook_file import build_members
        from pysheet.security.trust import fingerprint

        target = path or self.path
        if not target:
            raise EditError("no file name")
        if not target.lower().endswith(".pysheet"):
            target += ".pysheet"
        return SaveJob(os.path.abspath(target), build_members(self.wb), bool(self.settings.get("keep_backup_on_save")),
                       self._stack_version, fingerprint(self.wb) if self.engine.trusted else None, self.wb)

    @staticmethod
    def write_save(job: "SaveJob") -> None:
        """Compress, write and verify (slow part; safe on a worker thread)."""
        from pysheet.persistence.workbook_file import write_members

        write_members(job.members, job.path, job.keep_backup)

    def finish_save(self, job: "SaveJob") -> str:
        """Bookkeeping after a successful write (GUI thread)."""
        if job.workbook is not self.wb:   # another workbook was opened meanwhile
            return job.path
        self.path = job.path
        self.engine.set_base_dir(os.path.dirname(self.path))
        if self._stack_version == job.stack_version:
            self.stack.mark_clean()      # nothing was edited while saving
        if job.fingerprint:
            # The user's own edits in a trusted session stay trusted.
            self.trust_store.trust(self.wb, self.path, job.fingerprint)
        self.settings.add_recent(self.path)
        return self.path

    def trust(self) -> None:
        self.trust_store.trust(self.wb, self.path)
        self.engine.set_trusted(True)

    @property
    def dirty(self) -> bool:
        return not self.stack.is_clean

    @property
    def title(self) -> str:
        name = os.path.basename(self.path) if self.path else "Untitled"
        return ("*" if self.dirty else "") + name

    def shutdown(self) -> None:
        self.engine.shutdown()

    # ------------------------------------------------------------- editing
    def _push(self, cmd: C.Command) -> C.Command:
        try:
            return self.stack.push(cmd)
        except (ValueError, KeyError) as exc:
            raise EditError(str(exc)) from exc

    def edit_cell(self, key: Key, text: str) -> bool:
        cell = self.wb.cell(key)
        kind = cell.kind if cell is not None and cell.kind in (CellType.SCRIPT, CellType.LATEX) else None
        flags = dict(cell.flags) if cell is not None and cell.flags else None
        if cell is not None and type(cell.value).__name__ == "ImageValue" and not text.strip():
            return False  # leaving a picture cell's (empty) editor does not delete the picture
        content = parse_input(text, kind, flags)
        if content.kind is not CellType.VALUE and content.flags and "control" in content.flags:
            content.flags = {k: v for k, v in content.flags.items() if k != "control"} or None
        if content == self.wb.content(key):
            return False
        self._push(self._fit_rows(C.SetContents([(key, content)]), [(key, content)]))
        return True

    def _fit_rows(self, cmd: C.Command, items) -> C.Command:
        """Wrap *cmd* with row-height increases so LaTeX cells fit (one undo step)."""
        if self.latex_height is None:
            return cmd
        from pysheet.core.worksheet import DEFAULT_ROW_HEIGHT

        sizes: Dict[Tuple[str, int], int] = {}
        for key, content in items:
            if content.kind is not CellType.LATEX or not content.source:
                continue
            h = self.latex_height(key, content.source)
            if not h:
                continue
            sheet = self.wb.sheet(key[0])
            current = sheet.row_heights.get(key[1], DEFAULT_ROW_HEIGHT)
            if h + 6 > current:
                sizes[(key[0], key[1])] = max(sizes.get((key[0], key[1]), 0), min(400, h + 6))
        if not sizes:
            return cmd
        resizes = {}
        for (sid, row), h in sizes.items():
            resizes.setdefault(sid, {})[row] = h
        return C.Macro(cmd.label, [cmd] + [C.Resize(sid, "row", rows) for sid, rows in resizes.items()])

    def set_contents(self, items: Sequence[Tuple[Key, CellContent]], label: Optional[str] = None) -> None:
        if items:
            self._push(self._fit_rows(C.SetContents(items, label), items))

    def set_cell_type(self, keys: Iterable[Key], kind: CellType) -> None:
        changes = []
        for key in keys:
            current = self.wb.content(key)
            if current.kind is kind:
                continue
            if kind is CellType.VALUE:
                text = current.source or ""
                changes.append((key, parse_input("'" + text if text else "")))
            elif current.kind is CellType.VALUE:
                text = edit_text(current)
                if text.startswith("'"):
                    text = text[1:]
                changes.append((key, CellContent(kind, text, None, current.flags)))
            else:
                changes.append((key, CellContent(kind, current.source or "", None, current.flags)))
        if changes:
            self._push(C.SetContents(changes, "Change cell type to %s" % kind.value))

    def toggle_parallel(self, keys: Iterable[Key]) -> None:
        changes = []
        for key in keys:
            content = self.wb.content(key)
            if content.kind is not CellType.FORMULA:
                continue
            flags = dict(content.flags or {})
            if flags.get("parallel"):
                flags.pop("parallel")
            else:
                flags["parallel"] = True
            changes.append((key, CellContent(content.kind, content.source, None, flags or None)))
        if changes:
            self._push(C.SetContents(changes, "Toggle parallel formula"))

    def clear(self, keys: Iterable[Key], formats: bool = False) -> None:
        keys = list(keys)
        cmds: List[C.Command] = []
        content_keys = [k for k in keys if self.wb.cell(k) is not None and not self.wb.cell(k).is_blank]
        if content_keys:
            # Clearing keeps cell controls (remove them explicitly)
            cmds.append(C.SetContents([(k, CellContent(CellType.VALUE, None, None, self._control_flags(k)))
                                       for k in content_keys], "Clear"))
        if formats:
            style_keys = [k for k in keys if self.wb.cell(k) is not None and self.wb.cell(k).style_id]
            if style_keys:
                cmds.append(C.SetStyleIds([(k, 0) for k in style_keys], "Clear formats"))
        if len(cmds) == 1:
            self._push(cmds[0])
        elif cmds:
            self._push(C.Macro("Clear", cmds))

    def _control_flags(self, key: Key) -> Optional[dict]:
        cell = self.wb.cell(key)
        if cell is not None and cell.flags and "control" in cell.flags:
            return {"control": cell.flags["control"]}
        return None

    def apply_style(self, keys: Iterable[Key], props: Dict[str, Any], label: str = "Format cells") -> None:
        keys = list(keys)
        if keys:
            self._push(C.SetStyle(keys, props, label))

    def apply_borders(self, sheet_id: str, region: Region, mode: str, spec: str = "thin #000000") -> None:
        r1, c1, r2, c2 = region
        cmds: List[C.Command] = []
        keys = [(sheet_id, r, c) for r in range(r1, r2 + 1) for c in range(c1, c2 + 1)]
        if mode == "none":
            cmds.append(C.SetStyle(keys, {"border_top": None, "border_bottom": None, "border_left": None, "border_right": None}))
        elif mode == "all":
            cmds.append(C.SetStyle(keys, {"border_top": spec, "border_bottom": spec, "border_left": spec, "border_right": spec}))
        elif mode == "outer":
            cmds.append(C.SetStyle([(sheet_id, r1, c) for c in range(c1, c2 + 1)], {"border_top": spec}))
            cmds.append(C.SetStyle([(sheet_id, r2, c) for c in range(c1, c2 + 1)], {"border_bottom": spec}))
            cmds.append(C.SetStyle([(sheet_id, r, c1) for r in range(r1, r2 + 1)], {"border_left": spec}))
            cmds.append(C.SetStyle([(sheet_id, r, c2) for r in range(r1, r2 + 1)], {"border_right": spec}))
        elif mode == "bottom":
            cmds.append(C.SetStyle([(sheet_id, r2, c) for c in range(c1, c2 + 1)], {"border_bottom": spec}))
        else:
            raise EditError("unknown border mode %r" % mode)
        self._push(C.Macro("Borders", cmds))

    def merge(self, sheet_id: str, region: Region) -> None:
        self._push(C.Merge(sheet_id, region))

    def unmerge(self, sheet_id: str, region: Region) -> None:
        self._push(C.Unmerge(sheet_id, region))

    def resize(self, sheet_id: str, axis: str, sizes: Dict[int, Optional[int]]) -> None:
        self._push(C.Resize(sheet_id, axis, sizes))

    def reset_sizes(self, sheet_id: str, axis: str, indices: Iterable[int]) -> None:
        """Back to the default row height / column width."""
        sheet = self.wb.sheet(sheet_id)
        store = sheet.col_widths if axis == "col" else sheet.row_heights
        sizes = {i: None for i in indices if i in store}
        if sizes:
            self._push(C.Resize(sheet_id, axis, sizes))

    # ---------------------------------------------------- structural edits
    def insert_lines(self, sheet_id: str, axis: str, at: int, count: int = 1) -> int:
        """Insert *count* rows/columns before index *at*; returns how many
        references were adjusted."""
        cmd = self._push(InsertDelete(sheet_id, axis, at, abs(count)))
        return cmd.references_changed

    def delete_lines(self, sheet_id: str, axis: str, at: int, count: int = 1) -> int:
        cmd = self._push(InsertDelete(sheet_id, axis, at, -abs(count)))
        return cmd.references_changed

    def move_cells(self, src_sheet: str, region: Region, dst_sheet: str, dst_row: int, dst_col: int) -> int:
        if src_sheet == dst_sheet and (dst_row, dst_col) == (region[0], region[1]):
            return 0
        try:
            cmd = MoveCells(src_sheet, region, dst_sheet, dst_row, dst_col)
        except ValueError as exc:
            raise EditError(str(exc)) from exc
        self._push(cmd)
        return cmd.references_changed

    def destination_occupied(self, sheet_id: str, region: Region, exclude: Optional[Region] = None,
                             exclude_sheet: Optional[str] = None) -> bool:
        r1, c1, r2, c2 = region
        for (r, c), cell in self.wb.sheet(sheet_id).cells.items():
            if r1 <= r <= r2 and c1 <= c <= c2 and not cell.is_blank:
                if exclude is not None and exclude_sheet == sheet_id and \
                        exclude[0] <= r <= exclude[2] and exclude[1] <= c <= exclude[3]:
                    continue
                return True
        return False

    @staticmethod
    def shifted(content: CellContent, dr: int, dc: int) -> CellContent:
        """*content* copied by (dr, dc): relative references adjusted."""
        if content.kind not in (CellType.FORMULA, CellType.SCRIPT) or not content.source or (dr, dc) == (0, 0):
            return content
        source, n = rewrite_source(content.source, offset_transform(dr, dc))
        if not n:
            return content
        return CellContent(content.kind, source, content.value, content.flags)

    @staticmethod
    def has_relative_refs(contents: Iterable[CellContent]) -> bool:
        return any(c.kind in (CellType.FORMULA, CellType.SCRIPT) and c.source and has_relative_references(c.source)
                   for c in contents)

    def fill(self, sheet_id: str, source: Region, target: Region, adjust: bool = True) -> None:
        """Repeat the *source* block over *target* (fill handle): contents and
        formats; formulas are shifted when *adjust* is true."""
        r1, c1, r2, c2 = source
        h, w = r2 - r1 + 1, c2 - c1 + 1
        contents = []
        styles = []
        for r in range(target[0], target[2] + 1):
            for c in range(target[1], target[3] + 1):
                if r1 <= r <= r2 and c1 <= c <= c2:
                    continue
                sr = r1 + (r - r1) % h
                sc = c1 + (c - c1) % w
                src_cell = self.wb.cell((sheet_id, sr, sc))
                content = src_cell.content() if src_cell is not None else CellContent.blank()
                if content.flags and {"control", "chart", "textbox", "comment"} & set(content.flags):
                    content = CellContent(content.kind, content.source, content.value,
                                          {k: v for k, v in content.flags.items()
                                           if k not in ("control", "chart", "textbox", "comment")} or None)
                if adjust:
                    content = self.shifted(content, r - sr, c - sc)
                key = (sheet_id, r, c)
                if content != self.wb.content(key):
                    contents.append((key, content))
                style_id = src_cell.style_id if src_cell is not None else 0
                existing = self.wb.cell(key)
                if (existing.style_id if existing is not None else 0) != style_id:
                    styles.append((key, style_id))
        cmds: List[C.Command] = []
        if contents:
            cmds.append(C.SetContents(contents, "Fill"))
        if styles:
            cmds.append(C.SetStyleIds(styles, "Fill formats"))
        if cmds:
            self._push(C.Macro("Fill", cmds) if len(cmds) > 1 else cmds[0])

    def fill_selection(self, anchor: Key, keys: Iterable[Key], text: str, adjust: bool = True) -> None:
        """Ctrl+Enter: enter *text* (typed in *anchor*) into every selected cell."""
        cell = self.wb.cell(anchor)
        kind = cell.kind if cell is not None and cell.kind in (CellType.SCRIPT, CellType.LATEX) else None
        base = parse_input(text, kind, None)
        items = []
        for key in keys:
            existing = self.wb.cell(key)
            flags = dict(existing.flags) if existing is not None and existing.flags else None
            content = CellContent(base.kind, base.source, base.value, flags if base.kind is CellType.VALUE else
                                  ({k: v for k, v in flags.items() if k != "control"} or None) if flags else None)
            if adjust and key[0] == anchor[0]:
                content = self.shifted(content, key[1] - anchor[1], key[2] - anchor[2])
            if content != self.wb.content(key):
                items.append((key, content))
        if items:
            self._push(self._fit_rows(C.SetContents(items, "Fill selection"), items))

    # ------------------------------------------------------- copy / paste
    def copy_block(self, sheet_id: str, region: Region) -> Tuple[str, List[List[Tuple[CellContent, int]]]]:
        r1, c1, r2, c2 = region
        grid = []
        lines = []
        for r in range(r1, r2 + 1):
            row = []
            texts = []
            for c in range(c1, c2 + 1):
                cell = self.wb.cell((sheet_id, r, c))
                content = cell.content() if cell is not None else CellContent.blank()
                row.append((content, cell.style_id if cell is not None else 0))
                t = edit_text(content)
                if any(ch in t for ch in '\t\n"'):
                    t = '"' + t.replace('"', '""') + '"'
                texts.append(t)
            grid.append(row)
            lines.append("\t".join(texts))
        return "\n".join(lines), grid

    def paste_block(self, anchor: Key, grid: List[List[Tuple[CellContent, int]]], values_only: bool = False,
                    with_styles: bool = True, offset: Optional[Tuple[int, int]] = None) -> None:
        """Paste copied cells at *anchor*; with *offset* (rows, cols from the
        copied position) relative formula references are adjusted."""
        sid, r0, c0 = anchor
        contents = []
        styles = []
        for i, row in enumerate(grid):
            for j, (content, style_id) in enumerate(row):
                key = (sid, r0 + i, c0 + j)
                if values_only and content.kind is CellType.FORMULA:
                    continue
                if offset is not None:
                    content = self.shifted(content, offset[0], offset[1])
                if content != self.wb.content(key):
                    contents.append((key, content))
                if with_styles and not values_only:
                    existing = self.wb.cell(key)
                    if (existing.style_id if existing is not None else 0) != style_id:
                        styles.append((key, style_id))
        cmds: List[C.Command] = []
        if contents:
            cmds.append(C.SetContents(contents, "Paste"))
        if styles:
            cmds.append(C.SetStyleIds(styles, "Paste formats"))
        if cmds:
            self._push(C.Macro("Paste", cmds) if len(cmds) > 1 else cmds[0])

    def paste_values(self, anchor: Key, source_keys: List[List[Key]]) -> None:
        """Paste calculated values (formulas become their current values)."""
        sid, r0, c0 = anchor
        contents = []
        for i, row in enumerate(source_keys):
            for j, key in enumerate(row):
                sheet = self.wb.sheet(key[0])
                _, value = sheet.display_value(key[1], key[2])
                cell = self.wb.cell(key)
                if cell is not None and cell.error is not None:
                    value = None
                contents.append(((sid, r0 + i, c0 + j), CellContent(CellType.VALUE, None, value)))
        if contents:
            self._push(C.SetContents(contents, "Paste values"))

    def paste_text(self, anchor: Key, text: str) -> None:
        rows = parse_tsv(text)
        sid, r0, c0 = anchor
        contents = []
        for i, row in enumerate(rows):
            for j, value in enumerate(row):
                content = parse_input(value)
                if content != self.wb.content((sid, r0 + i, c0 + j)):
                    contents.append(((sid, r0 + i, c0 + j), content))
        if contents:
            self._push(C.SetContents(contents, "Paste"))

    # --------------------------------------------------------------- import
    def import_csv(self, path: str, options: Optional[Dict[str, Any]] = None,
                   destination: Optional[Dict[str, Any]] = None):
        """Import a delimited text file (one undo step). Returns (sheet id, (rows, cols), options used)."""
        from pysheet.core.csv_import import CsvError, import_file

        try:
            cmd, sid, eff, shape = import_file(self.wb, path, options, destination)
        except (CsvError, OSError, UnicodeError) as exc:
            raise EditError("cannot import %s: %s" % (os.path.basename(path), exc)) from exc
        self._push(cmd)
        return sid, shape, eff

    # -------------------------------------------------------------- charts
    def insert_chart(self, key: Key, code: str, options: Optional[Dict[str, Any]] = None) -> None:
        from pysheet.core.charts import ChartError, normalize_chart

        opts = dict(options or {})
        opts.setdefault("anchor", [key[1], key[2]])
        try:
            chart = normalize_chart(opts)
        except ChartError as exc:
            raise EditError(str(exc)) from exc
        self._push(C.Macro("Insert chart", [
            C.SetContents([(key, CellContent(CellType.FORMULA, code))], "Insert chart"),
            C.SetFlags([(key, {"chart": chart})], "Chart options"),
        ]))

    def insert_picture(self, key: Key, image, floating: bool = False) -> None:
        """Put a picture (ImageValue) into a cell, or float it over the sheet (one undo step)."""
        from pysheet.core.charts import normalize_chart
        from pysheet.core.worksheet import DEFAULT_ROW_HEIGHT

        cmds: List[C.Command] = [C.SetContents([(key, CellContent(CellType.VALUE, None, image))], "Insert picture")]
        w, h = max(1, image.width), max(1, image.height)
        if floating:
            scale = min(1.0, 480.0 / w, 480.0 / h)
            cmds.append(C.SetFlags([(key, {"chart": normalize_chart({
                "width": max(80, int(w * scale)), "height": max(80, int(h * scale)), "anchor": [key[1], key[2]]})})], "Picture"))
        else:
            sheet = self.wb.sheet(key[0])
            want = min(200, h)
            if want > sheet.row_heights.get(key[1], DEFAULT_ROW_HEIGHT):
                cmds.append(C.Resize(key[0], "row", {key[1]: want}))
            from pysheet.core.worksheet import DEFAULT_COL_WIDTH

            row_h = max(want, sheet.row_heights.get(key[1], DEFAULT_ROW_HEIGHT))
            col_w = min(400, int(w * min(1.0, row_h / h)) + 6)
            if col_w > sheet.col_widths.get(key[2], DEFAULT_COL_WIDTH):
                cmds.append(C.Resize(key[0], "col", {key[2]: col_w}))
        self._push(C.Macro("Insert picture", cmds))

    def float_picture(self, key: Key) -> None:
        from pysheet.core.charts import is_picture, normalize_chart

        cell = self.wb.cell(key)
        if not is_picture(cell):
            raise EditError("the cell does not hold a picture")
        w, h = max(1, cell.value.width), max(1, cell.value.height)
        scale = min(1.0, 480.0 / w, 480.0 / h)
        self._push(C.SetFlags([(key, {"chart": normalize_chart({
            "width": max(80, int(w * scale)), "height": max(80, int(h * scale)), "anchor": [key[1], key[2]]})})],
            "Float picture"))

    def set_chart_options(self, key: Key, **changes: Any) -> None:
        from pysheet.core.charts import ChartError, chart_of, normalize_chart

        cell = self.wb.cell(key)
        current = chart_of(cell)
        if current is None:
            if cell is None or cell.kind is not CellType.FORMULA:
                raise EditError("charts need a formula cell that returns a figure")
        from pysheet.core.charts import is_picture

        if is_picture(cell) and {"width", "height"} & set(changes):
            # pictures keep their proportions when resized
            ratio = max(1, cell.value.height) / max(1, cell.value.width)
            changes["height"] = max(80, int(round((changes.get("width") or current["width"]) * ratio)))
            current = {"anchor": [key[1], key[2]]}
        new = dict(current)
        new.update({k: v for k, v in changes.items() if v is not None or k == "title"})
        if new.get("title") is None:
            new.pop("title", None)
        try:
            new = normalize_chart(new)
        except ChartError as exc:
            raise EditError(str(exc)) from exc
        if new == current:
            return
        if set(changes) == {"anchor"}:
            label = "Move chart"
        elif set(changes) <= {"width", "height"}:
            label = "Resize chart"
        else:
            label = "Chart options"
        self._push(C.SetFlags([(key, {"chart": new})], label))

    # ------------------------------------------------ conditional formatting
    def set_conditional_formats(self, sheet_id: str, rules: List[Dict[str, Any]]) -> None:
        """Replace the sheet's conditional formatting rules (one undo step)."""
        from pysheet.core.condformat import RuleError, SetConditionalFormats, normalize_rules

        try:
            clean = normalize_rules(rules)
        except RuleError as exc:
            raise EditError(str(exc)) from exc
        if clean == self.wb.sheet(sheet_id).cond_formats:
            return
        self._push(SetConditionalFormats(sheet_id, clean))

    # ------------------------------------------------------------ comments
    def set_comment(self, key: Key, text: Optional[str]) -> None:
        """Attach a comment to a cell, chart or text box (None / "" deletes it)."""
        import datetime as _dt
        import getpass

        from pysheet.core.charts import comment_of, normalize_comment

        text = (text or "").strip("\n")
        cell = self.wb.cell(key)
        if (comment_of(cell) or "") == text:
            return
        if not text:
            self._push(C.SetFlags([(key, {"comment": None})], "Delete comment"))
            return
        try:
            author = getpass.getuser()
        except Exception:  # pragma: no cover
            author = ""
        spec = normalize_comment({"text": text, "author": author,
                                  "time": _dt.datetime.now().replace(microsecond=0).isoformat(sep=" ")})
        self._push(C.SetFlags([(key, {"comment": spec})], "Edit comment" if comment_of(cell) else "Add comment"))

    # ----------------------------------------------------------- text boxes
    def insert_textbox(self, key: Key, markdown: str = "", width: int = 320, height: int = 160) -> None:
        """A floating text box (Markdown with LaTeX and pictures) anchored at *key*."""
        from pysheet.core.charts import normalize_chart

        self._push(C.Macro("Insert text box", [
            C.SetContents([(key, CellContent(CellType.VALUE, None, markdown))], "Insert text box"),
            C.SetFlags([(key, {"chart": normalize_chart({"width": width, "height": height, "anchor": [key[1], key[2]]}),
                               "textbox": {}})], "Text box"),
        ]))

    def set_textbox(self, key: Key, markdown: str, images: Optional[Dict[str, str]] = None,
                    style: Optional[Dict[str, Any]] = None) -> None:
        """Change a text box's Markdown (and its pictures / style) as one undo step.
        Pictures no longer referenced in the text are dropped."""
        from pysheet.core.charts import ChartError, is_textbox, normalize_textbox

        cell = self.wb.cell(key)
        if not is_textbox(cell):
            raise EditError("there is no text box in this cell")
        spec = dict(cell.flags["textbox"])
        if images is not None:
            spec["images"] = dict(images)
        spec["images"] = {k: v for k, v in (spec.get("images") or {}).items() if ("img:%s)" % k) in markdown}
        if style:
            spec.update(style)
        try:
            spec = normalize_textbox(spec)
        except ChartError as exc:
            raise EditError(str(exc)) from exc
        cmds: List[C.Command] = []
        if cell.value != markdown:
            flags = dict(cell.flags)
            cmds.append(C.SetContents([(key, CellContent(CellType.VALUE, None, markdown, flags))], "Edit text box"))
        if spec != cell.flags["textbox"]:
            cmds.append(C.SetFlags([(key, {"textbox": spec})], "Text box"))
        if cmds:
            self._push(C.Macro("Edit text box", cmds) if len(cmds) > 1 else cmds[0])

    def remove_chart_presentation(self, key: Key) -> None:
        self._push(C.SetFlags([(key, {"chart": None})], "Show as cell value"))

    def delete_chart(self, key: Key) -> None:
        self._push(C.SetContents([(key, CellContent.blank())], "Delete chart"))

    # ---------------------------------------------------- background pictures
    def _background(self, sheet_id: str, index: int):
        pics = self.wb.sheet(sheet_id).backgrounds
        if not 0 <= index < len(pics):
            raise EditError("there is no such background picture")
        return pics[index]

    def _set_backgrounds(self, sheet_id: str, pictures, label: str) -> None:
        from pysheet.core.backgrounds import BackgroundError, SetBackgrounds

        if list(pictures) != self.wb.sheet(sheet_id).backgrounds:
            try:
                cmd = SetBackgrounds(sheet_id, pictures, label)
            except BackgroundError as exc:
                raise EditError(str(exc)) from exc
            self._push(cmd)

    def insert_background(self, sheet_id: str, row: int, col: int, image, name: str = "") -> int:
        """Put *image* (ImageValue) behind the cells, its top-left corner at
        the cell (row, col), at its own size.  Returns its index."""
        from pysheet.core.backgrounds import MAX_SIZE, BackgroundPicture, natural_size

        w, h = natural_size(image)
        scale = min(1.0, MAX_SIZE / w, MAX_SIZE / h)
        pic = BackgroundPicture(image, row, col, 0, 0, max(8, int(w * scale)), max(8, int(h * scale)), 1.0,
                                name or image.source or "")
        pics = self.wb.sheet(sheet_id).backgrounds + [pic]
        self._set_backgrounds(sheet_id, pics, "Insert background picture")
        return len(pics) - 1

    def update_background(self, sheet_id: str, index: int, label: str = "Background picture", **changes: Any) -> None:
        """Change position (row, col, dx, dy), size (width, height), opacity or name."""
        from dataclasses import replace

        allowed = {"row", "col", "dx", "dy", "width", "height", "opacity", "name"}
        if set(changes) - allowed:
            raise EditError("unknown background picture options: %s" % ", ".join(sorted(set(changes) - allowed)))
        pics = list(self.wb.sheet(sheet_id).backgrounds)
        pics[index] = replace(self._background(sheet_id, index), **changes)
        self._set_backgrounds(sheet_id, pics, label)

    def remove_background(self, sheet_id: str, index: int) -> None:
        self._background(sheet_id, index)
        pics = list(self.wb.sheet(sheet_id).backgrounds)
        del pics[index]
        self._set_backgrounds(sheet_id, pics, "Delete background picture")

    def send_picture_behind_cells(self, key: Key) -> int:
        """Turn the picture in *key* (floating or in the cell) into a
        background picture at the same place and size, freeing the cell."""
        from pysheet.core.backgrounds import BackgroundPicture, SetBackgrounds, natural_size
        from pysheet.core.charts import chart_anchor, chart_of, is_picture

        cell = self.wb.cell(key)
        if not is_picture(cell):
            raise EditError("the cell does not hold a picture")
        ch = chart_of(cell)
        if ch is not None:
            (row, col), width, height = chart_anchor(key, ch), ch["width"], ch["height"]
        else:
            row, col = key[1], key[2]
            width, height = natural_size(cell.value)
        pic = BackgroundPicture(cell.value, row, col, 0, 0, width, height, 1.0, cell.value.source or "")
        pics = self.wb.sheet(key[0]).backgrounds + [pic]
        self._push(C.Macro("Send picture behind cells", [
            C.SetContents([(key, CellContent.blank())], "Send picture behind cells"),
            SetBackgrounds(key[0], pics, "Send picture behind cells"),
        ]))
        return len(pics) - 1

    def bring_background_to_front(self, sheet_id: str, index: int) -> Key:
        """The reverse: a floating picture in the anchor cell (which must be empty)."""
        from pysheet.core.backgrounds import SetBackgrounds
        from pysheet.core.charts import normalize_chart
        from pysheet.kernel.addressing import format_cell

        pic = self._background(sheet_id, index)
        key = (sheet_id, pic.row, pic.col)
        cell = self.wb.cell(key)
        if cell is not None and not cell.is_blank:
            raise EditError("%s is not empty: a picture in front of the cells needs an empty cell at its top-left corner"
                            % format_cell(pic.row, pic.col))
        pics = list(self.wb.sheet(sheet_id).backgrounds)
        del pics[index]
        chart = normalize_chart({"width": max(80, min(4000, pic.width)), "height": max(80, min(4000, pic.height)),
                                 "anchor": [pic.row, pic.col]})
        self._push(C.Macro("Bring picture in front of cells", [
            SetBackgrounds(sheet_id, pics, "Bring picture in front of cells"),
            C.SetContents([(key, CellContent(CellType.VALUE, None, pic.image))], "Bring picture in front of cells"),
            C.SetFlags([(key, {"chart": chart})], "Picture"),
        ]))
        return key

    def set_display_mode(self, keys: Iterable[Key], mode: str) -> None:
        if mode not in ("compact", "expanded"):
            raise EditError("display mode must be compact or expanded")
        items = [(k, {"display": "expanded" if mode == "expanded" else None}) for k in keys]
        if items:
            self._push(C.SetFlags(items, "Object display: %s" % mode))

    # ------------------------------------------------------------ controls
    def set_control(self, key: Key, spec: Optional[Dict[str, Any]]) -> None:
        """Insert, change (spec dict) or remove (None) the control in a cell."""
        from pysheet.core.controls import ControlError, control_of, default_value, normalize_control

        cell = self.wb.cell(key)
        flags = dict(cell.flags) if cell is not None and cell.flags else {}
        old_ctl = control_of(cell)
        if spec is None:
            if old_ctl is None:
                return
            flags.pop("control", None)
            value = cell.value if cell.kind is CellType.VALUE else None
            label = "Remove control"
        else:
            try:
                ctl = normalize_control(spec)
            except ControlError as exc:
                raise EditError(str(exc)) from exc
            flags["control"] = ctl
            value = cell.value if cell is not None and cell.kind is CellType.VALUE else None
            if ctl["type"] == "button":
                value = None
            elif value is None and not ctl.get("link"):
                value = default_value(ctl)
            label = ("Edit %s" if old_ctl else "Insert %s") % ctl["type"]
        cmd: C.Command = C.SetContents([(key, CellContent(CellType.VALUE, None, value, flags or None))], label)
        if spec is not None and old_ctl is None:
            from pysheet.core.worksheet import DEFAULT_COL_WIDTH

            need = {"slider": 180, "dropdown": 120, "checkbox": 0, "button": 0}[ctl["type"]]
            if need > self.wb.sheet(key[0]).col_widths.get(key[2], DEFAULT_COL_WIDTH):
                cmd = C.Macro(label, [cmd, C.Resize(key[0], "col", {key[2]: need})])  # room to operate it
        self._push(cmd)

    def set_control_value(self, key: Key, value: Any) -> Tuple[Any, Any]:
        """Set the value of a checkbox/dropdown/slider (own or linked cell).

        Returns (old, new).  The edit is undoable and counts as a user change
        (it fires on_change handlers), then the control's callback runs."""
        from pysheet.core.controls import control_of, control_value, snap_slider, value_key

        ctl = control_of(self.wb.cell(key))
        if ctl is None or ctl["type"] == "button":
            raise EditError("not a value control")
        vk = value_key(self.wb, key, ctl)
        if vk is None:
            raise EditError("the linked cell %r does not exist" % ctl.get("link"))
        if ctl["type"] == "slider":
            value = snap_slider(ctl, value)
        elif ctl["type"] == "checkbox":
            value = bool(value)
        old = control_value(self.wb, key, ctl)
        target = self.wb.cell(vk)
        flags = dict(target.flags) if target is not None and target.flags else None
        self._push(C.SetContents([(vk, CellContent(CellType.VALUE, None, value, flags))],
                                 "%s %s" % (ctl["type"].capitalize(), "toggled" if ctl["type"] == "checkbox" else "changed"),
                                 origin="control"))
        self.engine.control_changed(key, value, old)
        return old, value

    def toggle_checkbox(self, key: Key) -> None:
        from pysheet.core.controls import control_of, control_value

        ctl = control_of(self.wb.cell(key))
        if ctl is None or ctl["type"] != "checkbox":
            raise EditError("not a checkbox")
        self.set_control_value(key, not bool(control_value(self.wb, key, ctl)))

    # ------------------------------------------------------------- sheets
    def add_sheet(self, name: Optional[str] = None, index: Optional[int] = None) -> str:
        sheet = Worksheet(new_id("s"), name or self.wb.unique_sheet_name())
        self._push(C.AddSheet(sheet, index))
        return sheet.id

    def remove_sheet(self, sheet_id: str) -> None:
        self._push(C.RemoveSheet(sheet_id))

    def rename_sheet(self, sheet_id: str, name: str) -> None:
        if self.wb.sheet(sheet_id).name == name.strip():
            return
        try:
            cmd = C.RenameSheet(sheet_id, name)
        except ValueError as exc:
            raise EditError(str(exc)) from exc
        self._push(cmd)

    def move_sheet(self, sheet_id: str, index: int) -> None:
        if self.wb.sheet_index(sheet_id) != index:
            self._push(C.MoveSheet(sheet_id, index))

    # --------------------------------------------------------------- code
    def set_code(self, scope: str, target: Optional[str], source: Optional[str]) -> None:
        if scope == "global":
            current = self.wb.global_code
        elif scope == "sheet":
            current = self.wb.sheet(target).code
        else:
            current = self.wb.modules.get(target)
        if current == source:
            return
        self._push(C.SetCode(scope, target, source))

    def import_module_file(self, path: str, name: Optional[str] = None) -> str:
        """Copy an external ``.py`` file into the workbook as an embedded module."""
        name = name or os.path.splitext(os.path.basename(path))[0]
        try:
            with open(path, "r", encoding="utf-8") as fh:
                source = fh.read()
        except (OSError, UnicodeDecodeError) as exc:
            raise EditError("cannot read %s: %s" % (path, exc)) from exc
        from pysheet.core.workbook import validate_module_name

        try:
            validate_module_name(name)
        except ValueError as exc:
            raise EditError("%s – rename the module" % exc) from exc
        self._push(C.SetCode("module", name, source, label="Import module %s" % name))
        return name

    def set_setting(self, key: str, value: Any) -> None:
        if self.wb.settings.get(key) != value:
            self._push(C.SetSettings({key: value}))


class SaveJob:
    """A snapshot being saved: serialised members plus what finish_save needs."""

    __slots__ = ("path", "members", "keep_backup", "stack_version", "fingerprint", "workbook")

    def __init__(self, path, members, keep_backup, stack_version, fingerprint, workbook):
        self.path = path
        self.members = members
        self.keep_backup = keep_backup
        self.stack_version = stack_version
        self.fingerprint = fingerprint
        self.workbook = workbook


def parse_tsv(text: str) -> List[List[str]]:
    """Parse tab-separated clipboard text (Excel quoting for embedded newlines)."""
    rows: List[List[str]] = []
    row: List[str] = []
    field: List[str] = []
    i = 0
    in_quotes = False
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if text.endswith("\n"):
        text = text[:-1]
    at_field_start = True
    while i < len(text):
        ch = text[i]
        if in_quotes:
            if ch == '"':
                if i + 1 < len(text) and text[i + 1] == '"':
                    field.append('"')
                    i += 1
                else:
                    in_quotes = False
            else:
                field.append(ch)
        elif ch == '"' and at_field_start:
            in_quotes = True
        elif ch == "\t":
            row.append("".join(field))
            field = []
            at_field_start = True
            i += 1
            continue
        elif ch == "\n":
            row.append("".join(field))
            rows.append(row)
            row, field = [], []
            at_field_start = True
            i += 1
            continue
        else:
            field.append(ch)
        at_field_start = False
        i += 1
    row.append("".join(field))
    rows.append(row)
    return rows
