"""Chart presentation: sheet overlays, interactive chart windows, charts panel,
insert-chart dialog."""

from __future__ import annotations

import math
from typing import Dict, List, Optional, Tuple

from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QGuiApplication, QImage, QPainter, QPen
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QSplitter,
    QToolButton,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from pysheet.core.cell import CalcState
from pysheet.core.charts import CHART_KINDS, chart_anchor, chart_of, comment_of, is_image, is_textbox, iter_charts
from pysheet.kernel.addressing import format_cell

from .images import to_qimage

HANDLE = 12


def draw_value(painter: QPainter, rect: QRect, cell, image: Optional[QImage], message_color="#c62828") -> None:
    """Paint a chart image (or its status) into *rect*."""
    painter.fillRect(rect, QColor("#ffffff"))
    if cell is not None and cell.error is not None:
        painter.setPen(QColor(message_color))
        painter.drawText(rect.adjusted(8, 8, -8, -8), Qt.AlignLeft | Qt.AlignTop | Qt.TextWordWrap,
                         "Chart error:\n" + (cell.error.get("message") or ""))
        return
    if image is None:
        painter.setPen(QColor("#9e9e9e"))
        text = "Chart not calculated yet – press Run" if cell is None or cell.state in (CalcState.PENDING, CalcState.CACHED) else \
            "The result is not a figure"
        painter.drawText(rect, Qt.AlignCenter | Qt.TextWordWrap, text)
        return
    painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
    painter.drawImage(QRectF(rect), image)


# ---------------------------------------------------------------------------
# Sheet overlay
# ---------------------------------------------------------------------------


