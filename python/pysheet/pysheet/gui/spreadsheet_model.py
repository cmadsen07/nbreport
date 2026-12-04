"""Qt table model over one worksheet.

The model never owns workbook data: it reads the :class:`Workbook` and turns
edits into commands through the :class:`WorkbookController`.
"""

from __future__ import annotations

from typing import Iterable, Optional, Tuple

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt
from PySide6.QtGui import QBrush, QColor, QFont

from pysheet.core import events as ev
from pysheet.core.cell import CalcState, Cell, CellType
from pysheet.core.charts import chart_of, comment_of, is_image
from pysheet.core.condformat import effective_style
from pysheet.core.controls import control_of, control_value
from pysheet.core.formatting import expanded
from pysheet.core.formatting import compact, is_numeric
from pysheet.core.parsing import edit_text
from pysheet.core.styles import Style
from pysheet.core.workbook import Workbook
from pysheet.kernel.addressing import MAX_COLS, MAX_ROWS, col_to_letters

# Custom roles
CellRole = Qt.UserRole + 1        # the Cell object (or None)
StyleRole = Qt.UserRole + 2       # the resolved Style
SpillRole = Qt.UserRole + 3       # True when the value comes from a spill
StateRole = Qt.UserRole + 4       # CalcState
ControlRole = Qt.UserRole + 5     # (control spec, current value) or None
LatexRole = Qt.UserRole + 6       # (QImage | None, error | None) for LaTeX cells
ImageRole = Qt.UserRole + 7       # ImageValue shown as a thumbnail (not for chart cells)
LATEX_COLOR = "#202124"

MIN_ROWS = 1000
MIN_COLS = 52
GROW_ROWS = 1000
GROW_COLS = 26

_FLAGS_FIXED = Qt.ItemIsEnabled | Qt.ItemIsSelectable
_FLAGS_EDIT = Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsEditable
_COLORS = {}
_ALIGN = {}
_ERROR_COLOR = QColor("#c62828")
_SCRIPT_COLOR = QColor("#5e35b1")
_SPILL_COLOR = QColor("#1a4f8b")
_MUTED_COLOR = QColor("#9e9e9e")

ERROR_LABELS = {
    "cycle": "#CYCLE!",
    "ref": "#REF!",
    "spill": "#SPILL!",
    "cancelled": "#CANCELLED",
    "not_available": "#N/A",
}


