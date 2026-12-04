"""Spreadsheet grid widgets: view, cell delegate and in-cell editor."""

from __future__ import annotations

from typing import Dict, List, Optional, Tuple

from PySide6.QtCore import QEvent, QItemSelection, QItemSelectionModel, QModelIndex, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPalette, QPen, QPixmap, QPolygon
from PySide6.QtWidgets import (
    QApplication,
    QStyle,
    QStyleOptionButton,
    QStyleOptionComboBox,
    QAbstractItemDelegate,
    QAbstractItemView,
    QHeaderView,
    QPlainTextEdit,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTableView,
)

from PySide6.QtCore import QPoint, QPointF, QRectF

from pysheet.core.cell import CalcState, CellType
from pysheet.core.worksheet import DEFAULT_COL_WIDTH, DEFAULT_ROW_HEIGHT

from pysheet.core.controls import snap_slider
from pysheet.core.formatting import compact

from .images import to_qimage
from .spreadsheet_model import ControlRole, SheetModel

SLIDER_TEXT_WIDTH = 52
_SELECTED_OR_FOCUS = QStyle.State_Selected | QStyle.State_HasFocus


def slider_text_width(rect: QRect) -> int:
    return int(min(SLIDER_TEXT_WIDTH, rect.width() * 0.35))


def slider_track(rect: QRect) -> QRect:
    return QRect(rect.left() + 4, rect.top(), max(20, rect.width() - slider_text_width(rect) - 8), rect.height())


def slider_value_at(control: dict, rect: QRect, x: float):
    track = slider_track(rect)
    frac = (x - (track.left() + 7)) / max(1, track.width() - 14)
    frac = min(1.0, max(0.0, frac))
    return snap_slider(control, control["min"] + frac * (control["max"] - control["min"]))

Region = Tuple[int, int, int, int]

_PEN_WIDTH = {"thin": 1, "dashed": 1, "dotted": 1, "medium": 2, "double": 3, "thick": 3}
_PEN_STYLE = {"dashed": Qt.DashLine, "dotted": Qt.DotLine}


class CellEditor(QPlainTextEdit):
    """In-cell editor: Enter commits, Alt/Shift+Enter inserts a newline."""

    finished = Signal(str)  # direction: down | up | right | left | none | cancel

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFrameShape(QPlainTextEdit.NoFrame)
        self.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setTabChangesFocus(False)
        self.setStyleSheet("QPlainTextEdit { border: 2px solid #1a73e8; background: palette(base); }")
        self.textChanged.connect(self._grow)
        self.min_height = DEFAULT_ROW_HEIGHT

    def keyPressEvent(self, event):
        key = event.key()
        mods = event.modifiers()
        if key in (Qt.Key_Return, Qt.Key_Enter):
            if mods & Qt.ControlModifier:
                self.finished.emit("fill")  # Ctrl+Enter: enter into every selected cell
                return
            if mods & (Qt.AltModifier | Qt.ShiftModifier):
                self.insertPlainText("\n")
                return
            self.finished.emit("up" if mods & Qt.ShiftModifier else "down")
            return
        if key == Qt.Key_Tab:
            self.finished.emit("right")
            return
        if key == Qt.Key_Backtab:
            self.finished.emit("left")
            return
        if key == Qt.Key_Escape:
            self.finished.emit("cancel")
            return
        super().keyPressEvent(event)

    def _grow(self):
        lines = max(1, self.document().blockCount())
        fm = QFontMetrics(self.font())
        height = max(self.min_height, min(lines, 12) * fm.lineSpacing() + 10)
        if height != self.height():
            self.resize(max(self.width(), self._text_width() + 24), height)

    def _text_width(self) -> int:
        fm = QFontMetrics(self.font())
        return max((fm.horizontalAdvance(line) for line in self.toPlainText().splitlines() or [""]), default=0)


_REF_PRECEDERS = "=+-*/%(,[{:<>&|^~"


def expects_reference(editor, last_ref) -> bool:
    """Excel's rule for point mode: the text is a formula and the cursor sits
    where a reference can go (after an operator, bracket or comma), or right
    after a reference that was just inserted by clicking."""
    text = editor.toPlainText()
    always = getattr(editor, "point_always", False)
    if not always and not text.startswith("="):
        return False
    cursor = editor.textCursor()
    pos = cursor.selectionStart()
    if last_ref is not None and last_ref[0] is editor and not cursor.hasSelection() \
            and pos == last_ref[1] + last_ref[2] and text[last_ref[1]:pos] == last_ref[3]:
        return True
    before = text[:pos].rstrip(" \t")
    return bool(before) and before[-1] in _REF_PRECEDERS


def reference_text(wb, edit_sheet_id, sheet_id, r1, c1, r2, c2) -> str:
    from pysheet.kernel.addressing import format_range, quote_sheet_name

    if r1 > r2:
        r1, r2 = r2, r1
    if c1 > c2:
        c1, c2 = c2, c1
    body = format_range(r1, c1, r2, c2)
    if sheet_id != edit_sheet_id:
        body = "%s!%s" % (quote_sheet_name(wb.sheet(sheet_id).name), body)
    return ('cell("%s")' if (r1, c1) == (r2, c2) else 'cells("%s")') % body