class ChartItem(QWidget):
    """A chart floating over the grid, anchored to a cell."""

    def __init__(self, manager: "ChartOverlayManager", key):
        super().__init__(manager.view.viewport())
        self.manager = manager
        self.key = key
        self.selected = False
        self._drag: Optional[Tuple[str, QPoint, QRect]] = None
        self.setMouseTracking(True)
        self.setAttribute(Qt.WA_OpaquePaintEvent, True)
        self.setFocusPolicy(Qt.ClickFocus)

    # ------------------------------------------------------------ model
    @property
    def cell(self):
        return self.manager.window.controller.wb.cell(self.key)

    @property
    def chart(self) -> Optional[dict]:
        return chart_of(self.cell)

    def image(self) -> Optional[QImage]:
        cell = self.cell
        if cell is None or not is_image(cell.value):
            return None
        return to_qimage(cell.value, self.size())

    # ------------------------------------------------------------ paint
    def paintEvent(self, event):
        painter = QPainter(self)
        rect = self.rect()
        draw_value(painter, rect.adjusted(1, 1, -1, -1), self.cell, self.image())
        painter.setPen(QPen(QColor("#1a73e8"), 2) if self.selected else QPen(QColor("#c0c0c0"), 1))
        painter.setBrush(Qt.NoBrush)
        painter.drawRect(rect.adjusted(0, 0, -1, -1))
        cell = self.cell
        badge = None
        if cell is not None and cell.error is None:
            ch = self.chart or {}
            if cell.state is CalcState.PENDING:
                badge = ("stale – right-click ▸ Refresh" if ch.get("refresh") == "manual" else "updating…", "#b26a00")
            elif cell.state is CalcState.RUNNING:
                badge = ("calculating…", "#1565c0")
            elif cell.state is CalcState.CACHED:
                badge = ("cached", "#757575")
        if badge:
            painter.setFont(QFont(self.font().family(), 8))
            fm = painter.fontMetrics()
            w = fm.horizontalAdvance(badge[0]) + 10
            r = QRect(rect.right() - w - 4, 4, w, fm.height() + 4)
            painter.fillRect(r, QColor(255, 255, 255, 220))
            painter.setPen(QColor(badge[1]))
            painter.drawText(r, Qt.AlignCenter, badge[0])
        self.paint_comment_badge(painter)
        if self.selected:
            painter.fillRect(QRect(rect.right() - HANDLE + 2, rect.bottom() - HANDLE + 2, HANDLE - 3, HANDLE - 3), QColor("#1a73e8"))

    def paint_comment_badge(self, painter: QPainter, right: bool = False) -> None:
        """A small note marker in a top corner when there is a comment."""
        if not comment_of(self.cell):
            return
        x = self.width() - 20 if right else 4
        painter.save()
        painter.setPen(QPen(QColor("#b06000"), 1))
        painter.setBrush(QColor("#fdd663"))
        painter.drawRect(QRect(x, 4, 14, 12))
        painter.setPen(QColor("#5f3700"))
        for y in (7, 10, 13):
            painter.drawLine(x + 3, y, x + 11, y)
        painter.restore()

    def event(self, event):
        if event.type() == QEvent.ToolTip:
            note = comment_of(self.cell)
            if note:
                c = self.cell.flags["comment"]
                head = "Comment" + ((" \u2013 %s" % c["author"]) if c.get("author") else "")
                QToolTip.showText(event.globalPos(), "%s:\n%s" % (head, note), self)
            else:
                QToolTip.hideText()
                event.ignore()
            return True
        return super().event(event)

    # ------------------------------------------------------------ mouse
    def _in_handle(self, pos: QPoint) -> bool:
        return pos.x() >= self.width() - HANDLE and pos.y() >= self.height() - HANDLE

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton:
            return super().mousePressEvent(event)
        self.manager.select(self.key)
        pos = event.position().toPoint()
        self._drag = ("resize" if self._in_handle(pos) else "move", event.globalPosition().toPoint(), self.geometry())
        self.raise_()

    def mouseMoveEvent(self, event):
        pos = event.position().toPoint()
        self.setCursor(Qt.SizeFDiagCursor if self._in_handle(pos) and self.selected else Qt.ArrowCursor)
        if self._drag is None:
            return
        mode, start, geom = self._drag
        delta = event.globalPosition().toPoint() - start
        if mode == "move":
            self.move(geom.topLeft() + delta)
        else:
            self.resize(max(80, geom.width() + delta.x()), max(80, geom.height() + delta.y()))
        self.update()

    def mouseReleaseEvent(self, event):
        if self._drag is None:
            return
        mode, start, geom = self._drag
        self._drag = None
        # Apply the release position too: the last move event may be missing
        # or coalesced, and the drop point is what the user chose.
        delta = event.globalPosition().toPoint() - start
        if mode == "move":
            self.move(geom.topLeft() + delta)
        else:
            self.resize(max(80, geom.width() + delta.x()), max(80, geom.height() + delta.y()))
        if self.geometry() == geom:
            return
        ctl = self.manager.window.controller
        if mode == "move":
            idx = self.manager.view.indexAt(self.pos() + QPoint(2, 2))
            if not idx.isValid():
                self.manager.reposition()
                return
            self.manager.window._guard(lambda: ctl.set_chart_options(self.key, anchor=[idx.row(), idx.column()]))
        else:
            zoom = getattr(self.manager.view, "zoom", 1.0)
            self.manager.window._guard(lambda: ctl.set_chart_options(
                self.key, width=max(80, int(round(self.width() / zoom))), height=max(80, int(round(self.height() / zoom)))))
        self.manager.reposition()

    def mouseDoubleClickEvent(self, event):
        self.manager.window.open_chart_window(self.key)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Delete, Qt.Key_Backspace):
            self.manager.window.delete_chart(self.key)
            return
        if event.key() == Qt.Key_Escape:
            self.manager.select(None)
            self.manager.view.setFocus()
            return
        super().keyPressEvent(event)

    def contextMenuEvent(self, event):
        self.manager.select(self.key)
        self.manager.window.chart_menu(self.key, event.globalPos())


