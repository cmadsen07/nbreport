"""Annotation layers and sketches: the vector model and the one renderer.

A layer is stored per picture in the bundle (``annotations/<asset-id>.json``)
and never changes the original picture::

    {"version": 1,
     "crop": [x, y, w, h] | null,                 # in picture pixels
     "shapes": [{"type": "arrow", "points": [[x, y], [x, y]], "color": "#e11d48", "width": 4}, ...]}

Shape types: ``arrow line rect ellipse pen`` (outline, ``fill`` optional for
rect/ellipse), ``text`` (``text``, ``size``), ``marker`` (numbered circle,
``n``), ``highlight`` (translucent box), ``blur`` (pixelated box, for
redaction in what is shown and exported; the original stays in the file).

A *sketch* is a blank picture (asset kind ``sketch``) with a layer: the same
editor, storage and renderer.

:func:`draw_shapes` paints with Qt for both the interactive editor and
:func:`composite` (what the document shows and the export writes), so they
always look the same.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
from typing import Any, Dict, List, Optional, Tuple

SHAPES = ("arrow", "line", "rect", "ellipse", "pen", "text", "marker", "highlight", "blur")
COLORS = ["#e11d48", "#f59e0b", "#16a34a", "#2563eb", "#7c3aed", "#111827", "#ffffff"]
MAX_SHAPES = 2000
MAX_POINTS = 20000


class LayerError(ValueError):
    """An annotation layer is malformed (bad coordinates, unknown shape) or a picture can't be read."""
    pass


def empty_layer() -> Dict[str, Any]:
    """A new annotation layer: no crop, no shapes."""
    return {"version": 1, "crop": None, "shapes": []}


def _num(v: Any) -> float:
    """A coordinate as float; LayerError for anything that isn't a finite number."""
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise LayerError("coordinates must be numbers")
    return float(v)


def normalize_layer(layer: Any) -> Dict[str, Any]:
    """Validate a layer (from a file or the editor) and return a clean copy."""
    if not isinstance(layer, dict):
        raise LayerError("an annotation layer is an object")
    shapes = layer.get("shapes") or []
    if not isinstance(shapes, list) or len(shapes) > MAX_SHAPES:
        raise LayerError("too many shapes")
    out = {"version": 1, "crop": None, "shapes": []}
    crop = layer.get("crop")
    if crop is not None:
        if not (isinstance(crop, list) and len(crop) == 4):
            raise LayerError("crop is [x, y, w, h]")
        x, y, w, h = (_num(v) for v in crop)
        if w >= 1 and h >= 1:
            out["crop"] = [round(x, 2), round(y, 2), round(w, 2), round(h, 2)]
    total = 0
    for s in shapes:
        if not isinstance(s, dict) or s.get("type") not in SHAPES:
            raise LayerError("unknown shape %r" % (s.get("type") if isinstance(s, dict) else s))
        pts = s.get("points") or []
        if not isinstance(pts, list) or not pts or len(pts) > MAX_POINTS:
            raise LayerError("a shape needs points")
        total += len(pts)
        if total > MAX_POINTS * 5:
            raise LayerError("too many points")
        clean = {"type": s["type"], "points": [[round(_num(p[0]), 2), round(_num(p[1]), 2)] for p in pts
                                               if isinstance(p, (list, tuple)) and len(p) == 2]}
        color = s.get("color") or COLORS[0]
        if not (isinstance(color, str) and len(color) == 7 and color.startswith("#")):
            raise LayerError("colors are #rrggbb")
        clean["color"] = color.lower()
        clean["width"] = max(1.0, min(40.0, _num(s.get("width", 4))))
        if s["type"] in ("rect", "ellipse"):
            clean["fill"] = bool(s.get("fill"))
        if s["type"] == "text":
            clean["text"] = str(s.get("text") or "")[:2000]
            clean["size"] = max(6.0, min(200.0, _num(s.get("size", 20))))
        if s["type"] == "marker":
            clean["n"] = int(s.get("n") or 1)
            clean["size"] = max(10.0, min(200.0, _num(s.get("size", 28))))
        out["shapes"].append(clean)
    return out


def layer_hash(layer: Optional[Dict[str, Any]]) -> str:
    """A short hash of a layer's content ("" for none); identifies a rendered version for caching."""
    if not layer:
        return ""
    return hashlib.sha1(json.dumps(layer, sort_keys=True).encode("utf-8")).hexdigest()[:10]