class CellDelegate(QStyledItemDelegate):
    def __init__(self, view: "SheetView"):
        super().__init__(view)
        self.view = view
        self.replace_on_edit = False

    # -------------------------------------------------------------- paint
    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex):
        # Hot path: one Python call per cell instead of a dozen model.data() round trips.
        model = self.view.model()
        info = model.paint_info(index.row(), index.column())
        state = option.state
        if info is None:
            if state & _SELECTED_OR_FOCUS:
                self.view.style().drawControl(QStyle.CE_ItemViewItem, option, painter, self.view)
            return
        cell, style, text, font, fg, bg, align, ctl, latex, image, spilled = info
        opt = QStyleOptionViewItem(option)
        if text:
            opt.features |= QStyleOptionViewItem.HasDisplay
            opt.text = text.replace("\n", "\u2028") if "\n" in text else text
        opt.font = font
        opt.displayAlignment = align
        if bg is not None:
            opt.backgroundBrush = bg
        if fg is not None:
            opt.palette.setColor(QPalette.Text, fg)
            opt.palette.setColor(QPalette.HighlightedText, fg)
        self.view.style().drawControl(QStyle.CE_ItemViewItem, opt, painter, self.view)
        if latex is not None:
            self._paint_image(painter, option, style, latex, margin=3)
        if image is not None:
            qimg = to_qimage(image)
            if qimg is not None:
                self._paint_image(painter, option, style, qimg, margin=2, fit=True)
        if ctl is not None:
            painter.save()
            try:
                self._paint_control(painter, option, index, ctl[0], ctl[1])
            finally:
                painter.restore()
        rect = option.rect
        painter.save()
        if style.border_top or style.border_bottom or style.border_left or style.border_right:
            for side in ("top", "bottom", "left", "right"):
                spec = getattr(style, "border_" + side)
                if not spec:
                    continue
                kind, _, color = spec.partition(" ")
                pen = QPen(QColor(color or "#000000"))
                pen.setWidth(_PEN_WIDTH.get(kind, 1))
                pen.setStyle(_PEN_STYLE.get(kind, Qt.SolidLine))
                painter.setPen(pen)
                if side == "top":
                    painter.drawLine(rect.topLeft(), rect.topRight())
                elif side == "bottom":
                    painter.drawLine(rect.bottomLeft(), rect.bottomRight())
                elif side == "left":
                    painter.drawLine(rect.topLeft(), rect.bottomLeft())
                else:
                    painter.drawLine(rect.topRight(), rect.bottomRight())
        if cell is not None and cell.flags and "comment" in cell.flags:
            self._corner(painter, rect, QColor("#d93025"), size=9)  # comment marker (as in Excel)
        if cell is not None and cell.kind is CellType.FORMULA:
            if cell.error is not None:
                self._corner(painter, rect, QColor("#d32f2f"), top_left=True)
            elif cell.state is CalcState.RUNNING:
                self._corner(painter, rect, QColor("#1a73e8"))
            elif cell.state is CalcState.PENDING:
                self._corner(painter, rect, QColor("#f9a825"))
            elif cell.state is CalcState.CACHED:
                self._corner(painter, rect, QColor("#9e9e9e"))
            if cell.flags and cell.flags.get("parallel"):
                painter.setPen(QPen(QColor("#00897b")))
                painter.drawText(rect.adjusted(2, 0, 0, 0), Qt.AlignLeft | Qt.AlignTop, "∥")
        elif spilled:
            pen = QPen(QColor(26, 115, 232, 90))
            painter.setPen(pen)
            painter.drawRect(rect.adjusted(0, 0, -1, -1))
        painter.restore()

    @staticmethod
    def _paint_image(painter: QPainter, option, style, image, margin: int = 2, fit: bool = False) -> None:
        ratio = image.devicePixelRatio() or 1.0
        w, h = image.width() / ratio, image.height() / ratio
        rect = option.rect.adjusted(margin, 1, -margin, -1)
        if fit:
            scale = min(rect.width() / max(w, 1), rect.height() / max(h, 1))
        else:
            zoom = getattr(getattr(option, "widget", None), "zoom", 1.0) or 1.0
            scale = min(zoom, rect.width() / max(w, 1), rect.height() / max(h, 1))
        tw, th = w * scale, h * scale
        align = getattr(style, "h_align", None)
        if align == "center":
            x = rect.left() + (rect.width() - tw) / 2
        elif align == "right":
            x = rect.right() - tw
        else:
            x = rect.left()
        v = getattr(style, "v_align", None)
        if v == "top":
            y = rect.top()
        elif v == "bottom":
            y = rect.bottom() - th
        else:
            y = rect.top() + (rect.height() - th) / 2
        painter.save()
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
        painter.drawImage(QRectF(x, y, tw, th), image)
        painter.restore()

    def _paint_control(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex, ctl: dict, value) -> None:
        style = QApplication.style()
        widget = self.view
        rect = option.rect.adjusted(2, 2, -2, -2)
        state = QStyle.State_Enabled
        key = (index.row(), index.column())
        t = ctl["type"]
        if t == "button":
            opt = QStyleOptionButton()
            opt.rect = rect
            opt.text = ctl.get("label") or "Button"
            pressed = self.view.pressed_control == key
            opt.state = state | (QStyle.State_Sunken if pressed else QStyle.State_Raised)
            opt.palette = option.palette
            if not (ctl.get("callback") or ctl.get("code")):
                opt.state &= ~QStyle.State_Enabled
                opt.palette.setCurrentColorGroup(QPalette.Disabled)
            opt.fontMetrics = option.fontMetrics
            style.drawControl(QStyle.CE_PushButton, opt, painter, widget)
        elif t == "checkbox":
            opt = QStyleOptionButton()
            opt.rect = rect
            opt.text = ctl.get("label") or ""
            opt.state = state | (QStyle.State_On if value else QStyle.State_Off)
            opt.fontMetrics = option.fontMetrics
            style.drawControl(QStyle.CE_CheckBox, opt, painter, widget)
        elif t == "dropdown":
            opt = QStyleOptionComboBox()
            opt.rect = rect
            opt.currentText = "" if value is None else compact(value)
            opt.state = state
            opt.editable = False
            opt.frame = True
            opt.fontMetrics = option.fontMetrics
            style.drawComplexControl(QStyle.CC_ComboBox, opt, painter, widget)
            style.drawControl(QStyle.CE_ComboBoxLabel, opt, painter, widget)
        elif t == "slider":
            drag = self.view.slider_drag
            if drag is not None and drag[0] == key:
                value = drag[1]
            lo, hi = float(ctl["min"]), float(ctl["max"])
            try:
                v = float(value)
            except (TypeError, ValueError):
                v = lo
            frac = (min(max(v, lo), hi) - lo) / (hi - lo)
            # Drawn by hand: identical on every platform style.
            track = slider_track(option.rect)
            cy = option.rect.center().y() + 0.5
            x0, x1 = track.left() + 7.0, track.right() - 7.0
            hx = x0 + frac * (x1 - x0)
            painter.setRenderHint(QPainter.Antialiasing, True)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor("#c9ced6"))
            painter.drawRoundedRect(QRectF(x0, cy - 2, x1 - x0, 4), 2, 2)
            painter.setBrush(QColor("#1a73e8"))
            painter.drawRoundedRect(QRectF(x0, cy - 2, max(0.0, hx - x0), 4), 2, 2)
            radius = min(7.0, max(4.0, option.rect.height() / 2 - 3))
            painter.setPen(QPen(QColor("#1a73e8"), 1.5))
            painter.setBrush(QColor("#ffffff") if drag is None or drag[0] != key else QColor("#d2e3fc"))
            painter.drawEllipse(QPointF(hx, cy), radius, radius)
            tw = slider_text_width(option.rect)
            text_rect = QRect(option.rect.right() - tw, option.rect.top(), tw - 4, option.rect.height())
            painter.setPen(option.palette.text().color())
            painter.drawText(text_rect, Qt.AlignRight | Qt.AlignVCenter, "" if value is None else compact(value))

    @staticmethod
    def _corner(painter: QPainter, rect: QRect, color: QColor, top_left: bool = False, size: int = 6):
        if top_left:
            pts = [rect.topLeft(), rect.topLeft() + QPoint(size, 0), rect.topLeft() + QPoint(0, size)]
        else:
            tr = rect.topRight()
            pts = [tr, tr - QPoint(size, 0), tr + QPoint(0, size)]
        painter.setPen(Qt.NoPen)
        painter.setBrush(color)
        painter.drawPolygon(QPolygon(pts))

    # ------------------------------------------------------------- editor
    def createEditor(self, parent, option, index):
        editor = CellEditor(parent)
        editor.setFont(option.font)
        editor.finished.connect(lambda direction, e=editor: self._finish(e, direction))
        editor.textChanged.connect(lambda e=editor: self.view.show_references(e))
        self.editor = editor
        editor.destroyed.connect(lambda *_: setattr(self, "editor", None) if self.editor is editor else None)
        return editor

    def active_editor(self):
        ed = getattr(self, "editor", None)
        try:
            return ed if ed is not None and ed.isVisible() else None
        except RuntimeError:  # already deleted by Qt
            return None

    def eventFilter(self, editor, event):
        # Clicking a cell while typing a formula inserts a reference instead of
        # committing: postpone the usual commit-on-focus-loss until we know
        # whether the click turned into "pointing".
        if event.type() == QEvent.FocusOut and isinstance(editor, CellEditor) and expects_reference(editor, self.view._last_ref):
            QTimer.singleShot(0, lambda e=editor: self._focus_lost(e))
            return False
        return super().eventFilter(editor, event)

    def _focus_lost(self, editor) -> None:
        if self.active_editor() is not editor or editor.hasFocus() or self.view._pointing is not None:
            return
        self.commitData.emit(editor)
        self.closeEditor.emit(editor, QAbstractItemDelegate.NoHint)

    def setEditorData(self, editor: CellEditor, index):
        # Qt calls this again whenever the model reports a change to the cell
        # being edited (e.g. a calculation result arriving): that must never
        # replace what the user is typing.  Load the text only once.
        if getattr(editor, "_loaded", False):
            return
        editor._loaded = True
        editor.setPlainText(index.data(Qt.EditRole) or "")
        cursor = editor.textCursor()
        if self.replace_on_edit:
            cursor.select(cursor.SelectionType.Document)
        else:
            cursor.movePosition(cursor.MoveOperation.End)
        editor.setTextCursor(cursor)
        self.replace_on_edit = False

    def setModelData(self, editor: CellEditor, model, index):
        model.setData(index, editor.toPlainText(), Qt.EditRole)

    def updateEditorGeometry(self, editor: CellEditor, option, index):
        rect = QRect(option.rect)
        editor.min_height = rect.height()
        lines = max(1, (index.data(Qt.EditRole) or "").count("\n") + 1)
        fm = QFontMetrics(editor.font())
        rect.setHeight(max(rect.height(), min(lines, 12) * fm.lineSpacing() + 10))
        rect.setWidth(max(rect.width(), min(600, editor._text_width() + 24)))
        editor.setGeometry(rect)

    def _finish(self, editor: CellEditor, direction: str):
        if direction == "fill":
            text = editor.toPlainText()
            self.closeEditor.emit(editor, QAbstractItemDelegate.NoHint)
            self.view.setFocus()
            self.view.fillSelectionRequested.emit(text)
            return
        if direction != "cancel":
            self.commitData.emit(editor)
        self.closeEditor.emit(editor, QAbstractItemDelegate.NoHint)
        if direction not in ("cancel", "none"):
            self.view.move_cursor(direction)
        self.view.setFocus()


