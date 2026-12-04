"""The annotation and sketch editor (one canvas for both)."""

from __future__ import annotations

import copy
import math
from typing import Any, Dict, List, Optional

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QAction, QColor, QImage, QKeySequence, QPainter, QPen
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QDialog, QDialogButtonBox, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QPushButton,
    QSpinBox, QToolButton, QVBoxLayout, QWidget,
)

from pyreport import pictures as P

TOOLS = [("select", "↖", "Select and move (Delete removes)"), ("arrow", "↗", "Arrow"), ("line", "╱", "Line"),
         ("rect", "▭", "Box"), ("ellipse", "◯", "Ellipse"), ("pen", "✎", "Pen (freehand)"),
         ("text", "T", "Text (click where it goes)"), ("marker", "①", "Numbered marker"),
         ("highlight", "█", "Highlight"), ("blur", "▓", "Blur (hide a region in what is shown and exported)"),
         ("crop", "✂", "Crop")]
GRID = 10


class Canvas(QWidget):
    changed = Signal()

    def __init__(self, image: QImage, layer: Dict[str, Any], sketch: bool = False, parent=None):
        super().__init__(parent)
        self.image = image
        self.layer = P.normalize_layer(layer or P.empty_layer())
        self.sketch = sketch
        self.tool = "pen" if sketch else "arrow"
        self.color = P.COLORS[5] if sketch else P.COLORS[0]
        self.width_px = 3.0 if sketch else 4.0
        self.fill = False
        self.text_size = 22.0
        self.snap = sketch
        self.selected: Optional[int] = None
        self._drag: Optional[Dict[str, Any]] = None
        self._undo: List[Dict[str, Any]] = []
        self._redo: List[Dict[str, Any]] = []
        self.ask_text = lambda current: QInputDialog.getMultiLineText(self, "Text", "Text:", current)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumSize(400, 300)

    # ------------------------------------------------------------ geometry
    def _fit(self):
        iw, ih = self.image.width(), self.image.height()
        s = min((self.width() - 20) / iw, (self.height() - 20) / ih, 4.0)
        s = max(s, 0.05)
        ox = (self.width() - iw * s) / 2
        oy = (self.height() - ih * s) / 2
        return s, ox, oy

    def to_image(self, pos) -> List[float]:
        s, ox, oy = self._fit()
        x = (pos.x() - ox) / s
        y = (pos.y() - oy) / s
        x = max(0.0, min(self.image.width(), x))
        y = max(0.0, min(self.image.height(), y))
        if self.snap:
            x, y = round(x / GRID) * GRID, round(y / GRID) * GRID
        return [round(x, 1), round(y, 1)]

    def sizeHint(self):  # noqa: N802
        return QSize(min(1000, self.image.width() + 20), min(700, self.image.height() + 20))

    # ------------------------------------------------------------ editing
    def _push(self) -> None:
        self._undo.append(copy.deepcopy(self.layer))
        self._redo.clear()
        if len(self._undo) > 200:
            self._undo.pop(0)

    def undo(self) -> None:
        if self._undo:
            self._redo.append(copy.deepcopy(self.layer))
            self.layer = self._undo.pop()
            self.selected = None
            self.update()
            self.changed.emit()

    def redo(self) -> None:
        if self._redo:
            self._undo.append(copy.deepcopy(self.layer))
            self.layer = self._redo.pop()
            self.selected = None
            self.update()
            self.changed.emit()

    def delete_selected(self) -> None:
        if self.selected is not None and self.selected < len(self.layer["shapes"]):
            self._push()
            del self.layer["shapes"][self.selected]
            self.selected = None
            self.update()
            self.changed.emit()

    def clear_crop(self) -> None:
        if self.layer.get("crop"):
            self._push()
            self.layer["crop"] = None
            self.update()
            self.changed.emit()

    def add_shape(self, shape: Dict[str, Any]) -> None:
        """Add a finished shape (also used by tests)."""
        self._push()
        self.layer["shapes"].append(P.normalize_layer({"shapes": [shape]})["shapes"][0])
        self.selected = len(self.layer["shapes"]) - 1
        self.update()
        self.changed.emit()

    def _bbox(self, s: Dict[str, Any]) -> QRectF:
        pts = s["points"]
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        if s["type"] == "text":
            lines = str(s.get("text", "")).split("\n")
            w = max(len(l) for l in lines) * s.get("size", 20) * 0.62
            h = len(lines) * s.get("size", 20) * 1.25
            return QRectF(xs[0], ys[0], w, h)
        if s["type"] == "marker":
            r = s.get("size", 28) / 2
            return QRectF(xs[0] - r, ys[0] - r, 2 * r, 2 * r)
        pad = s.get("width", 4) / 2 + 4
        return QRectF(min(xs) - pad, min(ys) - pad, max(xs) - min(xs) + 2 * pad, max(ys) - min(ys) + 2 * pad)

    def hit(self, p: List[float]) -> Optional[int]:
        for k in range(len(self.layer["shapes"]) - 1, -1, -1):
            if self._bbox(self.layer["shapes"][k]).contains(QPointF(p[0], p[1])):
                return k
        return None

    # ------------------------------------------------------------ mouse
    def mousePressEvent(self, e):  # noqa: N802
        if e.button() != Qt.MouseButton.LeftButton:
            return
        self.setFocus()
        p = self.to_image(e.position())
        t = self.tool
        if t == "select":
            k = self.hit(p)
            self.selected = k
            if k is not None:
                self._push()
                self._drag = {"kind": "move", "start": p, "orig": copy.deepcopy(self.layer["shapes"][k]["points"])}
            self.update()
            return
        if t == "text":
            text, ok = self.ask_text("")
            if ok and text.strip():
                self.add_shape({"type": "text", "points": [p], "text": text, "size": self.text_size, "color": self.color})
            return
        if t == "marker":
            self.add_shape({"type": "marker", "points": [p], "n": P.next_marker(self.layer), "color": self.color,
                            "size": max(20.0, self.width_px * 7)})
            return
        self._push()
        if t == "crop":
            self._drag = {"kind": "crop", "start": p, "end": p}
        else:
            shape = {"type": t, "points": [p] if t == "pen" else [p, p], "color": self.color, "width": self.width_px}
            if t in ("rect", "ellipse"):
                shape["fill"] = self.fill
            self.layer["shapes"].append(shape)
            self._drag = {"kind": "draw"}
        self.update()

    def mouseMoveEvent(self, e):  # noqa: N802
        if self._drag is None:
            return
        p = self.to_image(e.position())
        d = self._drag
        if d["kind"] == "move" and self.selected is not None:
            dx, dy = p[0] - d["start"][0], p[1] - d["start"][1]
            self.layer["shapes"][self.selected]["points"] = [[q[0] + dx, q[1] + dy] for q in d["orig"]]
        elif d["kind"] == "crop":
            d["end"] = p
        elif d["kind"] == "draw":
            s = self.layer["shapes"][-1]
            if s["type"] == "pen":
                last = s["points"][-1]
                if math.hypot(p[0] - last[0], p[1] - last[1]) >= 2:
                    s["points"].append(p)
            else:
                s["points"][-1] = p
        self.update()

    def mouseReleaseEvent(self, e):  # noqa: N802
        if self._drag is not None:
            self.mouseMoveEvent(e)  # the shape ends where the button is released
        d, self._drag = self._drag, None
        if d is None:
            return
        if d["kind"] == "crop":
            (x0, y0), (x1, y1) = d["start"], d["end"]
            if abs(x1 - x0) >= 5 and abs(y1 - y0) >= 5:
                self.layer["crop"] = [min(x0, x1), min(y0, y1), abs(x1 - x0), abs(y1 - y0)]
            else:
                self._undo.pop()
        elif d["kind"] == "draw":
            s = self.layer["shapes"][-1]
            pts = s["points"]
            if s["type"] != "pen" and math.hypot(pts[-1][0] - pts[0][0], pts[-1][1] - pts[0][1]) < 3:
                self.layer["shapes"].pop()  # a click, not a shape
                self._undo.pop()
            else:
                self.layer = P.normalize_layer(self.layer)
                self.selected = len(self.layer["shapes"]) - 1
        self.update()
        self.changed.emit()

    def mouseDoubleClickEvent(self, e):  # noqa: N802
        if self.tool != "select":
            return
        k = self.hit(self.to_image(e.position()))
        if k is not None and self.layer["shapes"][k]["type"] == "text":
            text, ok = self.ask_text(self.layer["shapes"][k].get("text", ""))
            if ok:
                self._push()
                self.layer["shapes"][k]["text"] = text
                self.update()
                self.changed.emit()

    def keyPressEvent(self, e):  # noqa: N802
        if e.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.delete_selected()
        elif e.matches(QKeySequence.StandardKey.Undo):
            self.undo()
        elif e.matches(QKeySequence.StandardKey.Redo):
            self.redo()
        elif e.key() == Qt.Key.Key_Escape:
            self.selected = None
            self.update()
        else:
            super().keyPressEvent(e)

    # ------------------------------------------------------------ painting
    def paintEvent(self, e):  # noqa: N802
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#e5e7eb"))
        s, ox, oy = self._fit()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.translate(ox, oy)
        p.scale(s, s)
        p.drawImage(0, 0, self.image)
        if self.snap:
            p.setPen(QPen(QColor(0, 0, 0, 25), 0))
            for x in range(0, self.image.width() + 1, GRID * 5):
                p.drawLine(x, 0, x, self.image.height())
            for y in range(0, self.image.height() + 1, GRID * 5):
                p.drawLine(0, y, self.image.width(), y)
        P.draw_shapes(p, self.layer["shapes"], self.image)
        crop = self.layer.get("crop")
        if self._drag and self._drag.get("kind") == "crop":
            (x0, y0), (x1, y1) = self._drag["start"], self._drag["end"]
            crop = [min(x0, x1), min(y0, y1), abs(x1 - x0), abs(y1 - y0)]
        if crop:
            r = QRectF(*crop)
            shade = QColor(0, 0, 0, 110)
            W, H = self.image.width(), self.image.height()
            for part in (QRectF(0, 0, W, r.top()), QRectF(0, r.bottom(), W, H - r.bottom()),
                         QRectF(0, r.top(), r.left(), r.height()), QRectF(r.right(), r.top(), W - r.right(), r.height())):
                p.fillRect(part, shade)
            p.setPen(QPen(QColor("white"), 1 / s, Qt.PenStyle.DashLine))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(r)
        if self.selected is not None and self.selected < len(self.layer["shapes"]):
            p.setPen(QPen(QColor("#2563eb"), 1.5 / s, Qt.PenStyle.DashLine))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(self._bbox(self.layer["shapes"][self.selected]))
        p.end()