class ChartOverlayManager:
    """Keeps one ChartItem per sheet-placed chart of the visible sheet."""

    def __init__(self, window, view):
        self.window = window
        self.view = view
        self.items: Dict[tuple, ChartItem] = {}
        self.selected = None
        self._timer = QTimer()
        self._timer.setSingleShot(True)
        self._timer.setInterval(0)
        self._timer.timeout.connect(self.reposition)
        view.verticalScrollBar().valueChanged.connect(self.schedule)
        view.horizontalScrollBar().valueChanged.connect(self.schedule)
        view.horizontalHeader().sectionResized.connect(self.schedule)
        view.verticalHeader().sectionResized.connect(self.schedule)
        view.zoomChanged.connect(self.schedule)

    def schedule(self, *_):
        self._timer.start()

    def rebuild(self) -> None:
        wb = self.window.controller.wb
        sid = self.window.current_sheet_id
        wanted = {k for k, ch in iter_charts(wb, sid) if ch.get("placement") != "panel"} if sid else set()
        for key in list(self.items):
            if key not in wanted:
                item = self.items.pop(key)
                item.hide()   # at once: deleteLater waits for the event loop
                item.deleteLater()
        from .textbox import TextBoxItem

        for key in wanted:
            cls = TextBoxItem if is_textbox(wb.cell(key)) else ChartItem
            if key in self.items and type(self.items[key]) is not cls:
                self.items.pop(key).deleteLater()
            if key not in self.items:
                item = cls(self, key)
                self.items[key] = item
                item.show()
        if self.selected not in self.items:
            self.selected = None
        self.reposition()

    def reposition(self) -> None:
        model = self.view.model()
        if model is None:
            return
        for key, item in self.items.items():
            ch = item.chart
            if ch is None:
                continue
            r, c = chart_anchor(key, ch)
            model.ensure_size(r + 1, c + 1)
            rect = self.view.visualRect(model.index(r, c))
            if not rect.isValid():  # anchor scrolled out of view: compute from header positions
                x = self.view.horizontalHeader().sectionViewportPosition(c)
                y = self.view.verticalHeader().sectionViewportPosition(r)
                rect = QRect(x, y, 1, 1)
            if item._drag is None and getattr(item, "editor", None) is None:
                zoom = getattr(self.view, "zoom", 1.0)
                item.setGeometry(rect.left(), rect.top(), int(round(ch["width"] * zoom)), int(round(ch["height"] * zoom)))
            item.selected = key == self.selected
            item.update()

    def refresh_keys(self, keys) -> None:
        for key in keys:
            item = self.items.get(key)
            if item is not None:
                item.update()

    def select(self, key) -> None:
        self.selected = key
        for k, item in self.items.items():
            item.selected = k == key
            item.update()
        if key is not None:
            self.window.select_cell(key, focus_grid=False)


# ---------------------------------------------------------------------------
# Interactive chart window
# ---------------------------------------------------------------------------


def _to_data(ax: dict, px: float, py: float, sx: float, sy: float) -> Optional[Tuple[float, float]]:
    """Widget pixel -> data coordinates for one axes' metadata (scaled by sx, sy)."""
    l, t, r, b = ax["bbox"]
    l, r, t, b = l * sx, r * sx, t * sy, b * sy
    if not (l <= px <= r and t <= py <= b) or None in ax["xlim"] or None in ax["ylim"]:
        return None
    fx = (px - l) / max(1e-9, r - l)
    fy = (b - py) / max(1e-9, b - t)
    return _interp(ax["xlim"], fx, ax["xscale"]), _interp(ax["ylim"], fy, ax["yscale"])


def _interp(lim, f, scale):
    a, b = lim
    if scale == "log" and a > 0 and b > 0:
        return 10 ** (math.log10(a) + f * (math.log10(b) - math.log10(a)))
    return a + f * (b - a)


def _to_pixel(ax: dict, x: float, y: float, sx: float, sy: float) -> Optional[Tuple[float, float]]:
    l, t, r, b = ax["bbox"]
    l, r, t, b = l * sx, r * sx, t * sy, b * sy

    def frac(v, lim, scale):
        lo, hi = lim
        if scale == "log":
            if v is None or v <= 0 or lo <= 0 or hi <= 0:
                return None
            return (math.log10(v) - math.log10(lo)) / max(1e-12, (math.log10(hi) - math.log10(lo)))
        return (v - lo) / (hi - lo) if hi != lo else None

    if x is None or y is None:
        return None
    fx = frac(x, ax["xlim"], ax["xscale"])
    fy = frac(y, ax["ylim"], ax["yscale"])
    if fx is None or fy is None:
        return None
    return l + fx * (r - l), b - fy * (b - t)


