"""Plot adapters: turn formula results into images.

Adapter levels (spec §4.8)
--------------------------
1. *Static*       – any object with ``_repr_png_`` / ``_repr_svg_`` (Jupyter
   convention, used by many libraries), PIL images.
2. *Interactive*  – Matplotlib figures/axes: besides the bitmap the adapter
   exports axes geometry, limits, scales and (down-sampled) line/scatter
   data, so the application can show cursor read-outs and nearest-point
   tooltips, and request re-rendering with zoomed axis limits — without
   re-running the user's code.

Rendering happens in the session process; the live figure object stays in
the session (formulas reading the cell get the real Figure), the
application receives an :class:`~pyshared.kernel.values.ImageValue`.
"""

from __future__ import annotations

import io
import math
import re
import struct
import sys
from typing import Any, Dict, List, Optional

from .values import ImageValue

DEFAULT_SCALE = 2.0
MAX_POINTS = 4000
CHART_DEFAULTS = {"width": 480, "height": 320, "refresh": "auto", "placement": "sheet"}


class ChartError(ValueError):
    pass


def normalize_chart(spec: Any) -> Dict[str, Any]:
    """Validate chart presentation options stored in a cell's flags."""
    if not isinstance(spec, dict):
        raise ChartError("chart options must be a dict")
    out: Dict[str, Any] = {}
    for key in ("width", "height"):
        v = spec.get(key, CHART_DEFAULTS[key])
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not 80 <= v <= 4000:
            raise ChartError("chart %s must be between 80 and 4000 pixels" % key)
        out[key] = int(v)
    refresh = spec.get("refresh", "auto")
    if refresh not in ("auto", "manual"):
        raise ChartError("refresh must be 'auto' or 'manual'")
    out["refresh"] = refresh
    placement = spec.get("placement", "sheet")
    if placement not in ("sheet", "panel"):
        raise ChartError("placement must be 'sheet' or 'panel'")
    out["placement"] = placement
    anchor = spec.get("anchor")
    if anchor is not None:
        if (not isinstance(anchor, (list, tuple)) or len(anchor) != 2
                or not all(isinstance(x, int) and not isinstance(x, bool) and 0 <= x < 1_048_576 for x in anchor)):
            raise ChartError("anchor must be [row, column]")
        out["anchor"] = [int(anchor[0]), int(anchor[1])]
    title = spec.get("title")
    if title:
        out["title"] = str(title)[:200]
    return out


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _root(obj: Any) -> str:
    return type(obj).__module__.partition(".")[0]


def _finite(x: Any) -> Optional[float]:
    try:
        f = float(x)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def png_size(data: bytes):
    if data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) >= 24:
        return struct.unpack(">II", data[16:24])
    return None


def _svg_size(text: str):
    def num(attr):
        m = re.search(r'%s="([0-9.]+)(px|pt)?"' % attr, text[:2000])
        if m:
            v = float(m.group(1))
            return v * (4.0 / 3.0) if m.group(2) == "pt" else v
        return None

    w, h = num("width"), num("height")
    if w and h:
        return int(w), int(h)
    m = re.search(r'viewBox="[-0-9.]+ [-0-9.]+ ([0-9.]+) ([0-9.]+)"', text[:2000])
    if m:
        return int(float(m.group(1))), int(float(m.group(2)))
    return 400, 300


# ---------------------------------------------------------------------------
# matplotlib
# ---------------------------------------------------------------------------


def matplotlib_figure(obj: Any) -> Any:
    """Return the Figure behind *obj* (Figure, SubFigure, Axes, list/array of Axes) or None."""
    if "matplotlib" not in sys.modules:
        return None
    try:
        from matplotlib.figure import Figure, SubFigure
        from matplotlib.axes import Axes
    except Exception:
        return None
    if isinstance(obj, Figure):
        return obj
    if isinstance(obj, SubFigure):
        return obj.figure
    if isinstance(obj, Axes):
        return obj.figure
    if _root(obj) == "numpy" and getattr(obj, "dtype", None) is not None and obj.dtype == object and obj.size:
        first = obj.flat[0]
        return first.figure if isinstance(first, Axes) else None
    if isinstance(obj, (list, tuple)) and obj and all(isinstance(a, Axes) for a in obj):
        return obj[0].figure
    return None


def _axes_meta(fig: Any, width: int, height: int) -> List[dict]:
    out = []
    for index, ax in enumerate(fig.axes):
        if getattr(ax, "name", "") != "rectilinear":
            continue
        try:
            pos = ax.get_position()
        except Exception:
            continue
        item: Dict[str, Any] = {
            "index": index,
            "bbox": [pos.x0 * width, (1 - pos.y1) * height, pos.x1 * width, (1 - pos.y0) * height],
            "xlim": [_finite(v) for v in ax.get_xlim()],
            "ylim": [_finite(v) for v in ax.get_ylim()],
            "xscale": ax.get_xscale(),
            "yscale": ax.get_yscale(),
            "xdate": ax.xaxis.converter is not None and "date" in type(ax.xaxis.converter).__module__,
            "title": ax.get_title() or "",
            "xlabel": ax.get_xlabel() or "",
            "ylabel": ax.get_ylabel() or "",
            "series": [],
        }
        budget = MAX_POINTS
        for line in ax.get_lines():
            try:
                xy = line.get_xydata()
            except Exception:
                continue
            label = line.get_label()
            item["series"].append(_series(label, xy, budget))
        for coll in ax.collections:
            try:
                offs = coll.get_offsets()
            except Exception:
                continue
            if offs is None or len(offs) == 0:
                continue
            item["series"].append(_series(coll.get_label(), offs, budget))
        out.append(item)
    return out