def is_empty(layer: Optional[Dict[str, Any]]) -> bool:
    """True if a layer draws nothing (no shapes, no crop)."""
    return not layer or (not layer.get("shapes") and not layer.get("crop"))


def next_marker(layer: Dict[str, Any]) -> int:
    """The number for the next numbered marker shape (one more than the highest)."""
    return max([s.get("n", 0) for s in layer.get("shapes") or [] if s.get("type") == "marker"] + [0]) + 1


# ----------------------------------------------------------------------- Qt rendering

def _app():
    """An application for painting (text needs fonts); created offscreen when none exists.

    A full QApplication, not a QGuiApplication: widgets made later in the same
    process (dialogs) need it, and a bare QGuiApplication cannot be replaced.
    """
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtWidgets import QApplication

    app = QGuiApplication.instance()
    if app is None:
        import os

        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        offscreen_fonts()
        app = QApplication([])
        _app.keep = app  # type: ignore[attr-defined]
    return app


def offscreen_fonts() -> None:
    """Qt's offscreen platform finds no fonts on Windows unless pointed at them (text would be boxes)."""
    import os
    import sys

    if sys.platform == "win32" and not os.environ.get("QT_QPA_FONTDIR"):
        fonts = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
        if os.path.isdir(fonts):
            os.environ["QT_QPA_FONTDIR"] = fonts


def draw_shapes(painter, shapes: List[Dict[str, Any]], source=None) -> None:
    """Paint *shapes* in picture coordinates on *painter* (the caller sets any scaling).

    *source* (a QImage of the picture) is needed for ``blur``.
    """
    from PySide6.QtCore import QPointF, QRectF, Qt
    from PySide6.QtGui import QBrush, QColor, QFont, QPainterPath, QPen, QPolygonF

    for s in shapes:
        t = s["type"]
        color = QColor(s.get("color") or COLORS[0])
        width = float(s.get("width", 4))
        pts = [QPointF(p[0], p[1]) for p in s["points"]]
        pen = QPen(color, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if t in ("rect", "ellipse", "highlight", "blur") and len(pts) >= 2:
            r = QRectF(pts[0], pts[-1]).normalized()
            if t == "highlight":
                c = QColor(color)
                c.setAlpha(90)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QBrush(c))
                painter.drawRect(r)
            elif t == "blur":
                _pixelate(painter, source, r)
            else:
                if s.get("fill"):
                    c = QColor(color)
                    c.setAlpha(60)
                    painter.setBrush(QBrush(c))
                (painter.drawRect if t == "rect" else painter.drawEllipse)(r)
        elif t in ("line", "arrow") and len(pts) >= 2:
            a, b = pts[0], pts[-1]
            painter.drawLine(a, b)
            if t == "arrow":
                ang = math.atan2(b.y() - a.y(), b.x() - a.x())
                head = max(12.0, width * 4)
                left = QPointF(b.x() - head * math.cos(ang - 0.42), b.y() - head * math.sin(ang - 0.42))
                right = QPointF(b.x() - head * math.cos(ang + 0.42), b.y() - head * math.sin(ang + 0.42))
                painter.setBrush(QBrush(color))
                painter.setPen(QPen(color, 1))
                painter.drawPolygon(QPolygonF([b, left, right]))
        elif t == "pen" and pts:
            path = QPainterPath(pts[0])
            if len(pts) == 1:
                path.lineTo(pts[0] + QPointF(0.1, 0.1))
            for k in range(1, len(pts)):
                # smooth: quadratic curves through the midpoints
                mid = (pts[k - 1] + pts[k]) / 2
                path.quadTo(pts[k - 1], mid)
            path.lineTo(pts[-1])
            painter.drawPath(path)
        elif t == "text" and pts:
            f = QFont()
            f.setPixelSize(int(s.get("size", 20)))
            f.setBold(True)
            painter.setFont(f)
            lines = str(s.get("text", "")).split("\n")
            fm = painter.fontMetrics()
            y = pts[0].y()
            for line in lines:
                # a halo keeps text readable on any background
                painter.setPen(QPen(QColor(255, 255, 255, 200), 3))
                path = QPainterPath()
                path.addText(QPointF(pts[0].x(), y + fm.ascent()), f, line)
                painter.strokePath(path, QPen(QColor(255, 255, 255, 220), max(2.0, f.pixelSize() / 6)))
                painter.fillPath(path, QBrush(color))
                y += fm.height()
        elif t == "marker" and pts:
            size = float(s.get("size", 28))
            r = QRectF(pts[0].x() - size / 2, pts[0].y() - size / 2, size, size)
            painter.setPen(QPen(QColor("white"), 2))
            painter.setBrush(QBrush(color))
            painter.drawEllipse(r)
            f = QFont()
            f.setPixelSize(int(size * 0.55))
            f.setBold(True)
            painter.setFont(f)
            painter.setPen(QPen(QColor("white")))
            painter.drawText(r, int(Qt.AlignmentFlag.AlignCenter), str(s.get("n", 1)))


