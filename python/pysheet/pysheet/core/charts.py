"""Application-side helpers for charts (formula cells whose result is a figure)."""

from __future__ import annotations

from typing import Any, Dict, Iterator, Optional, Tuple

from pyshared.kernel.plotting import CHART_DEFAULTS, ChartError, normalize_chart
from pyshared.kernel.values import ImageValue

from .cell import Cell, CellType
from .workbook import Key, Workbook

__all__ = ["CHART_DEFAULTS", "ChartError", "normalize_chart", "chart_of", "iter_charts", "chart_anchor", "is_image"]


def chart_of(cell: Optional[Cell]) -> Optional[Dict[str, Any]]:
    """Presentation options of a floating object: a chart (formula cell), a
    picture or a text box (value cells)."""
    if cell is None or not cell.flags:
        return None
    if cell.kind is not CellType.FORMULA and not (cell.kind is CellType.VALUE and (
            isinstance(cell.value, ImageValue) or isinstance(cell.flags.get("textbox"), dict))):
        return None
    ch = cell.flags.get("chart")
    return ch if isinstance(ch, dict) else None


def chart_anchor(key: Key, chart: Dict[str, Any]) -> Tuple[int, int]:
    anchor = chart.get("anchor")
    return (anchor[0], anchor[1]) if anchor else (key[1], key[2])


def iter_charts(wb: Workbook, sheet_id: Optional[str] = None) -> Iterator[Tuple[Key, Dict[str, Any]]]:
    for sheet in wb.sheets:
        if sheet_id is not None and sheet.id != sheet_id:
            continue
        for (r, c), cell in sorted(sheet.cells.items()):
            ch = chart_of(cell)
            if ch is not None:
                yield (sheet.id, r, c), ch


def is_textbox(cell: Optional[Cell]) -> bool:
    return bool(cell is not None and cell.kind is CellType.VALUE and cell.flags
                and isinstance(cell.flags.get("textbox"), dict))


# ------------------------------------------------------------- text boxes
TEXTBOX_IMAGE_LIMIT = 20 * 1024 * 1024   # base64 characters per text box