def _series(label: str, xy: Any, budget: int) -> dict:
    n = len(xy)
    step = max(1, int(math.ceil(n / float(budget))))
    xs, ys = [], []
    for row in xy[::step]:
        xs.append(_finite(row[0]))
        ys.append(_finite(row[1]))
    return {"label": "" if not label or str(label).startswith("_") else str(label), "x": xs, "y": ys,
            "decimated": step > 1}


def render_matplotlib(fig: Any, width: Optional[int], height: Optional[int], scale: float = DEFAULT_SCALE,
                      limits: Optional[Dict[str, List[float]]] = None, reset: bool = False) -> ImageValue:
    from matplotlib.backends.backend_agg import FigureCanvasAgg

    if not isinstance(fig.canvas, FigureCanvasAgg):
        FigureCanvasAgg(fig)
    if width and height:
        fig.set_size_inches(width / 100.0, height / 100.0)
    else:
        w_in, h_in = fig.get_size_inches()
        width, height = int(round(w_in * 100)), int(round(h_in * 100))
    orig = getattr(fig, "_pysheet_limits", None)
    if orig is None or (not limits and not reset):
        # remember the code's own limits so zooming can be reset
        try:
            fig._pysheet_limits = {i: (ax.get_xlim(), ax.get_ylim()) for i, ax in enumerate(fig.axes)}
        except Exception:
            fig._pysheet_limits = {}
        orig = fig._pysheet_limits
    if reset:
        for i, (xl, yl) in orig.items():
            if i < len(fig.axes):
                fig.axes[i].set_xlim(xl)
                fig.axes[i].set_ylim(yl)
    for key, lim in (limits or {}).items():
        i = int(key)
        if 0 <= i < len(fig.axes) and len(lim) == 4:
            ax = fig.axes[i]
            ax.set_xlim(lim[0], lim[1])
            ax.set_ylim(lim[2], lim[3])
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=100 * scale)
    meta = {"axes": _axes_meta(fig, width, height), "zoomed": bool(limits)}
    _close_pyplot(fig)
    return ImageValue(buf.getvalue(), "png", width, height, scale, "matplotlib", meta)


def _close_pyplot(fig: Any) -> None:
    plt = sys.modules.get("matplotlib.pyplot")
    if plt is None:
        return
    try:
        if getattr(fig, "number", None) in plt.get_fignums():
            plt.close(fig)
    except Exception:
        pass


# ---------------------------------------------------------------------------
# entry point
# ---------------------------------------------------------------------------


def renderable(obj: Any) -> bool:
    if obj is None or isinstance(obj, (str, bytes, int, float, bool, list, dict, tuple)):
        return isinstance(obj, (list, tuple)) and matplotlib_figure(obj) is not None
    if isinstance(obj, ImageValue):
        return True
    if matplotlib_figure(obj) is not None:
        return True
    if _root(obj) == "PIL" and hasattr(obj, "save") and hasattr(obj, "size"):
        return True
    return callable(getattr(type(obj), "_repr_png_", None)) or callable(getattr(type(obj), "_repr_svg_", None))


def render(obj: Any, width: Optional[int] = None, height: Optional[int] = None,
           scale: float = DEFAULT_SCALE, limits=None, reset: bool = False) -> Optional[ImageValue]:
    """Render *obj* to an image, or return None when no adapter applies.

    Exceptions from a matching adapter propagate (they become cell errors).
    """
    if isinstance(obj, ImageValue):
        return obj
    fig = matplotlib_figure(obj)
    if fig is not None:
        return render_matplotlib(fig, width, height, scale, limits, reset)
    if _root(obj) == "PIL" and hasattr(obj, "save") and hasattr(obj, "size"):
        buf = io.BytesIO()
        obj.save(buf, format="PNG")
        w, h = obj.size
        return ImageValue(buf.getvalue(), "png", w, h, 1.0, "PIL")
    repr_png = getattr(type(obj), "_repr_png_", None)
    if callable(repr_png):
        try:
            data = obj._repr_png_()
        except Exception:
            data = None
        if isinstance(data, tuple):
            data = data[0]
        if isinstance(data, (bytes, bytearray)) and png_size(bytes(data)):
            w, h = png_size(bytes(data))
            return ImageValue(bytes(data), "png", w, h, 1.0, type(obj).__name__)
    repr_svg = getattr(type(obj), "_repr_svg_", None)
    if callable(repr_svg):
        try:
            text = obj._repr_svg_()
        except Exception:
            text = None
        if isinstance(text, str) and "<svg" in text[:5000]:
            w, h = _svg_size(text)
            return ImageValue(text.encode("utf-8"), "svg", w, h, 1.0, type(obj).__name__)
    return None