class SheetView(QTableView):
    regionsChanged = Signal()
    resizeCommitted = Signal(str, object)  # axis, {index: size}
    clearRequested = Signal(bool)  # formats?
    # row, col, action ('press' | 'toggle' | 'dropdown' | 'set' | 'step'), payload
    controlActivated = Signal(int, int, str, object)
    fillRequested = Signal(object, object)          # source region, target region (fill handle)
    moveRequested = Signal(object, int, int, bool)  # source region, destination row/col, copy?
    fillSelectionRequested = Signal(str)            # Ctrl+Enter text
    cutCancelled = Signal()
    zoomChanged = Signal(float)

    def __init__(self, parent=None):
        super().__init__(parent)
        # Focus on click is handled in mousePressEvent: Qt's automatic click
        # focus would close an open cell editor before the press arrives.
        self.setFocusPolicy(Qt.TabFocus)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setSelectionBehavior(QAbstractItemView.SelectItems)
        self.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed | QAbstractItemView.AnyKeyPressed)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setWordWrap(False)
        self.setCornerButtonEnabled(True)
        self.delegate = CellDelegate(self)
        self.setItemDelegate(self.delegate)
        hh = self.horizontalHeader()
        vh = self.verticalHeader()
        hh.setDefaultSectionSize(DEFAULT_COL_WIDTH)
        vh.setDefaultSectionSize(DEFAULT_ROW_HEIGHT)
        vh.setSectionResizeMode(QHeaderView.Interactive)
        hh.setHighlightSections(True)
        vh.setHighlightSections(True)
        self.setStyleSheet("QTableView { gridline-color: #e0e0e0; selection-background-color: rgba(26,115,232,60);"
                           " selection-color: palette(text); }")
        self._applying_sizes = False
        self.pressed_control: Optional[Tuple[int, int]] = None
        # Point mode: clicking cells while editing a formula inserts cell("B1") / cells("B1:C5").
        self.ref_provider = None          # callable -> (editor, edited sheet id) or None
        self._pointing: Optional[dict] = None
        self._last_ref = None             # (editor, start, length, text)
        self._point_time = 0.0
        self.ref_region: Optional[Tuple[int, int, int, int]] = None
        self.slider_drag: Optional[tuple] = None  # ((row, col), preview value, control)
        # Dragging the selection: {"kind": "move" | "fill", "source": region, ...}
        self._drag_op: Optional[dict] = None
        # Coloured outlines for the references of the formula being edited.
        self.ref_highlights: List[Tuple[Tuple[int, int, int, int], QColor]] = []
        self.cut_region: Optional[Tuple[str, Region]] = None  # (sheet id, region) waiting to be pasted
        self.viewport().setMouseTracking(True)
        self.zoom = 1.0
        self._base_header_font = QFont(hh.font())
        self._pending_sizes = {"col": {}, "row": {}}
        self._size_timer = QTimer(self)
        self._size_timer.setSingleShot(True)
        self._size_timer.setInterval(350)
        self._size_timer.timeout.connect(self._commit_sizes)
        hh.sectionResized.connect(lambda i, old, new: self._section_resized("col", i, new))
        vh.sectionResized.connect(lambda i, old, new: self._section_resized("row", i, new))
        self.verticalScrollBar().valueChanged.connect(self._maybe_grow)
        self.horizontalScrollBar().valueChanged.connect(self._maybe_grow)
        # Background pictures (core.backgrounds): painted under the cells.
        self.editing_background: Optional[int] = None   # index hidden while the edit frame shows it
        self._bg_pixmaps: Dict[tuple, tuple] = {}

    def sheet_model(self) -> Optional[SheetModel]:
        return self.model()

    # -------------------------------------------------------------- zoom
    ZOOM_MIN, ZOOM_MAX = 0.5, 3.0

    def px(self, size: int) -> int:
        """Stored size (100 %) -> pixels at the current zoom."""
        return max(1, int(round(size * self.zoom)))

    def set_zoom(self, zoom: float) -> None:
        zoom = round(min(self.ZOOM_MAX, max(self.ZOOM_MIN, zoom)), 2)
        if abs(zoom - 1.0) < 0.03:
            zoom = 1.0
        if zoom == self.zoom:
            return
        self.zoom = zoom
        model = self.sheet_model()
        if model is not None:
            model.set_zoom(zoom)
        font = QFont(self._base_header_font)
        if self._base_header_font.pointSizeF() > 0:
            font.setPointSizeF(self._base_header_font.pointSizeF() * zoom)
        self.horizontalHeader().setFont(font)
        self.verticalHeader().setFont(font)
        self._applying_sizes = True
        try:
            self.horizontalHeader().setDefaultSectionSize(self.px(DEFAULT_COL_WIDTH))
            self.verticalHeader().setDefaultSectionSize(self.px(DEFAULT_ROW_HEIGHT))
        finally:
            self._applying_sizes = False
        self.apply_layout()
        self.viewport().update()
        self.zoomChanged.emit(zoom)

    def wheelEvent(self, event):
        if event.modifiers() & Qt.ControlModifier:
            steps = event.angleDelta().y() / 120.0
            if steps:
                self.set_zoom(self.zoom * (1.1 ** steps))
            event.accept()
            return
        super().wheelEvent(event)

    # ------------------------------------------------------------ layout
    def apply_layout(self) -> None:
        model = self.sheet_model()
        if model is None:
            return
        sheet = model.sheet
        self._applying_sizes = True
        try:
            self.clearSpans()
            for (r1, c1, r2, c2) in sheet.merges:
                model.ensure_size(r2 + 1, c2 + 1)
                self.setSpan(r1, c1, r2 - r1 + 1, c2 - c1 + 1)
            hh = self.horizontalHeader()
            vh = self.verticalHeader()
            default_row = self.px(DEFAULT_ROW_HEIGHT)
            for i in range(min(model.columnCount(), 2000)):
                want = self.px(sheet.col_widths.get(i, DEFAULT_COL_WIDTH))
                if hh.sectionSize(i) != want:
                    hh.resizeSection(i, want)
            for i in list(sheet.row_heights) + [i for i in range(min(model.rowCount(), 5000)) if vh.sectionSize(i) != default_row]:
                want = self.px(sheet.row_heights.get(i, DEFAULT_ROW_HEIGHT))
                if i < model.rowCount() and vh.sectionSize(i) != want:
                    vh.resizeSection(i, want)
        finally:
            self._applying_sizes = False

    def _section_resized(self, axis: str, index: int, size: int) -> None:
        if self._applying_sizes:
            return
        self._pending_sizes[axis][index] = max(1, int(round(size / self.zoom)))
        self._size_timer.start()

    def _commit_sizes(self) -> None:
        for axis in ("col", "row"):
            sizes = self._pending_sizes[axis]
            if sizes:
                self._pending_sizes[axis] = {}
                self.resizeCommitted.emit(axis, dict(sizes))

    def _maybe_grow(self, *_):
        model = self.sheet_model()
        if model is None:
            return
        vs = self.verticalScrollBar()
        if vs.maximum() and vs.value() > vs.maximum() * 0.9:
            model.grow_rows()
        hs = self.horizontalScrollBar()
        if hs.maximum() and hs.value() > hs.maximum() * 0.9:
            model.grow_cols()

    # --------------------------------------------------------- selection
    def selected_regions(self) -> List[Region]:
        sel = self.selectionModel()
        if sel is None:
            return []
        regions = [(rng.top(), rng.left(), rng.bottom(), rng.right()) for rng in sel.selection()]
        if not regions:
            cur = self.currentIndex()
            if cur.isValid():
                regions = [(cur.row(), cur.column(), cur.row(), cur.column())]
        return regions

    def bounding_region(self) -> Optional[Region]:
        regions = self.selected_regions()
        if not regions:
            return None
        return (min(r[0] for r in regions), min(r[1] for r in regions), max(r[2] for r in regions), max(r[3] for r in regions))

    def select_region(self, region: Region, current: Optional[Tuple[int, int]] = None) -> None:
        model = self.sheet_model()
        r1, c1, r2, c2 = region
        model.ensure_size(r2 + 50, c2 + 5)
        sel = QItemSelection(model.index(r1, c1), model.index(r2, c2))
        cr, cc = current or (r1, c1)
        self.selectionModel().setCurrentIndex(model.index(cr, cc), QItemSelectionModel.NoUpdate)
        self.selectionModel().select(sel, QItemSelectionModel.ClearAndSelect)
        self.scrollTo(model.index(cr, cc))

    def go_to(self, row: int, col: int, extend: bool = False) -> None:
        model = self.sheet_model()
        model.ensure_size(row + 50, col + 5)
        idx = model.index(row, col)
        flags = QItemSelectionModel.ClearAndSelect
        if extend:
            anchor = getattr(self, "_anchor", None) or (self.currentIndex().row(), self.currentIndex().column())
            self.selectionModel().setCurrentIndex(idx, QItemSelectionModel.NoUpdate)
            sel = QItemSelection(model.index(min(anchor[0], row), min(anchor[1], col)), model.index(max(anchor[0], row), max(anchor[1], col)))
            self.selectionModel().select(sel, QItemSelectionModel.ClearAndSelect)
            self._anchor = anchor
        else:
            self._anchor = None
            self.selectionModel().setCurrentIndex(idx, flags)
        self.scrollTo(idx)

    def move_cursor(self, direction: str) -> None:
        cur = self.currentIndex()
        if not cur.isValid():
            return
        r, c = cur.row(), cur.column()
        model = self.sheet_model()
        merge = model.sheet.merge_at(r, c)
        if direction == "down":
            r = (merge[2] if merge else r) + 1
        elif direction == "up":
            r = max(0, (merge[0] if merge else r) - 1)
        elif direction == "right":
            c = (merge[3] if merge else c) + 1
        elif direction == "left":
            c = max(0, (merge[1] if merge else c) - 1)
        self.go_to(r, c)

    def _data_edge(self, r: int, c: int, dr: int, dc: int) -> Tuple[int, int]:
        """Ctrl+Arrow semantics: jump to the edge of the current data block."""
        model = self.sheet_model()
        sheet = model.sheet

        def filled(rr, cc):
            return sheet.display_value(rr, cc)[0] or (sheet.get(rr, cc) is not None and not sheet.get(rr, cc).is_blank)

        max_r = max(model.rowCount() - 1, 0)
        max_c = max(model.columnCount() - 1, 0)
        nr, nc = r + dr, c + dc
        if not (0 <= nr <= max_r and 0 <= nc <= max_c):
            return r, c
        if filled(r, c) and filled(nr, nc):
            while 0 <= nr + dr <= max_r and 0 <= nc + dc <= max_c and filled(nr + dr, nc + dc):
                nr += dr
                nc += dc
            return nr, nc
        # jump to next filled cell or the sheet edge
        rows, cols = sheet.used_extent()
        limit_r = max(rows, 0) if dr > 0 else 0
        limit_c = max(cols, 0) if dc > 0 else 0
        while 0 <= nr <= max_r and 0 <= nc <= max_c:
            if filled(nr, nc):
                return nr, nc
            if (dr > 0 and nr >= limit_r) or (dc > 0 and nc >= limit_c) or (dr < 0 and nr <= 0) or (dc < 0 and nc <= 0):
                break
            nr += dr
            nc += dc
        nr = min(max(nr, 0), max_r)
        nc = min(max(nc, 0), max_c)
        return nr, nc

    # -------------------------------------------------------------- keys
    def edit(self, index, trigger=QAbstractItemView.AllEditTriggers, event=None):
        if trigger == QAbstractItemView.AnyKeyPressed:
            self.delegate.replace_on_edit = True
        result = super().edit(index, trigger, event)
        if not result:
            self.delegate.replace_on_edit = False
        return result

    def keyPressEvent(self, event):
        key = event.key()
        mods = event.modifiers()
        cur = self.currentIndex()
        if self.state() == QAbstractItemView.EditingState:
            return super().keyPressEvent(event)
        if key == Qt.Key_Escape and self.cut_region is not None:
            self.cutCancelled.emit()
            return
        ctl = cur.data(ControlRole) if cur.isValid() else None
        if ctl is not None and not mods & (Qt.ControlModifier | Qt.AltModifier):
            t = ctl[0]["type"]
            if key == Qt.Key_Space or (key in (Qt.Key_Return, Qt.Key_Enter) and t == "button"):
                action = {"button": "press", "checkbox": "toggle", "dropdown": "dropdown"}.get(t)
                if action:
                    self.controlActivated.emit(cur.row(), cur.column(), action, self.visualRect(cur))
                    return
            if t == "slider" and key in (Qt.Key_Plus, Qt.Key_Minus, Qt.Key_PageUp, Qt.Key_PageDown):
                n = 1 if key in (Qt.Key_Plus, Qt.Key_PageUp) else -1
                self.controlActivated.emit(cur.row(), cur.column(), "step", n * (10 if key in (Qt.Key_PageUp, Qt.Key_PageDown) else 1))
                return
        if key in (Qt.Key_Return, Qt.Key_Enter) and not mods & Qt.ControlModifier:
            self.move_cursor("up" if mods & Qt.ShiftModifier else "down")
            return
        if key == Qt.Key_Tab:
            self.move_cursor("right")
            return
        if key == Qt.Key_Backtab:
            self.move_cursor("left")
            return
        if key == Qt.Key_Backspace and cur.isValid():
            self.clearRequested.emit(False)
            self.edit(cur)
            return
        arrows = {Qt.Key_Up: (-1, 0), Qt.Key_Down: (1, 0), Qt.Key_Left: (0, -1), Qt.Key_Right: (0, 1)}
        if key in arrows and mods & Qt.ControlModifier and cur.isValid():
            dr, dc = arrows[key]
            r, c = self._data_edge(cur.row(), cur.column(), dr, dc)
            self.go_to(r, c, extend=bool(mods & Qt.ShiftModifier))
            return
        if key == Qt.Key_Home and mods & Qt.ControlModifier:
            self.go_to(0, 0, extend=bool(mods & Qt.ShiftModifier))
            return
        if key == Qt.Key_End and mods & Qt.ControlModifier:
            rows, cols = self.sheet_model().sheet.used_extent()
            self.go_to(max(rows - 1, 0), max(cols - 1, 0), extend=bool(mods & Qt.ShiftModifier))
            return
        if key == Qt.Key_Home and cur.isValid():
            self.go_to(cur.row(), 0, extend=bool(mods & Qt.ShiftModifier))
            return
        super().keyPressEvent(event)

    # ------------------------------------------------------------ mouse
    def _control_at(self, pos):
        idx = self.indexAt(pos)
        if not idx.isValid():
            return idx, None
        return idx, idx.data(ControlRole)

    # ------------------------------------------------------ point mode
    def point_recent(self) -> bool:
        import time

        return time.monotonic() - self._point_time < 0.5

    def _point_target(self):
        target = None
        ed = self.delegate.active_editor()
        if ed is not None:
            target = (ed, self.sheet_model().sheet_id)
        elif self.ref_provider is not None:
            target = self.ref_provider()
        if target is None or not expects_reference(target[0], self._last_ref):
            return None
        return target

    def _point_write(self, row: int, col: int) -> None:
        p = self._pointing
        editor = p["editor"]
        model = self.sheet_model()
        r1, c1 = p["anchor"]
        text = reference_text(model.wb, p["sheet_id"], model.sheet_id, r1, c1, row, col)
        cursor = editor.textCursor()
        cursor.setPosition(p["start"])
        cursor.setPosition(p["start"] + p["length"], cursor.MoveMode.KeepAnchor)
        cursor.insertText(text)
        editor.setTextCursor(cursor)
        p["length"] = len(text)
        p["text"] = text
        self.ref_region = (min(r1, row), min(c1, col), max(r1, row), max(c1, col))
        self.viewport().update()

    def _point_start(self, target, idx) -> None:
        editor, sheet_id = target
        cursor = editor.textCursor()
        last = self._last_ref
        if last is not None and last[0] is editor and not cursor.hasSelection() and cursor.position() == last[1] + last[2] \
                and editor.toPlainText()[last[1]:last[1] + last[2]] == last[3]:
            start, length = last[1], last[2]      # clicking again replaces the reference just inserted
        else:
            start, length = cursor.selectionStart(), cursor.selectionEnd() - cursor.selectionStart()
        self._pointing = {"editor": editor, "sheet_id": sheet_id, "anchor": (idx.row(), idx.column()),
                          "start": start, "length": length, "text": ""}
        self._point_write(idx.row(), idx.column())

    def _point_finish(self) -> None:
        import time

        p = self._pointing
        self._pointing = None
        self._point_time = time.monotonic()
        self._last_ref = (p["editor"], p["start"], p["length"], p["text"])
        p["editor"].setFocus()
        QTimer.singleShot(1500, self._clear_ref_region)

    def _clear_ref_region(self) -> None:
        if self._pointing is None and self.ref_region is not None:
            self.ref_region = None
            self.viewport().update()

    # ------------------------------------------------- selection handles
    HANDLE = 7  # fill handle square (px)

    def _single_region(self) -> Optional[Region]:
        if self.state() == QAbstractItemView.EditingState or self.model() is None:
            return None
        regions = self.selected_regions()
        return regions[0] if len(regions) == 1 else None

    def _region_rect(self, region: Region) -> QRect:
        model = self.model()
        r1, c1, r2, c2 = region
        return self.visualRect(model.index(r1, c1)).united(self.visualRect(model.index(r2, c2)))

    def _hit_selection(self, pos) -> Optional[str]:
        """'fill' on the fill handle, 'move' on the selection outline."""
        region = self._single_region()
        if region is None:
            return None
        rect = self._region_rect(region)
        if rect.isEmpty():
            return None
        br = rect.bottomRight()
        h = self.HANDLE
        if QRect(br.x() - h // 2 - 1, br.y() - h // 2 - 1, h + 2, h + 2).contains(pos):
            return "fill"
        outer = rect.adjusted(-3, -3, 3, 3)
        inner = rect.adjusted(3, 3, -3, -3)
        if outer.contains(pos) and not inner.contains(pos):
            return "move"
        return None

    def _cell_at(self, pos) -> Optional[Tuple[int, int]]:
        model = self.model()
        idx = self.indexAt(pos)
        if idx.isValid():
            return idx.row(), idx.column()
        if model is None:
            return None
        r = self.rowAt(min(max(pos.y(), 0), self.viewport().height() - 1))
        c = self.columnAt(min(max(pos.x(), 0), self.viewport().width() - 1))
        r = r if r >= 0 else model.rowCount() - 1
        c = c if c >= 0 else model.columnCount() - 1
        return (r, c) if r >= 0 and c >= 0 else None

    def _update_drag(self, pos) -> None:
        op = self._drag_op
        cell = self._cell_at(pos)
        if cell is None:
            return
        r, c = cell
        r1, c1, r2, c2 = op["source"]
        if op["kind"] == "move":
            gr, gc = op["grab"]
            nr, nc = max(0, r - gr), max(0, c - gc)
            op["target"] = (nr, nc, nr + r2 - r1, nc + c2 - c1)
        else:
            # extend along the axis the pointer left the block furthest
            down = r - r2 if r > r2 else (r - r1 if r < r1 else 0)
            right = c - c2 if c > c2 else (c - c1 if c < c1 else 0)
            if abs(down) >= abs(right) and down:
                op["target"] = (min(r1, r), c1, max(r2, r), c2)
            elif right:
                op["target"] = (r1, min(c1, c), r2, max(c2, c))
            else:
                op["target"] = op["source"]
        self.viewport().update()

    def _finish_drag(self, event) -> None:
        op = self._drag_op
        self._drag_op = None
        self.viewport().update()
        target = op.get("target") or op["source"]
        if op["kind"] == "move":
            if target == op["source"]:
                cell = self._cell_at(event.position().toPoint())
                if cell is not None:   # a click on the outline selects the cell
                    self.go_to(*cell)
                return
            self.moveRequested.emit(op["source"], target[0], target[1], bool(event.modifiers() & Qt.ControlModifier))
            self.select_region(target, (target[0], target[1]))
        elif target != op["source"]:
            self.fillRequested.emit(op["source"], target)
            self.select_region(target, (target[0], target[1]))

    # --------------------------------------------------- reference colours
    REF_COLORS = ("#1a73e8", "#d93025", "#188038", "#a142f4", "#e8710a", "#12b5cb", "#c5221f", "#9334e6")

    def show_references(self, editor, sheet_name: Optional[str] = None) -> None:
        """Outline the cells referenced by *editor*'s text and colour the
        reference literals in the editor to match (cleared when it closes)."""
        from PySide6.QtGui import QTextCharFormat, QTextCursor
        from PySide6.QtWidgets import QTextEdit

        from pysheet.core.refs import find_references

        model = self.sheet_model()
        if model is None or editor is None:
            return
        text = editor.toPlainText()
        context = sheet_name or model.sheet.name
        colors: Dict[str, QColor] = {}
        highlights = []
        selections = []
        for lit in find_references(text):
            name = lit.ref.sheet or lit.chained_sheet or context
            norm = (name.lower(), lit.ref.bounds())
            color = colors.get(norm)
            if color is None:
                color = QColor(self.REF_COLORS[len(colors) % len(self.REF_COLORS)])
                colors[norm] = color
            if name.lower() == model.sheet.name.lower():
                highlights.append((lit.ref.bounds(), color))
            sel = QTextEdit.ExtraSelection()
            fmt = QTextCharFormat()
            fmt.setForeground(color)
            fmt.setFontWeight(700)
            sel.format = fmt
            cursor = QTextCursor(editor.document())
            cursor.setPosition(lit.start)
            cursor.setPosition(lit.end, QTextCursor.KeepAnchor)
            sel.cursor = cursor
            selections.append(sel)
        editor.setExtraSelections(selections)
        if highlights != self.ref_highlights:
            self.ref_highlights = highlights
            self.viewport().update()

    def clear_references(self, editor=None) -> None:
        if editor is not None:
            try:
                editor.setExtraSelections([])
            except RuntimeError:
                pass
        if self.ref_highlights:
            self.ref_highlights = []
            self.viewport().update()

    def selectionChanged(self, selected, deselected):
        super().selectionChanged(selected, deselected)
        self.viewport().update()  # selection outline and fill handle

    def closeEditor(self, editor, hint):
        self.clear_references()
        super().closeEditor(editor, hint)

    # --------------------------------------------------- background pictures
    def backgrounds(self) -> list:
        model = self.model()
        return list(model.sheet.backgrounds) if model is not None else []

    def background_rect(self, pic) -> QRect:
        """Where picture *pic* is in viewport coordinates (at the current zoom)."""
        def start(header, i):
            n = header.count()
            pos = header.sectionPosition(i) if i < n else header.length() + (i - n) * header.defaultSectionSize()
            return pos - header.offset()

        z = self.zoom
        x = start(self.horizontalHeader(), pic.col) + pic.dx * z
        y = start(self.verticalHeader(), pic.row) + pic.dy * z
        return QRect(int(round(x)), int(round(y)), max(1, int(round(pic.width * z))), max(1, int(round(pic.height * z))))

    def background_at(self, pos) -> Optional[int]:
        """Index of the topmost background picture under viewport point *pos*."""
        pics = self.backgrounds()
        for i in range(len(pics) - 1, -1, -1):
            if self.background_rect(pics[i]).contains(pos):
                return i
        return None

    def background_pixmap(self, pic, size) -> Optional[QPixmap]:
        """The picture scaled to *size* (cached; scaling on every repaint is slow)."""
        ratio = self.devicePixelRatioF() or 1.0
        key = (id(pic.image), size.width(), size.height(), ratio)
        hit = self._bg_pixmaps.get(key)
        if hit is not None and hit[0] is pic.image:
            return hit[1]
        image = to_qimage(pic.image, size)
        if image is None:
            return None
        pix = QPixmap.fromImage(image.scaled(max(1, int(size.width() * ratio)), max(1, int(size.height() * ratio)),
                                             Qt.IgnoreAspectRatio, Qt.SmoothTransformation))
        pix.setDevicePixelRatio(ratio)
        if len(self._bg_pixmaps) > 24:
            self._bg_pixmaps.clear()
        self._bg_pixmaps[key] = (pic.image, pix)
        return pix

    def backgrounds_changed(self) -> None:
        """The sheet's pictures changed: grow the grid under them and repaint."""
        model = self.model()
        if model is None:
            return
        sheet = model.sheet
        for pic in sheet.backgrounds:
            rows, height = pic.row, 0
            while height < pic.dy + pic.height and rows < pic.row + 100000:
                height += sheet.row_heights.get(rows, DEFAULT_ROW_HEIGHT)
                rows += 1
            cols, width = pic.col, 0
            while width < pic.dx + pic.width and cols < pic.col + 16384:
                width += sheet.col_widths.get(cols, DEFAULT_COL_WIDTH)
                cols += 1
            model.ensure_size(rows + 1, cols + 1)
        self.viewport().update()

    def _paint_backgrounds(self, painter: QPainter, area: QRect) -> None:
        for i, pic in enumerate(self.backgrounds()):
            if i == self.editing_background:
                continue
            rect = self.background_rect(pic)
            if not rect.intersects(area):
                continue
            pix = self.background_pixmap(pic, rect.size())
            if pix is None:
                painter.setPen(QPen(QColor("#9e9e9e"), 1, Qt.DashLine))
                painter.drawRect(rect.adjusted(0, 0, -1, -1))
                continue
            painter.setOpacity(pic.opacity)
            painter.drawPixmap(rect.topLeft(), pix)
            painter.setOpacity(1.0)

    def paintEvent(self, event):
        model = self.model()
        if model is not None and model.sheet.backgrounds:
            painter = QPainter(self.viewport())
            try:
                self._paint_backgrounds(painter, event.rect())
            finally:
                painter.end()
        super().paintEvent(event)
        if model is None:
            return
        painter = QPainter(self.viewport())
        for region, color in self.ref_highlights:
            rect = self._region_rect(region)
            fill = QColor(color)
            fill.setAlpha(28)
            painter.setPen(QPen(color, 2))
            painter.setBrush(fill)
            painter.drawRect(rect.adjusted(1, 1, -2, -2))
        if self.ref_region is not None:
            rect = self._region_rect(self.ref_region)
            painter.setPen(QPen(QColor("#e8710a"), 2, Qt.DashLine))
            painter.setBrush(QColor(232, 113, 10, 30))
            painter.drawRect(rect.adjusted(1, 1, -2, -2))
        region = self._single_region()
        if region is not None:
            rect = self._region_rect(region)
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor("#1a73e8"), 2))
            painter.drawRect(rect.adjusted(0, 0, -1, -1))
            br = rect.bottomRight()
            h = self.HANDLE
            painter.setPen(QPen(QColor("white"), 1))
            painter.setBrush(QColor("#1a73e8"))
            painter.drawRect(QRect(br.x() - h // 2, br.y() - h // 2, h, h))
        if self.cut_region is not None and self.cut_region[0] == model.sheet_id:
            rect = self._region_rect(self.cut_region[1])
            painter.setBrush(Qt.NoBrush)
            pen = QPen(QColor("#1a73e8"), 2, Qt.DashLine)
            pen.setDashPattern([4, 3])
            painter.setPen(pen)
            painter.drawRect(rect.adjusted(1, 1, -2, -2))
        if self._drag_op is not None and self._drag_op.get("target") is not None:
            rect = self._region_rect(self._drag_op["target"])
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor("#5f6368"), 2, Qt.DashLine))
            painter.drawRect(rect.adjusted(0, 0, -1, -1))
        painter.end()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            target = self._point_target()
            idx = self.indexAt(event.position().toPoint())
            if target is not None and idx.isValid():
                self._point_start(target, idx)
                event.accept()
                return
            if (idx.isValid() and idx == self.currentIndex() and self.state() == QAbstractItemView.EditingState
                    and not event.modifiers()):
                # A click on the cell being edited keeps editing (as in Excel);
                # without this Qt commits on some platforms and not on others.
                editor = self.indexWidget(idx)
                if editor is not None:
                    editor.setFocus(Qt.MouseFocusReason)
                event.accept()
                return
        if not self.hasFocus() and self.state() != QAbstractItemView.EditingState:
            self.setFocus(Qt.MouseFocusReason)  # a click on the grid always ends editing elsewhere
        if event.button() == Qt.LeftButton and not event.modifiers() & Qt.ShiftModifier:
            hit = self._hit_selection(event.position().toPoint())
            if hit is not None:
                region = self._single_region()
                cell = self._cell_at(event.position().toPoint()) or (region[0], region[1])
                grab = (min(max(cell[0], region[0]), region[2]) - region[0],
                        min(max(cell[1], region[1]), region[3]) - region[1])
                self._drag_op = {"kind": hit, "source": region, "grab": grab, "target": None}
                event.accept()
                return
        if event.button() == Qt.LeftButton and not event.modifiers():
            idx, ctl = self._control_at(event.position().toPoint())
            if ctl is not None:
                self.selectionModel().setCurrentIndex(idx, QItemSelectionModel.ClearAndSelect)
                t = ctl[0]["type"]
                rect = self.visualRect(idx)
                if t == "button":
                    self.pressed_control = (idx.row(), idx.column())
                elif t == "slider":
                    value = slider_value_at(ctl[0], rect, event.position().x())
                    self.slider_drag = ((idx.row(), idx.column()), value, ctl[0], rect)
                elif t == "dropdown":
                    self.controlActivated.emit(idx.row(), idx.column(), "dropdown", rect)
                elif t == "checkbox":
                    self.pressed_control = (idx.row(), idx.column())
                self.viewport().update(rect)
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._drag_op is not None:
            self._update_drag(event.position().toPoint())
            return
        if not event.buttons():
            hit = self._hit_selection(event.position().toPoint()) if self._pointing is None else None
            shape = {"fill": Qt.CrossCursor, "move": Qt.SizeAllCursor}.get(hit)
            if shape is None:
                self.viewport().unsetCursor()
            else:
                self.viewport().setCursor(shape)
        if self._pointing is not None:
            idx = self.indexAt(event.position().toPoint())
            if idx.isValid():
                self._point_write(idx.row(), idx.column())
            return
        if self.slider_drag is not None:
            key, _, ctl, rect = self.slider_drag
            self.slider_drag = (key, slider_value_at(ctl, rect, event.position().x()), ctl, rect)
            self.viewport().update(rect)
            return
        if self.pressed_control is not None:
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self._drag_op is not None:
            self._finish_drag(event)
            return
        if self._pointing is not None:
            self._point_finish()
            return
        if self.slider_drag is not None:
            key, value, ctl, rect = self.slider_drag
            self.slider_drag = None
            self.viewport().update(rect)
            self.controlActivated.emit(key[0], key[1], "set", value)
            return
        if self.pressed_control is not None:
            key = self.pressed_control
            self.pressed_control = None
            idx = self.indexAt(event.position().toPoint())
            self.viewport().update()
            if idx.isValid() and (idx.row(), idx.column()) == key:
                ctl = idx.data(ControlRole)
                if ctl is not None:
                    action = "press" if ctl[0]["type"] == "button" else "toggle"
                    self.controlActivated.emit(key[0], key[1], action, self.visualRect(idx))
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        if self._pointing is not None or self._point_target() is not None:
            self.mousePressEvent(event)
            return
        idx, ctl = self._control_at(event.position().toPoint())
        if ctl is not None:
            # A double click on a control is two activations, never an edit.
            self.mousePressEvent(event)
            return
        super().mouseDoubleClickEvent(event)