def format_number(v: float, date: bool = False) -> str:
    if date:
        try:
            from matplotlib.dates import num2date

            return num2date(v).strftime("%Y-%m-%d %H:%M:%S")
        except Exception:
            pass
    if v == 0 or 1e-3 <= abs(v) < 1e6:
        return "%.6g" % v
    return "%.4e" % v


class ChartCanvas(QWidget):
    """Shows a chart image; cursor read-out, nearest-point tooltip, box zoom."""

    zoomRequested = Signal(int, list)  # axes index, [x0, x1, y0, y1]
    readout = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.value = None
        self.image: Optional[QImage] = None
        self.cell = None
        self.setMouseTracking(True)
        self.setMinimumSize(200, 150)
        self._band: Optional[Tuple[QPoint, QPoint]] = None

    def set_value(self, cell, value) -> None:
        self.cell = cell
        self.value = value if is_image(value) else None
        self.image = to_qimage(self.value, self.size()) if self.value is not None else None
        self.update()

    def image_rect(self) -> QRectF:
        """Where the image is drawn: centred, aspect ratio preserved."""
        if self.value is None or not self.value.width or not self.value.height:
            return QRectF(self.rect())
        s = min(self.width() / self.value.width, self.height() / self.value.height)
        w, h = self.value.width * s, self.value.height * s
        return QRectF((self.width() - w) / 2, (self.height() - h) / 2, w, h)

    def _scale(self) -> Tuple[float, float]:
        if self.value is None or not self.value.width:
            return 1.0, 1.0
        r = self.image_rect()
        return r.width() / self.value.width, r.height() / self.value.height

    def _local(self, x: float, y: float) -> Tuple[float, float]:
        r = self.image_rect()
        return x - r.left(), y - r.top()

    def axes(self) -> List[dict]:
        return (self.value.meta or {}).get("axes", []) if self.value is not None else []

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#ffffff"))
        r = self.image_rect()
        if self.image is not None and (self.cell is None or self.cell.error is None):
            painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
            painter.drawImage(r, self.image)
        else:
            draw_value(painter, self.rect(), self.cell, self.image)
        if self._band:
            painter.setPen(QPen(QColor("#1a73e8"), 1, Qt.DashLine))
            painter.setBrush(QColor(26, 115, 232, 40))
            painter.drawRect(QRect(self._band[0], self._band[1]).normalized())

    def _axes_at(self, pos: QPointF):
        sx, sy = self._scale()
        lx, ly = self._local(pos.x(), pos.y())
        for ax in self.axes():
            d = _to_data(ax, lx, ly, sx, sy)
            if d is not None:
                return ax, d
        return None, None

    def mouseMoveEvent(self, event):
        pos = event.position()
        if self._band is not None:
            self._band = (self._band[0], pos.toPoint())
            self.update()
            return
        ax, d = self._axes_at(pos)
        if ax is None:
            self.readout.emit("")
            QToolTip.hideText()
            return
        self.readout.emit("x = %s   y = %s" % (format_number(d[0], ax.get("xdate")), format_number(d[1])))
        hit = self.nearest_point(ax, *self._local(pos.x(), pos.y()))
        if hit is not None:
            label, x, y = hit
            QToolTip.showText(event.globalPosition().toPoint(),
                              "%s\nx = %s\ny = %s" % (label or "series", format_number(x, ax.get("xdate")), format_number(y)), self)
        else:
            QToolTip.hideText()

    def nearest_point(self, ax: dict, px: float, py: float, radius: float = 10.0):
        sx, sy = self._scale()
        best = None
        best_d = radius * radius
        for s in ax.get("series", []):
            for x, y in zip(s["x"], s["y"]):
                p = _to_pixel(ax, x, y, sx, sy)
                if p is None:
                    continue
                d = (p[0] - px) ** 2 + (p[1] - py) ** 2
                if d < best_d:
                    best_d = d
                    best = (s.get("label"), x, y)
        return best

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self.axes():
            p = event.position().toPoint()
            self._band = (p, p)

    def mouseReleaseEvent(self, event):
        if self._band is None:
            return
        a, b = self._band
        self._band = None
        self.update()
        if abs(a.x() - b.x()) < 6 or abs(a.y() - b.y()) < 6:
            return
        ax, d0 = self._axes_at(QPointF(a))
        if ax is None:
            return
        sx, sy = self._scale()
        l, t, r, bb = ax["bbox"]
        lx, ly = self._local(b.x(), b.y())
        bx = min(max(lx, l * sx), r * sx)
        by = min(max(ly, t * sy), bb * sy)
        d1 = _to_data(ax, bx, by, sx, sy)
        if d1 is None:
            return
        x0, x1 = sorted((d0[0], d1[0]))
        y0, y1 = sorted((d0[1], d1[1]))
        if ax["xlim"][0] > ax["xlim"][1]:
            x0, x1 = x1, x0
        if ax["ylim"][0] > ax["ylim"][1]:
            y0, y1 = y1, y0
        self.zoomRequested.emit(ax["index"], [x0, x1, y0, y1])