def _pixelate(painter, source, rect) -> None:
    """Paint a pixelated copy of *rect* of the source picture (the blur shape, for redaction); grey if there is no
    source.
    """
    from PySide6.QtCore import QRect, QRectF, Qt

    if source is None:
        painter.fillRect(rect, Qt.GlobalColor.gray)
        return
    r = rect.toAlignedRect().intersected(source.rect())
    if r.isEmpty():
        return
    block = max(6, min(r.width(), r.height()) // 8)
    small = source.copy(r).scaled(max(1, r.width() // block), max(1, r.height() // block),
                                  Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    big = small.scaled(r.width(), r.height(), Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.FastTransformation)
    painter.drawImage(QRectF(r), big)


def load_image(data: bytes):
    """Picture bytes as a Qt image (ARGB32); LayerError if Qt can't read them."""
    from PySide6.QtGui import QImage

    _app()
    img = QImage()
    if not img.loadFromData(data):
        raise LayerError("the picture cannot be read")
    return img.convertToFormat(QImage.Format.Format_ARGB32)


def image_png(img) -> bytes:
    """A Qt image as PNG bytes."""
    from PySide6.QtCore import QBuffer, QIODevice

    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return bytes(buf.data())


def composite(data: bytes, layer: Optional[Dict[str, Any]]) -> bytes:
    """The picture as shown: annotations drawn, crop applied (PNG). The original is unchanged."""
    if is_empty(layer):
        return data
    from PySide6.QtGui import QPainter

    img = load_image(data)
    source = img.copy()
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    draw_shapes(p, layer.get("shapes") or [], source)
    p.end()
    crop = layer.get("crop")
    if crop:
        from PySide6.QtCore import QRect

        r = QRect(int(crop[0]), int(crop[1]), int(crop[2]), int(crop[3])).intersected(img.rect())
        if not r.isEmpty():
            img = img.copy(r)
    return image_png(img)


def blank_png(width: int = 900, height: int = 500, color: str = "#ffffff") -> bytes:
    """The canvas of a new sketch."""
    from PySide6.QtGui import QColor, QImage

    _app()
    img = QImage(max(50, width), max(50, height), QImage.Format.Format_ARGB32)
    img.fill(QColor(color))
    return image_png(img)


class Compositor:
    """Caches composited pictures for the open document: (asset id, layer hash) -> PNG."""

    def __init__(self):
        """An empty cache of rendered pictures."""
        self._cache: Dict[Tuple[str, str], bytes] = {}

    def picture(self, bundle, aid: str) -> Optional[Tuple[bytes, str]]:
        """(bytes, mime) of a bundle picture as shown: the original if it has no annotations, else the picture
        with its layer drawn on (cached per layer version, at most ~64 entries). None if the asset doesn't
        exist.
        """
        if aid not in bundle.assets:
            return None
        asset = bundle.assets.get(aid)
        layer = bundle.annotations.get(aid)
        if is_empty(layer):
            return asset.data, asset.mime
        key = (aid, layer_hash(layer))
        if key not in self._cache:
            if len(self._cache) > 64:
                self._cache.clear()
            try:
                self._cache[key] = composite(asset.data, layer)
            except LayerError:
                return asset.data, asset.mime
        return self._cache[key], "image/png"

    def version(self, bundle, aid: str) -> str:
        """The version key of a picture's annotations (changes when the layer changes)."""
        return layer_hash(bundle.annotations.get(aid))