def normalize_textbox(spec: Any) -> Dict[str, Any]:
    """Validate the "textbox" flag: {"images": {id: base64 png}, "background": "#rrggbb"}."""
    import re

    if not isinstance(spec, dict):
        raise ChartError("text box options must be a dict")
    out: Dict[str, Any] = {}
    images = spec.get("images") or {}
    if not isinstance(images, dict):
        raise ChartError("text box images must be a dict")
    clean = {}
    total = 0
    for name, data in images.items():
        if not (isinstance(name, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,40}", name) and isinstance(data, str)):
            raise ChartError("invalid text box image")
        total += len(data)
        clean[name] = data
    if total > TEXTBOX_IMAGE_LIMIT:
        raise ChartError("the pictures in a text box are too large (max. about 15 MB)")
    if clean:
        out["images"] = clean
    bg = spec.get("background")
    if isinstance(bg, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", bg):
        out["background"] = bg.lower()
    elif bg == "none":
        out["background"] = "none"
    if spec.get("border") is False:
        out["border"] = False
    return out


# --------------------------------------------------------------- comments
COMMENT_LIMIT = 20000


def normalize_comment(spec: Any) -> Dict[str, Any]:
    if isinstance(spec, str):
        spec = {"text": spec}
    if not isinstance(spec, dict) or not isinstance(spec.get("text"), str):
        raise ChartError("a comment must have text")
    out = {"text": spec["text"][:COMMENT_LIMIT]}
    for field in ("author", "time"):
        if isinstance(spec.get(field), str):
            out[field] = spec[field][:200]
    return out


def comment_of(cell: Optional[Cell]) -> Optional[str]:
    if cell is None or not cell.flags:
        return None
    c = cell.flags.get("comment")
    return c.get("text") if isinstance(c, dict) and c.get("text") else None


def is_image(value: Any) -> bool:
    return isinstance(value, ImageValue)


CHART_KINDS = [("line", "Line"), ("scatter", "Scatter (points)"), ("bar", "Bar"), ("semilogx", "Line, log x"),
               ("semilogy", "Line, log y")]


def detect_header(wb: Workbook, sheet_id: str, region) -> bool:
    r1, c1, r2, c2 = region
    if r2 <= r1:
        return False
    sheet = wb.sheet(sheet_id)
    first = [sheet.display_value(r1, c)[1] for c in range(c1, c2 + 1)]
    second = [sheet.display_value(r1 + 1, c)[1] for c in range(c1, c2 + 1)]
    return (all(isinstance(v, str) for v in first if v is not None) and any(isinstance(v, str) for v in first)
            and any(isinstance(v, (int, float)) and not isinstance(v, bool) for v in second))


EMPTY_CHART_CODE = """from matplotlib.figure import Figure

fig = Figure(layout="constrained")
ax = fig.subplots()
# ax.plot(cells("A2:A20"), cells("B2:B20"), label="data")
ax.set_xlabel("x")
ax.set_ylabel("y")
ax.grid(True, alpha=0.3)
fig"""


def chart_code(wb: Workbook, sheet_id: str, region, kind: str = "line", header: Optional[bool] = None,
               x_first: Optional[bool] = None, title: str = "") -> str:
    """Generate editable Matplotlib code plotting the columns of *region*."""
    from pysheet.kernel.addressing import col_to_letters

    r1, c1, r2, c2 = region
    sheet = wb.sheet(sheet_id)
    if header is None:
        header = detect_header(wb, sheet_id, region)
    d1 = r1 + 1 if header else r1
    if d1 > r2:
        raise ValueError("the selection has no data rows")
    cols = list(range(c1, c2 + 1))
    if x_first is None:
        x_first = len(cols) > 1
    names = {}
    for c in cols:
        v = sheet.display_value(r1, c)[1] if header else None
        names[c] = str(v) if v not in (None, "") else col_to_letters(c)

    def rng(c):
        return '"%s%d:%s%d"' % (col_to_letters(c), d1 + 1, col_to_letters(c), r2 + 1)

    lines = ["from matplotlib.figure import Figure", "", 'fig = Figure(layout="constrained")', "ax = fig.subplots()"]
    ycols = cols[1:] if x_first else cols
    if x_first:
        lines.append("x = cells(%s)" % rng(cols[0]))
    else:
        lines.append("x = list(range(%d))" % (r2 - d1 + 1))
    if kind == "bar":
        lines.append("n = %d" % len(ycols))
        lines.append("width = 0.8 / n")
        for i, c in enumerate(ycols):
            lines.append("ax.bar([i + (%d - (n - 1) / 2) * width for i in range(len(x))], cells(%s), width, label=%r)"
                         % (i, rng(c), names[c]))
        lines.append("ax.set_xticks(range(len(x)), [str(v) for v in x])")
    else:
        method = {"line": "plot", "scatter": "scatter", "semilogx": "semilogx", "semilogy": "semilogy"}.get(kind, "plot")
        for c in ycols:
            lines.append("ax.%s(x, cells(%s), label=%r)" % (method, rng(c), names[c]))
    if x_first:
        lines.append("ax.set_xlabel(%r)" % names[cols[0]])
    if len(ycols) == 1:
        lines.append("ax.set_ylabel(%r)" % names[ycols[0]])
    if title:
        lines.append("ax.set_title(%r)" % title)
    lines.append("ax.grid(True, alpha=0.3)")
    if len(ycols) > 1:
        lines.append("ax.legend()")
    lines.append("fig")
    return "\n".join(lines)


def free_cell_right_of(wb: Workbook, sheet_id: str, region) -> Tuple[int, int]:
    """First empty cell two columns right of *region* on its top row."""
    sheet = wb.sheet(sheet_id)
    r, c = region[0], region[3] + 2
    while sheet.display_value(r, c)[0] or (sheet.get(r, c) is not None and not sheet.get(r, c).is_empty):
        c += 1
    return r, c


def is_picture(cell: Optional[Cell]) -> bool:
    """A picture inserted from a file (Value cell holding an image)."""
    return cell is not None and cell.kind is CellType.VALUE and isinstance(cell.value, ImageValue)
