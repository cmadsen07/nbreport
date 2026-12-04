"""Conversion of ImageValue (PNG / SVG bytes) to Qt images, with caching."""

from __future__ import annotations

import weakref
from collections import OrderedDict
from typing import Optional

from PySide6.QtCore import QByteArray, QSize, Qt
from PySide6.QtGui import QImage, QPainter

from pyshared.kernel.values import ImageValue

_cache: "OrderedDict[int, tuple]" = OrderedDict()
_MAX = 64


def to_qimage(value: ImageValue, size: Optional[QSize] = None, device_ratio: float = 2.0) -> Optional[QImage]:
    """QImage for *value*; SVG is rasterised at *size* (logical) × *device_ratio*."""
    key = id(value)
    hit = _cache.get(key)
    if hit is not None and hit[0]() is value and (value.format == "png" or hit[2] == (size, device_ratio)):
        _cache.move_to_end(key)
        return hit[1]
    if value.format == "png":
        image = QImage.fromData(value.data, "PNG")
        if image.isNull():
            return None
        image.setDevicePixelRatio(max(0.1, value.scale))
    elif value.format == "svg":
        try:
            from PySide6.QtSvg import QSvgRenderer
        except Exception:
            return None
        renderer = QSvgRenderer(QByteArray(value.data))
        if not renderer.isValid():
            return None
        logical = size or QSize(max(1, value.width), max(1, value.height))
        image = QImage(int(logical.width() * device_ratio), int(logical.height() * device_ratio), QImage.Format_ARGB32_Premultiplied)
        image.fill(Qt.white)
        painter = QPainter(image)
        renderer.render(painter)
        painter.end()
        image.setDevicePixelRatio(device_ratio)
    else:
        return None
    try:
        ref = weakref.ref(value)
    except TypeError:  # slots without __weakref__
        ref = (lambda v=value: v)
    _cache[key] = (ref, image, (size, device_ratio))
    if len(_cache) > _MAX:
        _cache.popitem(last=False)
    return image


def logical_size(image: QImage) -> QSize:
    ratio = image.devicePixelRatio() or 1.0
    return QSize(int(round(image.width() / ratio)), int(round(image.height() / ratio)))