class SheetModel(QAbstractTableModel):
    def __init__(self, workbook: Workbook, sheet_id: str, controller, parent=None):
        super().__init__(parent)
        self.wb = workbook
        self.sheet_id = sheet_id
        self.controller = controller
        rows, cols = self.sheet.used_extent()
        self._rows = max(MIN_ROWS, rows + 200)
        self._cols = max(MIN_COLS, cols + 10)
        self._font_cache = {}
        self.zoom = 1.0

    @property
    def sheet(self):
        return self.wb.sheet(self.sheet_id)

    # ------------------------------------------------------------- shape
    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else self._rows

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else self._cols

    def set_zoom(self, zoom: float) -> None:
        """Display scale (Ctrl+mouse wheel); fonts and LaTeX follow it."""
        if zoom == self.zoom:
            return
        self.zoom = zoom
        self._font_cache.clear()
        if self._rows and self._cols:
            self.dataChanged.emit(self.index(0, 0), self.index(self._rows - 1, self._cols - 1))

    def ensure_size(self, rows: int, cols: int) -> None:
        rows = min(MAX_ROWS, rows)
        cols = min(MAX_COLS, cols)
        if rows > self._rows:
            self.beginInsertRows(QModelIndex(), self._rows, rows - 1)
            self._rows = rows
            self.endInsertRows()
        if cols > self._cols:
            self.beginInsertColumns(QModelIndex(), self._cols, cols - 1)
            self._cols = cols
            self.endInsertColumns()

    def grow_rows(self) -> None:
        self.ensure_size(self._rows + GROW_ROWS, self._cols)

    def grow_cols(self) -> None:
        self.ensure_size(self._rows, self._cols + GROW_COLS)

    # -------------------------------------------------------------- data
    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if role == Qt.DisplayRole:
            return col_to_letters(section) if orientation == Qt.Horizontal else str(section + 1)
        if role == Qt.TextAlignmentRole:
            return Qt.AlignCenter
        return None

    def flags(self, index):
        cell = self._sheet_cells().get((index.row(), index.column()))
        if cell is not None and ((cell.flags and ("control" in cell.flags or "textbox" in cell.flags))
                                 or is_image(cell.value)):
            return _FLAGS_FIXED  # controls and pictures are operated, not typed into
        return _FLAGS_EDIT

    def _sheet_cells(self):
        return self.sheet.cells

    def color(self, name: str) -> QColor:
        c = _COLORS.get(name)
        if c is None:
            c = _COLORS[name] = QColor(name)
        return c

    def paint_info(self, r: int, c: int):
        """Everything the delegate needs for one cell, in one Python call.

        Returns None for an empty cell, else
        (cell, style, text, font, fg, bg, alignment, control, latex_image, image, spilled)."""
        sheet = self.sheet
        cell = sheet.cells.get((r, c))
        spilled = False
        if cell is None:
            if (r, c) in sheet.spill_owner:
                spilled = True
            elif (r, c) not in sheet.cf_styles:   # (a rule may format blank cells)
                return None
            style = effective_style(self.wb, self.sheet_id, r, c, self.wb.styles.get(0), 0)
        else:
            style = effective_style(self.wb, self.sheet_id, r, c, self.wb.styles.get(cell.style_id), cell.style_id)
            spilled = cell.is_blank and (r, c) in sheet.spill_owner
        control = None
        latex = None
        image = None
        kind = None
        fg = None
        if cell is not None:
            kind = cell.kind
            if cell.flags and "control" in cell.flags:
                ctl = control_of(cell)
                if ctl is not None:
                    control = (ctl, control_value(self.wb, (self.sheet_id, r, c), ctl))
            if kind is CellType.LATEX:
                from pyshared.gui.latex import render_latex

                latex = render_latex(cell.source or "", (style.font_size or 10.0) * 1.25 * self.zoom, style.color or LATEX_COLOR)[0]
            elif cell.error is None and is_image(cell.value) and chart_of(cell) is None:
                image = cell.value
            if kind is CellType.FORMULA and cell.error is not None:
                fg = _ERROR_COLOR
            elif kind is CellType.FORMULA and cell.value is None:
                fg = _MUTED_COLOR
            elif style.color:
                fg = self.color(style.color)
            elif kind is CellType.SCRIPT:
                fg = _SCRIPT_COLOR
        if spilled and fg is None:
            fg = self.color(style.color) if style.color else _SPILL_COLOR
        text = "" if (control is not None or image is not None) else self.display_text(cell, r, c, style)
        bg = self.color(style.background) if style.background else None
        return (cell, style, text, self._font(style, kind), fg, bg, self._alignment(cell, r, c, style),
                control, latex, image, spilled)

    def _font(self, style: Style, kind: Optional[CellType]) -> Optional[QFont]:
        key = (style.font_family, style.font_size, style.bold, style.italic, style.underline, kind)
        font = self._font_cache.get(key)
        if font is None:
            font = QFont()
            if style.font_family:
                font.setFamily(style.font_family)
            if style.font_size:
                font.setPointSizeF(style.font_size * self.zoom)
            elif self.zoom != 1.0:
                font.setPointSizeF(max(1.0, font.pointSizeF() * self.zoom))
            font.setBold(bool(style.bold))
            font.setItalic(bool(style.italic) or kind is CellType.LATEX)
            font.setUnderline(bool(style.underline))
            if kind is CellType.SCRIPT:
                font.setFamily("Consolas, Menlo, monospace")
            self._font_cache[key] = font
        return font

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        r, c = index.row(), index.column()
        sheet = self.sheet
        cell: Optional[Cell] = sheet.cells.get((r, c))
        if role == CellRole:
            return cell
        if role == LatexRole:
            if cell is None or cell.kind is not CellType.LATEX:
                return None
            from pyshared.gui.latex import render_latex

            st = self.wb.styles.get(cell.style_id)
            return render_latex(cell.source or "", (st.font_size or 10.0) * 1.25 * self.zoom, st.color or LATEX_COLOR)
        if role == ImageRole:
            if cell is not None and cell.error is None and is_image(cell.value) and chart_of(cell) is None:
                return cell.value
            return None
        if role == ControlRole:
            ctl = control_of(cell)
            if ctl is None:
                return None
            return (ctl, control_value(self.wb, (self.sheet_id, r, c), ctl))
        style = effective_style(self.wb, self.sheet_id, r, c, self.wb.styles.get(cell.style_id if cell is not None else 0),
                                cell.style_id if cell is not None else 0)
        if role == StyleRole:
            return style
        if role == SpillRole:
            return (cell is None or cell.is_blank) and (r, c) in sheet.spill_owner
        if role == StateRole:
            return cell.state if cell is not None else None
        if role == Qt.DisplayRole:
            if control_of(cell) is not None:
                return ""  # painted by the delegate
            return self.display_text(cell, r, c, style)
        if role == Qt.EditRole:
            return edit_text(cell.content()) if cell is not None else ""
        if role == Qt.FontRole:
            return self._font(style, cell.kind if cell else None)
        if role == Qt.ForegroundRole:
            if cell is not None and cell.kind is CellType.FORMULA and cell.error is not None:
                return QBrush(QColor("#c62828"))
            if cell is not None and cell.kind is CellType.FORMULA and cell.value is None:
                return QBrush(_MUTED_COLOR)
            if style.color:
                return QBrush(QColor(style.color))
            if cell is not None and cell.kind is CellType.SCRIPT:
                return QBrush(QColor("#5e35b1"))
            if (cell is None or cell.is_blank) and (r, c) in sheet.spill_owner:
                return QBrush(QColor("#1a4f8b"))
            return None
        if role == Qt.BackgroundRole:
            if style.background:
                return QBrush(QColor(style.background))
            return None
        if role == Qt.TextAlignmentRole:
            return self._alignment(cell, r, c, style)
        if role == Qt.ToolTipRole:
            tip = self._tooltip(cell)
            note = comment_of(cell)
            if note:
                c = cell.flags["comment"]
                head = "Comment" + ((" \u2013 %s" % c["author"]) if c.get("author") else "") + \
                    ((", %s" % c["time"]) if c.get("time") else "")
                tip = "%s:\n%s" % (head, note) + (("\n\n" + tip) if tip else "")
            return tip
        return None

    def display_text(self, cell: Optional[Cell], r: int, c: int, style: Style) -> str:
        if cell is not None and cell.flags and "textbox" in cell.flags and chart_of(cell) is not None:
            return ""   # the floating text box shows it
        if cell is None or cell.is_blank:
            if (r, c) in self.sheet.spill_owner:
                return compact(self.sheet.spill_values.get((r, c)), style.number_format)
            return ""
        if cell.kind is CellType.FORMULA:
            if cell.error is not None:
                return ERROR_LABELS.get(cell.error.get("kind"), "#ERROR!")
            if cell.value is None:
                # Never show a formula cell as empty: a None result reads "None",
                # a formula that has not been calculated yet shows its code.
                if cell.state is CalcState.FRESH:
                    return "None"
                first = (cell.source or "").strip().split("\n", 1)[0]
                return "=" + first
            if is_image(cell.value):
                ch = chart_of(cell)
                if ch is not None:
                    return "\u25a3 " + (ch.get("title") or "chart") + (" (in panel)" if ch.get("placement") == "panel" else "")
                return ""  # drawn by the delegate, fitted to the cell
            if cell.flags and cell.flags.get("display") == "expanded":
                return "\n".join(expanded(cell.value).splitlines()[:40])
            return compact(cell.value, style.number_format)
        if cell.kind is CellType.SCRIPT:
            first = (cell.source or "").strip().splitlines()[0] if (cell.source or "").strip() else "script"
            return "▶ " + first
        if cell.kind is CellType.LATEX:
            from pyshared.gui.latex import render_latex

            image, error = render_latex(cell.source or "", (style.font_size or 10.0) * 1.25 * self.zoom, style.color or LATEX_COLOR)
            if image is not None:
                return ""  # painted by the delegate
            return cell.source or ""
        if is_image(cell.value):
            return "\u25a3 picture" if chart_of(cell) is not None else ""
        if cell.flags and cell.flags.get("display") == "expanded" and not isinstance(cell.value, (int, float, str)):
            return "\n".join(expanded(cell.value).splitlines()[:40])
        return compact(cell.value, style.number_format)

    def _alignment(self, cell: Optional[Cell], r: int, c: int, style: Style) -> int:
        h = style.h_align or "general"
        if h == "general":
            if cell is not None and not cell.is_blank:
                value = cell.value
            else:
                value = self.sheet.spill_values.get((r, c))
            numeric = is_numeric(value) and not (cell is not None and cell.kind is CellType.FORMULA and cell.error)
            h_flag = Qt.AlignRight if numeric else Qt.AlignLeft
            if cell is not None and cell.kind is CellType.FORMULA and cell.error is not None:
                h_flag = Qt.AlignCenter
        else:
            h_flag = {"left": Qt.AlignLeft, "center": Qt.AlignHCenter, "right": Qt.AlignRight}[h]
        key = (h_flag, style.v_align or "bottom")
        flag = _ALIGN.get(key)
        if flag is None:
            v_flag = {"top": Qt.AlignTop, "center": Qt.AlignVCenter, "bottom": Qt.AlignBottom}[key[1]]
            flag = _ALIGN[key] = h_flag | v_flag
        return flag

    def _tooltip(self, cell: Optional[Cell]) -> Optional[str]:
        if cell is None:
            return None
        ctl = control_of(cell)
        if ctl is not None:
            what = ctl.get("callback") or ("inline code" if ctl.get("code") else "no callback")
            link = (" \u2013 value in %s" % ctl["link"]) if ctl.get("link") else ""
            return "%s (%s)%s\nRight-click \u25b8 Control properties to edit" % (ctl["type"].capitalize(), what, link)
        if cell.kind is CellType.FORMULA:
            if cell.error is not None:
                text = cell.error.get("message", "Error")
                if cell.error.get("hint"):
                    text += "\n\n" + cell.error["hint"]
                return text
            if cell.state is CalcState.CACHED:
                return "Cached result from the saved file (press Run to recalculate)"
            if cell.state in (CalcState.PENDING, CalcState.RUNNING):
                return "Waiting for calculation" if cell.state is CalcState.PENDING else "Calculating…"
        if cell.kind is CellType.SCRIPT:
            return "Script cell – run it with Ctrl+Shift+Enter"
        if cell.kind is CellType.LATEX:
            from pyshared.gui.latex import render_latex

            _, error = render_latex(cell.source or "")
            return error or cell.source
        return None

    def setData(self, index, value, role=Qt.EditRole):
        if role != Qt.EditRole or not index.isValid():
            return False
        return self.controller.edit_cell((self.sheet_id, index.row(), index.column()), str(value))

    # --------------------------------------------------------- notifications
    def refresh_keys(self, keys: Iterable[Tuple[str, int, int]]) -> None:
        r1 = c1 = None
        r2 = c2 = -1
        for sid, r, c in keys:
            if sid != self.sheet_id:
                continue
            r1 = r if r1 is None else min(r1, r)
            c1 = c if c1 is None else min(c1, c)
            r2 = max(r2, r)
            c2 = max(c2, c)
        if r1 is None:
            return
        self.ensure_size(r2 + 50, c2 + 5)
        self.dataChanged.emit(self.index(r1, c1), self.index(min(r2, self._rows - 1), min(c2, self._cols - 1)))

    def refresh_region(self, region) -> None:
        if region is None:
            return
        r1, c1, r2, c2 = region
        self.ensure_size(r2 + 50, c2 + 5)
        self.dataChanged.emit(self.index(r1, c1), self.index(r2, c2))

    def refresh_all(self) -> None:
        self._font_cache.clear()
        self.beginResetModel()
        rows, cols = self.sheet.used_extent()
        self._rows = max(self._rows, rows + 200)
        self._cols = max(self._cols, cols + 10)
        self.endResetModel()

    def _refresh_linked_controls(self, keys) -> None:
        """Controls display the value of a linked cell / options range: repaint them."""
        from pysheet.core.controls import value_key

        keys = set(keys)
        cells = self.sheet.cells
        cache = getattr(self, "_linked", None)
        if cache is None or any(k[0] == self.sheet_id and ((k[1], k[2]) in cache or (
                cells.get((k[1], k[2])) is not None and cells[(k[1], k[2])].flags)) for k in keys):
            cache = self._linked = {rc for rc, cell in cells.items() if cell.flags and control_of(cell) is not None
                                    and (control_of(cell).get("link") or control_of(cell).get("options_ref"))}
        hits = []
        for (r, c) in cache:
            cell = cells.get((r, c))
            ctl = control_of(cell)
            if ctl is None:
                continue
            vk = value_key(self.wb, (self.sheet_id, r, c), ctl)
            if vk in keys or ctl.get("options_ref"):
                hits.append((self.sheet_id, r, c))
        if hits:
            self.refresh_keys(hits)

    def on_model_event(self, event) -> None:
        if isinstance(event, ev.CellsChanged):
            self.refresh_keys(event.keys)
            self._refresh_linked_controls(event.keys)
        elif isinstance(event, ev.ResultsChanged):
            self.refresh_keys(event.keys)
            self._refresh_linked_controls(event.keys)
        elif isinstance(event, ev.FlagsChanged):
            self.refresh_keys(event.keys)
        elif isinstance(event, ev.FormatsComputed):
            if event.sheet_id == self.sheet_id:
                self.refresh_keys(event.keys)
        elif isinstance(event, ev.SpillChanged):
            if event.anchor[0] == self.sheet_id:
                self.refresh_region(event.old_region)
                self.refresh_region(event.new_region)