class ChartWindow(QWidget):
    """Separate window for one chart: re-renders at window size, zoom & read-out."""

    def __init__(self, window, key):
        super().__init__(window, Qt.Window)
        self.main = window
        self.key = key
        self.limits: Dict[int, list] = {}
        self.setAttribute(Qt.WA_DeleteOnClose)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        bar = QHBoxLayout()
        self.title = QLabel()
        self.title.setStyleSheet("font-weight: bold;")
        refresh = QToolButton()
        refresh.setText("⟳ Refresh")
        refresh.clicked.connect(lambda: self.main.controller.engine.refresh_chart(self.key))
        reset = QToolButton()
        reset.setText("Reset zoom")
        reset.clicked.connect(self.reset_zoom)
        copy = QToolButton()
        copy.setText("Copy")
        copy.clicked.connect(self.copy_image)
        save = QToolButton()
        save.setText("Save PNG…")
        save.clicked.connect(self.save_image)
        bar.addWidget(self.title, 1)
        for w in (refresh, reset, copy, save):
            bar.addWidget(w)
        layout.addLayout(bar)
        self.canvas = ChartCanvas()
        self.canvas.zoomRequested.connect(self.zoom)
        layout.addWidget(self.canvas, 1)
        self.status = QLabel("Drag a rectangle to zoom; hover for values.")
        self.status.setStyleSheet("color: #5f6368;")
        self.canvas.readout.connect(lambda t: self.status.setText(t or "Drag a rectangle to zoom; hover for values."))
        layout.addWidget(self.status)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(250)
        self._timer.timeout.connect(self.rerender)
        ch = chart_of(self.cell) or {}
        self.resize(max(640, ch.get("width", 480) + 40), max(480, ch.get("height", 320) + 90))
        self.refresh_from_model()

    @property
    def cell(self):
        return self.main.controller.wb.cell(self.key)

    def refresh_from_model(self) -> None:
        cell = self.cell
        if cell is None:
            self.close()
            return
        sheet = self.main.controller.wb.sheet(self.key[0])
        ch = chart_of(cell) or {}
        self.setWindowTitle("Chart %s!%s" % (sheet.name, format_cell(self.key[1], self.key[2])))
        self.title.setText(ch.get("title") or self.windowTitle())
        if self.canvas.value is None or self.canvas.cell is not cell:
            self.canvas.set_value(cell, cell.value)
        self._timer.start()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._timer.start()

    def rerender(self) -> None:
        size = self.canvas.size()
        ok = self.main.controller.engine.render_chart(
            self.key, max(80, size.width()), max(80, size.height()), limits=self.limits or None,
            store=False, callback=self._rendered)
        if not ok:
            self.canvas.set_value(self.cell, self.cell.value if self.cell is not None else None)

    def _rendered(self, image, error) -> None:
        if error:
            self.status.setText(error)
            return
        self.canvas.set_value(self.cell, image)

    def zoom(self, index: int, lim: list) -> None:
        self.limits[index] = lim
        self.rerender()

    def reset_zoom(self) -> None:
        self.limits = {}
        size = self.canvas.size()
        self.main.controller.engine.render_chart(self.key, size.width(), size.height(), reset=True,
                                                 store=False, callback=self._rendered)

    def copy_image(self) -> None:
        if self.canvas.image is not None:
            QGuiApplication.clipboard().setImage(self.canvas.image)

    def save_image(self) -> None:
        save_chart_png(self, self.canvas.value)