class AnnotateDialog(QDialog):
    """Annotate a picture, or draw a sketch.  ``result_layer`` (and for sketches ``canvas_size``) after OK."""

    def __init__(self, picture: bytes, layer: Optional[Dict[str, Any]], sketch: bool = False, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Sketch" if sketch else "Annotate picture")
        self.sketch = sketch
        self.picture = picture
        img = P.load_image(picture)
        self.canvas = Canvas(img, layer or P.empty_layer(), sketch)
        self.result_layer: Optional[Dict[str, Any]] = None
        self.canvas_size = (img.width(), img.height())

        bar = QHBoxLayout()
        self.tools = QButtonGroup(self)
        self.tools.setExclusive(True)
        for name, glyph, tip in TOOLS:
            if sketch and name in ("blur", "crop"):
                continue
            b = QToolButton()
            b.setText(glyph)
            b.setToolTip(tip)
            b.setCheckable(True)
            b.setFixedSize(32, 30)
            b.setChecked(name == self.canvas.tool)
            b.clicked.connect(lambda checked=False, n=name: self._tool(n))
            self.tools.addButton(b)
            b.setObjectName("tool_" + name)
            bar.addWidget(b)
        bar.addSpacing(10)
        for c in P.COLORS:
            b = QToolButton()
            b.setFixedSize(22, 22)
            b.setStyleSheet("background:%s; border:1px solid #9ca3af; border-radius:3px" % c)
            b.setToolTip(c)
            b.clicked.connect(lambda checked=False, col=c: self._color(col))
            bar.addWidget(b)
        bar.addSpacing(10)
        bar.addWidget(QLabel("Width:"))
        self.width_box = QSpinBox()
        self.width_box.setRange(1, 40)
        self.width_box.setValue(int(self.canvas.width_px))
        self.width_box.valueChanged.connect(lambda v: setattr(self.canvas, "width_px", float(v)))
        bar.addWidget(self.width_box)
        self.fill_box = QCheckBox("Fill")
        self.fill_box.toggled.connect(lambda v: setattr(self.canvas, "fill", v))
        bar.addWidget(self.fill_box)
        self.snap_box = QCheckBox("Snap to grid")
        self.snap_box.setChecked(self.canvas.snap)
        self.snap_box.toggled.connect(self._snap)
        bar.addWidget(self.snap_box)
        bar.addStretch(1)
        undo = QPushButton("Undo")
        undo.clicked.connect(self.canvas.undo)
        redo = QPushButton("Redo")
        redo.clicked.connect(self.canvas.redo)
        bar.addWidget(undo)
        bar.addWidget(redo)
        if not sketch:
            uncrop = QPushButton("Remove crop")
            uncrop.clicked.connect(self.canvas.clear_crop)
            bar.addWidget(uncrop)

        bottom = QHBoxLayout()
        if sketch:
            bottom.addWidget(QLabel("Canvas:"))
            self.cw = QSpinBox()
            self.cw.setRange(100, 4000)
            self.cw.setValue(img.width())
            self.ch = QSpinBox()
            self.ch.setRange(100, 4000)
            self.ch.setValue(img.height())
            resize = QPushButton("Resize")
            resize.clicked.connect(self._resize)
            for w in (self.cw, QLabel("×"), self.ch, resize):
                bottom.addWidget(w)
        else:
            note = QLabel("The original picture is kept; annotations are drawn on what the document shows and exports.")
            note.setStyleSheet("color:#6b7280")
            bottom.addWidget(note)
        bottom.addStretch(1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        bottom.addWidget(buttons)

        lay = QVBoxLayout(self)
        lay.addLayout(bar)
        lay.addWidget(self.canvas, 1)
        lay.addLayout(bottom)
        self.resize(1100, 760)

    def _tool(self, name: str) -> None:
        self.canvas.tool = name
        self.canvas.selected = None if name != "select" else self.canvas.selected
        self.canvas.update()

    def _color(self, col: str) -> None:
        self.canvas.color = col
        k = self.canvas.selected
        if k is not None and k < len(self.canvas.layer["shapes"]):
            self.canvas._push()
            self.canvas.layer["shapes"][k]["color"] = col
            self.canvas.update()

    def _snap(self, on: bool) -> None:
        self.canvas.snap = on
        self.canvas.update()

    def _resize(self) -> None:
        w, h = self.cw.value(), self.ch.value()
        self.picture = P.blank_png(w, h)
        self.canvas.image = P.load_image(self.picture)
        self.canvas_size = (w, h)
        self.canvas.update()

    def _accept(self) -> None:
        self.result_layer = P.normalize_layer(self.canvas.layer)
        self.accept()
