"""Local LaTeX rendering (Matplotlib MathText) for PySheet cells and PyReport math.

No TeX installation or network access is needed.  MathText supports a large
subset of TeX math (fractions, sub/superscripts, Greek, operators, accents,
``\\mathrm``/``\\mathbf``/``\\sqrt`` ...), not arbitrary LaTeX documents.
Input without ``$`` is treated as one formula; input containing ``$`` is
rendered as text with inline math (``Gain $G_0$ at $f_c$``).
"""

from __future__ import annotations

import io
from collections import OrderedDict
from typing import Optional, Tuple

from PySide6.QtGui import QImage

_CACHE: "OrderedDict[tuple, Tuple[Optional[QImage], Optional[str]]]" = OrderedDict()
_CACHE_MAX = 500


def mathtext_source(source: str) -> str:
    text = (source or "").strip()
    if not text:
        return ""
    if "$" not in text:
        text = "$" + text.replace("\n", " ") + "$"
    return text


def render_latex(source: str, point_size: float = 11.0, color: str = "#000000",
                 device_ratio: float = 2.0) -> Tuple[Optional[QImage], Optional[str]]:
    """Return (image, error).  The image's devicePixelRatio is *device_ratio*."""
    text = mathtext_source(source)
    if not text:
        return None, None
    key = (text, round(point_size, 1), color, device_ratio)
    hit = _CACHE.get(key)
    if hit is not None:
        _CACHE.move_to_end(key)
        return hit
    try:
        from matplotlib.font_manager import FontProperties
        from matplotlib.mathtext import math_to_image
    except Exception:
        result = (None, "LaTeX rendering needs matplotlib")
    else:
        buf = io.BytesIO()
        try:
            math_to_image(text, buf, prop=FontProperties(size=point_size), dpi=72 * device_ratio * 96 / 72,
                          format="png", color=color)
            image = QImage.fromData(buf.getvalue(), "PNG")
            if image.isNull():
                result = (None, "LaTeX rendering produced no image")
            else:
                image.setDevicePixelRatio(device_ratio)
                result = (image, None)
        except Exception as exc:  # pyparsing / mathtext errors
            message = str(exc).strip().splitlines()
            result = (None, "LaTeX error: " + (message[-1] if message else type(exc).__name__))
    _CACHE[key] = result
    if len(_CACHE) > _CACHE_MAX:
        _CACHE.popitem(last=False)
    return result


def logical_size(image: QImage) -> Tuple[int, int]:
    ratio = image.devicePixelRatio() or 1.0
    return int(round(image.width() / ratio)), int(round(image.height() / ratio))