def save_chart_png(parent, value) -> None:
    if value is None:
        return
    ext = "svg" if value.format == "svg" else "png"
    path, _ = QFileDialog.getSaveFileName(parent, "Save chart image", "chart.%s" % ext, "%s (*.%s)" % (ext.upper(), ext))
    if path:
        try:
            with open(path, "wb") as fh:
                fh.write(value.data)
        except OSError as exc:
            QMessageBox.warning(parent, "Save image", str(exc))


# ---------------------------------------------------------------------------
# Charts panel (placement "panel" and overview of all charts)
# ---------------------------------------------------------------------------


class ChartsPanel(QWidget):
    def __init__(self, window, parent=None):
        super().__init__(parent)
        self.main = window
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        split = QSplitter(Qt.Vertical)
        self.list = QListWidget()
        self.list.currentItemChanged.connect(lambda *_: self._show_current())
        self.list.itemDoubleClicked.connect(lambda item: self.main.open_chart_window(item.data(Qt.UserRole)))
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._menu)
        self.canvas = ChartCanvas()
        split.addWidget(self.list)
        split.addWidget(self.canvas)
        split.setSizes([120, 300])
        layout.addWidget(split)

    def refresh(self) -> None:
        wb = self.main.controller.wb
        current = self.list.currentItem().data(Qt.UserRole) if self.list.currentItem() else None
        self.list.blockSignals(True)
        self.list.clear()
        for key, ch in iter_charts(wb):
            if is_textbox(wb.cell(key)):
                continue  # text boxes are not charts
            sheet = wb.sheet(key[0])
            label = "%s!%s  %s%s" % (sheet.name, format_cell(key[1], key[2]), ch.get("title") or "",
                                     "  [panel]" if ch.get("placement") == "panel" else "")
            item = QListWidgetItem(label)
            item.setData(Qt.UserRole, key)
            self.list.addItem(item)
            if key == current:
                self.list.setCurrentItem(item)
        if self.list.currentItem() is None and self.list.count():
            self.list.setCurrentRow(0)
        self.list.blockSignals(False)
        self._show_current()

    def refresh_keys(self, keys) -> None:
        item = self.list.currentItem()
        if item is not None and item.data(Qt.UserRole) in keys:
            self._show_current()

    def _show_current(self) -> None:
        item = self.list.currentItem()
        if item is None:
            self.canvas.set_value(None, None)
            return
        cell = self.main.controller.wb.cell(item.data(Qt.UserRole))
        self.canvas.set_value(cell, cell.value if cell is not None else None)

    def _menu(self, pos) -> None:
        item = self.list.itemAt(pos)
        if item is not None:
            self.main.chart_menu(item.data(Qt.UserRole), self.list.viewport().mapToGlobal(pos))


# ---------------------------------------------------------------------------
# Insert chart
# ---------------------------------------------------------------------------


class InsertChartDialog(QDialog):
    def __init__(self, region_label: str, header: bool, ncols: int, target: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Insert chart from %s" % region_label)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.kind = QComboBox()
        for k, label in CHART_KINDS:
            self.kind.addItem(label, k)
        self.title = QLineEdit()
        self.header = QCheckBox("First row contains series names")
        self.header.setChecked(header)
        self.x_first = QCheckBox("First column is the x axis")
        self.x_first.setChecked(ncols > 1)
        self.target = QLineEdit(target)
        self.target.setToolTip("Cell that holds the chart's Python code; the picture is placed there")
        form.addRow("Chart type:", self.kind)
        form.addRow("Title:", self.title)
        form.addRow("", self.header)
        form.addRow("", self.x_first)
        form.addRow("Chart cell:", self.target)
        layout.addLayout(form)
        note = QLabel("The chart is a formula cell with editable Matplotlib code; it updates when the data changes.")
        note.setWordWrap(True)
        note.setStyleSheet("color: #5f6368;")
        layout.addWidget(note)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
