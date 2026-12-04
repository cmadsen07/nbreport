"""Captions under outputs, picture grids, tables and Excel ranges in the notebook.

Captions
    Once ``nbreport`` is imported, a code cell with option lines::

        #| label: fig:gain
        #| caption: Measured gain versus frequency.

    also shows its caption in the notebook: under the output for figures, above
    it for tables (``tbl:`` labels), like the Word export.  With the VS Code
    extension the caption reads "Figure 2: ..." with the live number.  The
    caption output is only for the notebook: the export makes its own caption.

Picture grids
    ``figure_grid("setup", fig, "images/probe.jpg", cols=3, captions=[...])``
    shows pictures and matplotlib figures side by side with (a), (b), (c)
    sub-captions; in Word it becomes one numbered figure.  Refer to the whole
    grid with ``@fig:x`` and to one picture with ``@fig:x.a`` ("Figure 3a") or
    with its own label (``labels=["fig:front", ...]``).

Tables
    ``table(df)`` shows a DataFrame, a list of rows or a dict of columns as a
    table, and exports it as a real Word table in the template's table style.

Excel ranges
    ``read_range("data/lab.xlsx", "Limits")`` reads a named range, an Excel
    table or a range (``"Results!A1:D9"``) into a DataFrame.
"""

from __future__ import annotations

import base64
import html as _html
import io
import os
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

CAPTION_MIME = "application/vnd.nbreport.caption+json"
GRID_MIME = "application/vnd.nbreport.grid+json"
TABLE_MIME = "application/vnd.nbreport.table+json"

KIND_WORDS = {"fig": "Figure", "tbl": "Table", "code": "Listing", "eq": "Equation"}

_CSS = ("<style>.nbr-grid{display:grid;gap:10px 14px;align-items:end;margin:4px 0}"
        ".nbr-grid figure{margin:0;text-align:center}.nbr-grid img{max-width:100%;height:auto}"
        ".nbr-grid figcaption,.nbr-cap-out{font-size:0.92em;margin-top:3px}"
        ".nbr-cap-out{margin:6px 0 10px;text-align:center}"
        ".nbr-tbl{border-collapse:collapse;font-size:12px;margin:2px auto}"
        ".nbr-tbl th,.nbr-tbl td{border:1px solid #ccc;padding:2px 8px}.nbr-tbl th{background:#f3f4f6;color:#111}"
        ".nbr-tbl td.num{text-align:right}.nbr-warn{font-size:12px;color:#b42318;margin:4px 0}</style>")


# ====================================================================== captions in the notebook

class _CellState:
    """The ``#|`` options of the cell that is running (set by the IPython hooks)."""

    def __init__(self) -> None:
        """The option lines (#| label:, #| caption: ...) of the cell that is running, read before it runs, and
        whether its caption was already shown above the output (tables).
        """
        self.options: Dict[str, str] = {}
        self.shown_above = False


_state = _CellState()
_installed: List[Any] = []


def current_options() -> Dict[str, str]:
    """The ``#|`` options of the cell running now ({} outside a notebook)."""
    return dict(_state.options)


def _exported(opts: Dict[str, str]) -> bool:
    """False if the cell has #| export: false."""
    return opts.get("export", "").lower() not in ("false", "no", "0")


class Caption:
    """A caption shown in the notebook (not part of the export: the export writes its own)."""

    def __init__(self, label: Optional[str], caption: str):
        """A caption to show under (figures) or above (tables) a cell's output."""
        self.label, self.caption = label, caption

    def word(self) -> str:
        """"Figure", "Table", "Equation" ... for the label's prefix (fig:, tbl:, eq:), or ""."""
        prefix = (self.label or "").split(":", 1)[0]
        return KIND_WORDS.get(prefix, "")

    def __repr__(self) -> str:
        """"Figure (fig:gain): Measured gain." as text."""
        head = self.word() or "Caption"
        return "%s%s: %s" % (head, " (%s)" % self.label if self.label else "", self.caption)

    def _repr_mimebundle_(self, include=None, exclude=None):
        """The caption as HTML. With a label it starts with <nbr-cap label=...>, which the VS Code extension
        replaces with "Figure 2: " (the live number); without the extension the fallback text "Figure
        (fig:gain): " shows. Also stored under CAPTION_MIME so convert.py can recognise and drop it: the
        export writes its own caption.
        """
        e = _html.escape
        if self.label:
            fallback = "%s (%s): " % (self.word() or "Label", self.label)
            # <nbr-cap> is drawn by the nbreport VS Code extension: "Figure 2: "; without it the fallback shows
            cap = "<nbr-cap label='%s' data-fallback='%s' style='font-weight:600'>%s</nbr-cap>" % (
                e(self.label, True), e(fallback, True), e(fallback))
        else:
            cap = ""
        html = "%s<div class='nbr-cap-out'>%s%s</div>" % (_CSS, cap, inline_html(self.caption))
        return {"text/html": html, "text/plain": repr(self),
                CAPTION_MIME: {"label": self.label, "caption": self.caption}}


_INLINE = [(re.compile(r"`([^`]+)`"), r"<code>\1</code>"),
           (re.compile(r"\*\*(\S(?:.*?\S)?)\*\*"), r"<strong>\1</strong>"),
           (re.compile(r"(?<![\w*])\*(\S(?:.*?\S)?)\*(?![\w*])"), r"<em>\1</em>"),
           (re.compile(r"(?<![\w_])_(\S(?:.*?\S)?)_(?![\w_])"), r"<em>\1</em>"),
           (re.compile(r"==(\S(?:.*?\S)?)=="), r"<mark>\1</mark>")]


_REF = re.compile(r"(?<![\w@\\])@((?:sec|fig|tbl|eq|code):[A-Za-z0-9_][A-Za-z0-9_:.\-]*?)(?=[.:\-]*(?:[^\w:.\-]|$))")


def inline_html(text: str) -> str:
    """A caption's Markdown as HTML for the notebook: code, bold, italic, ==highlight==, and references
    (@fig:x) as <nbr-ref>, which the VS Code extension shows as "Figure 1" (the rest as text).
    """
    parts = re.split(r"(`[^`]+`)", text)
    out = "".join(_html.escape(p, quote=False) if p.startswith("`") else
                  _REF.sub(lambda m: "<nbr-ref label='%s'>@%s</nbr-ref>" % (m.group(1), m.group(1)),
                           _html.escape(p, quote=False)) for p in parts)
    for rx, rep in _INLINE:
        out = rx.sub(rep, out)
    return out


def _show_caption(opts: Dict[str, str]) -> None:
    """Display the Caption for a cell's options, if it has a label or caption."""
    from IPython.display import display

    label = opts.get("label") or None
    caption = opts.get("caption", "")
    if label or caption:
        display(Caption(label, caption))


def _pre_run_cell(info=None) -> None:
    """IPython pre_run_cell hook (registered by install_captions): read the option lines of the cell about to run.
    Table captions (#| label: tbl:...) are shown now, above the output, as in Word.
    """
    from .convert import cell_options

    raw = getattr(info, "raw_cell", "") or ""
    try:
        opts, _ = cell_options(raw)
    except Exception:
        opts = {}
    _state.options = opts
    _state.shown_above = False
    if not _exported(opts) or opts.get("show") == "none" or opts.get("captions", "").lower() in ("false", "no", "0"):
        return
    if (opts.get("label") or "").startswith("tbl:"):  # table captions go above the table, as in Word
        _show_caption(opts)
        _state.shown_above = True


def _post_run_cell(result=None) -> None:
    """IPython post_run_cell hook: show the figure caption under the cell's output, unless it was shown above, the
    cell failed, or #| captions: false / #| show: none / #| export: false.
    """
    opts, above = _state.options, _state.shown_above
    _state.options, _state.shown_above = {}, False
    if above or not opts or not _exported(opts) or opts.get("show") == "none":
        return
    if opts.get("captions", "").lower() in ("false", "no", "0"):
        return
    if result is not None and (getattr(result, "error_in_exec", None) or getattr(result, "error_before_exec", None)):
        return
    _show_caption(opts)


def install_captions(ip=None) -> bool:
    """Show ``#| caption:`` lines in the notebook from now on (done when nbreport is imported)."""
    if ip is None:
        try:
            from IPython import get_ipython
        except ImportError:
            return False
        ip = get_ipython()
    if ip is None or not hasattr(ip, "events"):
        return False
    if ip in _installed:
        return True
    ip.events.register("pre_run_cell", _pre_run_cell)
    ip.events.register("post_run_cell", _post_run_cell)
    _installed.append(ip)
    return True


def uninstall_captions(ip=None) -> None:
    """Unregister the caption hooks from one IPython shell (or all), e.g. before installing them again."""
    for shell in list(_installed):
        if ip is None or shell is ip:
            for name, fn in (("pre_run_cell", _pre_run_cell), ("post_run_cell", _post_run_cell)):
                try:
                    shell.events.unregister(name, fn)
                except ValueError:
                    pass
            _installed.remove(shell)


# ====================================================================== picture grids

class GridError(ValueError):
    """Bad input to figure_grid() (unknown picture, bad label, too many columns); the message is meant for the
    user.
    """
    pass


def _png_of_figure(fig: Any, dpi: int) -> bytes:
    """A matplotlib figure as PNG bytes, and close it so the inline backend doesn't show it a second time below the
    grid.
    """
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=dpi, bbox_inches="tight")
    try:  # the figure is in the grid now: do not let the inline backend show it a second time
        import matplotlib.pyplot as plt

        plt.close(fig)
    except Exception:
        pass
    return buf.getvalue()


def _find_picture(name: str) -> str:
    """The file for a picture name or path: "top" -> images/top.png (any picture extension), or the path itself if
    it exists.
    """
    from .inputs import PICTURE_EXTS, picture_path

    if os.path.isfile(name):
        return name
    path = picture_path(name)
    if os.path.isfile(path):
        return path
    stem = os.path.splitext(path)[0]
    for ext in PICTURE_EXTS:
        if os.path.isfile(stem + ext):
            return stem + ext
    raise GridError("picture %r not found (looked for %s)" % (name, path.replace(os.sep, "/")))


def _image_of(item: Any, dpi: int) -> Dict[str, Any]:
    """{"path": ...} for a picture file, or {"png"/"jpeg": base64} for anything drawn here."""
    from .inputs import Picture

    if isinstance(item, Picture):
        item = item.path
    if isinstance(item, (str, os.PathLike)):
        path = _find_picture(os.fspath(item))
        return {"path": os.path.relpath(path).replace(os.sep, "/")}
    if hasattr(item, "savefig"):                                   # matplotlib Figure
        return {"format": "png", "data": base64.b64encode(_png_of_figure(item, dpi)).decode("ascii")}
    if hasattr(item, "get_figure") and hasattr(item, "plot"):      # matplotlib Axes: its figure
        return _image_of(item.get_figure(), dpi)
    if isinstance(item, (bytes, bytearray)):
        data = bytes(item)
        fmt = "jpeg" if data[:2] == b"\xff\xd8" else "png"
        if fmt == "png" and not data.startswith(b"\x89PNG"):
            from .inputs import _to_png

            data = _to_png(data)
        return {"format": fmt, "data": base64.b64encode(data).decode("ascii")}
    if hasattr(item, "save") and hasattr(item, "size"):            # PIL image
        buf = io.BytesIO()
        item.save(buf, format="PNG")
        return {"format": "png", "data": base64.b64encode(buf.getvalue()).decode("ascii")}
    raise GridError("cannot put %r in a grid: give a picture name or path, a matplotlib figure, "
                    "PNG/JPEG bytes or a PIL image" % (type(item).__name__,))


def _sub_label(label: Optional[str]) -> Optional[str]:
    """Check and normalise a sub-figure label: "gain" -> "fig:gain"; anything that isn't a fig: label is an error.
    """
    if not label:
        return None
    from pyreport.model.attrs import is_label

    label = str(label).strip()
    if ":" not in label:
        label = "fig:" + label
    if not is_label(label) or not label.startswith("fig:"):
        raise GridError("%r is not a figure label (fig:name)" % label)
    return label


class FigureGrid:
    """Pictures and plots side by side with (a), (b) … sub-captions; one numbered figure in Word."""

    def __init__(self, images: List[Dict[str, Any]], cols: int):
        """The pictures (each {path or data, caption, label}) and the number of columns."""
        self.images, self.cols = images, cols

    def __repr__(self) -> str:
        """"<FigureGrid 3 pictures in 3 columns>"."""
        return "<FigureGrid %d pictures in %d columns>" % (len(self.images), self.cols)

    def _src(self, im: Dict[str, Any]) -> Tuple[str, str]:
        """(mime type, base64 data) of one grid picture, read from its file or taken from the bytes it holds."""
        if "path" in im:
            with open(im["path"], "rb") as fh:
                data = fh.read()
            mime = "image/jpeg" if data[:2] == b"\xff\xd8" else "image/png"
            if mime == "image/png" and not data.startswith(b"\x89PNG"):
                from .inputs import _to_png

                data = _to_png(data)
            return mime, base64.b64encode(data).decode("ascii")
        return "image/" + im.get("format", "png"), im["data"]

    def _repr_mimebundle_(self, include=None, exclude=None):
        """The grid as HTML (pictures with (a), (b) ... sub-captions; the tooltip says how to refer to each)
        and as JSON under GRID_MIME, which convert.py turns into a ::: grid directive. Warns if sub-figures
        have labels but the cell has no #| label: fig:....
        """
        e = _html.escape
        opts = current_options()
        cells = []
        for k, im in enumerate(self.images):
            letter = chr(97 + k)
            try:
                mime, b64 = self._src(im)
                pic = "<img src='data:%s;base64,%s'>" % (mime, b64)
            except OSError as exc:
                pic = "<div class='nbr-warn'>%s</div>" % e(str(exc))
            sub = "(%s) %s" % (letter, im.get("caption") or "")
            tip = ""
            ref = ("%s.%s" % (opts["label"], letter)) if opts.get("label") else ""
            names = [n for n in (ref, im.get("label")) if n]
            if names:
                tip = " title='%s'" % e("refer to it as " + " or ".join("@" + n for n in names), True)
            cells.append("<figure>%s<figcaption%s>%s</figcaption></figure>" % (pic, tip, e(sub.strip())))
        warn = ""
        if any(im.get("label") for im in self.images) and not (opts.get("label") or "").startswith("fig:"):
            warn = ("<div class='nbr-warn'>Sub-figure labels need a label for the whole grid: "
                    "add <code>#| label: fig:...</code> at the top of this cell.</div>")
        html = "%s<div class='nbr-grid' style='grid-template-columns:repeat(%d,minmax(0,1fr))'>%s</div>%s" % (
            _CSS, self.cols, "".join(cells), warn)
        spec = {"cols": self.cols,
                "images": [{k: v for k, v in im.items() if v is not None} for im in self.images]}
        return {"text/html": html, GRID_MIME: spec, "text/plain": repr(self)}


def figure_grid(*items: Any, cols: Optional[int] = None, captions: Optional[Sequence[str]] = None,
                labels: Optional[Sequence[Optional[str]]] = None, dpi: int = 200) -> FigureGrid:
    """Pictures and matplotlib figures in a grid: one numbered figure with (a), (b) … sub-figures.

    Each item is a picture of the report (``"setup"`` -> ``images/setup.png``),
    a file path, a :func:`picture`, a matplotlib figure (or axes), PNG/JPEG
    bytes or a PIL image; or a tuple ``(item, "sub-caption")`` /
    ``(item, "sub-caption", "fig:sub-label")``.  A single list of items works too.

    * ``cols`` -- pictures per row (1 to 6; default: up to 3)
    * ``captions`` -- the sub-captions, in order (instead of tuples)
    * ``labels`` -- labels of the sub-figures (``"fig:front"``; ``"front"`` is
      short for that) to refer to one picture with ``@fig:front`` ("Figure 3a").
      ``@fig:grid.a``, ``@fig:grid.b`` … always work.

    The caption and label of the **whole** figure are the cell's option lines::

        #| label: fig:board
        #| caption: The board, top and bottom, and its gain.
        figure_grid(("top", "Top side"), ("bottom", "Bottom side"), (fig, "Gain"), cols=3)
    """
    if len(items) == 1 and isinstance(items[0], (list, tuple)) and items[0] and \
            not (isinstance(items[0], tuple) and len(items[0]) in (2, 3) and isinstance(items[0][1], str)):
        items = tuple(items[0])
    if not items:
        raise GridError("figure_grid() needs at least one picture")
    images: List[Dict[str, Any]] = []
    for k, item in enumerate(items):
        caption, label = "", None
        if isinstance(item, dict):
            caption, label = item.get("caption", ""), item.get("label")
            item = item.get("image", item.get("src"))
        elif isinstance(item, tuple) and len(item) in (2, 3) and (item[1] is None or isinstance(item[1], str)):
            caption = item[1] or ""
            label = item[2] if len(item) == 3 else None
            item = item[0]
        if captions is not None and k < len(captions) and captions[k] is not None:
            caption = captions[k]
        if labels is not None and k < len(labels) and labels[k]:
            label = labels[k]
        im = _image_of(item, dpi)
        im["caption"] = str(caption)
        im["label"] = _sub_label(label)
        images.append(im)
    seen = [im["label"] for im in images if im["label"]]
    if len(seen) != len(set(seen)):
        raise GridError("the sub-figure labels must be different")
    cols = int(cols or min(3, len(images)))
    if not 1 <= cols <= 6:
        raise GridError("cols must be 1 to 6")
    return FigureGrid(images, cols)


# ====================================================================== tables

def _cell_text(v: Any, fmt: Any) -> str:
    """One table value as text: *fmt* (a format string or function) if given, floats with 6 significant digits,
    dates without a zero time, None/NaN as empty.
    """
    if v is None:
        return ""
    try:
        if v != v:  # NaN
            return ""
    except Exception:
        pass
    if fmt is not None and not isinstance(v, str):
        try:
            return fmt(v) if callable(fmt) else str(fmt).format(v)
        except (ValueError, TypeError):
            pass
    if isinstance(v, float):
        return "%.6g" % v
    if hasattr(v, "isoformat") and type(v).__name__ in ("Timestamp", "datetime", "date"):
        text = v.isoformat()
        return text[:10] if text.endswith("T00:00:00") or len(text) == 10 else text.replace("T", " ")
    return str(v)


def _is_number(v: Any) -> bool:
    """True for Python and numpy numbers (not bools): such columns are right-aligned."""
    return isinstance(v, (int, float)) and not isinstance(v, bool) or type(v).__module__ == "numpy" and \
        hasattr(v, "dtype") and v.dtype.kind in "iuf"


class Table:
    """A table: shown here, a Word table (in the template's table style) in the export."""

    def __init__(self, columns: List[str], rows: List[List[str]], numeric: List[bool]):
        """The header, the rows as text, and which columns are numeric."""
        self.columns, self.rows, self.numeric = columns, rows, numeric

    def __repr__(self) -> str:
        """The table as aligned plain text."""
        widths = [max([len(c)] + [len(r[k]) for r in self.rows]) for k, c in enumerate(self.columns)]
        line = lambda cells: "  ".join(c.rjust(w) if n else c.ljust(w)  # noqa: E731
                                       for c, w, n in zip(cells, widths, self.numeric))
        return "\n".join([line(self.columns)] + [line(r) for r in self.rows])

    def _repr_mimebundle_(self, include=None, exclude=None):
        """The table as HTML for the notebook and as JSON under TABLE_MIME; convert.py makes a Word table from
        the JSON.
        """
        e = _html.escape
        head = "<tr>%s</tr>" % "".join("<th>%s</th>" % e(c) for c in self.columns)
        body = "".join("<tr>%s</tr>" % "".join("<td%s>%s</td>" % (" class='num'" if n else "", e(v))
                                               for v, n in zip(r, self.numeric)) for r in self.rows)
        html = "%s<table class='nbr-tbl'>%s%s</table>" % (_CSS, head, body)
        return {"text/html": html, TABLE_MIME: {"columns": self.columns, "rows": self.rows},
                "text/plain": repr(self)}

    def to_dataframe(self):
        """The table back as a pandas DataFrame (all values are text)."""
        import pandas as pd

        return pd.DataFrame(self.rows, columns=self.columns)


def table(data: Any, index: Optional[bool] = None, fmt: Any = None, columns: Optional[Sequence[str]] = None) -> Table:
    """A DataFrame, a list of rows (the first row is the header) or a dict of columns as a table.

    * ``index`` -- show a DataFrame's index as the first column (default: when
      it is not just 0, 1, 2 …)
    * ``fmt`` -- how numbers are written: a format (``"{:.2f}"``), a function,
      or a dict ``{column: format}``; default: up to 6 significant digits
    * ``columns`` -- other column titles (with ``index``, the index title may be left out)

    A ``fmt`` dict may name a column by its old or its new title.

    Number and caption it with the cell's option lines::

        #| label: tbl:limits
        #| caption: The limits from the datasheet.
        table(limits, fmt={"Max": "{:.1f}"})

    In Word it is a real table in the template's table style, not a picture.
    """
    if hasattr(data, "columns") and hasattr(data, "itertuples"):       # DataFrame
        cols = [str(c) for c in data.columns]
        values = data.values.tolist()
        if index is None:
            idx = data.index
            index = bool(getattr(idx, "name", None)) or list(idx) != list(range(len(idx)))
        if index:
            cols = [str(data.index.name or "")] + cols
            values = [[i] + r for i, r in zip(data.index.tolist(), values)]
    elif hasattr(data, "to_frame") and hasattr(data, "index"):         # Series
        return table(data.to_frame(), index=True if index is None else index, fmt=fmt, columns=columns)
    elif isinstance(data, dict):
        cols = [str(c) for c in data]
        lists = [list(v) if isinstance(v, (list, tuple)) or hasattr(v, "__iter__") and not isinstance(v, str)
                 else [v] for v in data.values()]
        n = max((len(v) for v in lists), default=0)
        values = [[v[k] if k < len(v) else None for v in lists] for k in range(n)]
    else:
        seq = [list(r) for r in data]
        if not seq:
            raise ValueError("table() needs at least a header row")
        cols, values = [str(c) for c in seq[0]], seq[1:]
    original = list(cols)
    if columns is not None:
        columns = [str(c) for c in columns]
        if index and len(columns) == len(cols) - 1:                 # titles of the data columns only
            columns = [cols[0]] + columns
        if len(columns) != len(cols):
            raise ValueError("columns= has %d titles, the table has %d columns" % (len(columns), len(cols)))
        cols = columns
    width = max([len(cols)] + [len(r) for r in values])
    cols = cols + [""] * (width - len(cols))
    values = [list(r) + [None] * (width - len(r)) for r in values]
    original += cols[len(original):]
    fmts = [(fmt.get(c, fmt.get(o)) if isinstance(fmt, dict) else fmt) for c, o in zip(cols, original)]
    rows = [[_cell_text(v, f) for v, f in zip(r, fmts)] for r in values]
    numeric = [bool(values) and all(_is_number(r[k]) or r[k] is None for r in values) and
               any(_is_number(r[k]) for r in values) for k in range(width)]
    return Table(cols, rows, numeric)


# ====================================================================== Excel ranges

def read_range(path: str, range: Optional[str] = None, header: bool = True, index_col: Any = None):
    """A range of a workbook as a DataFrame: a **named range**, an **Excel table** or an address.

    ::

        limits = read_range("data/lab.xlsx", "Limits")             # a named range (or table) of the workbook
        raw = read_range("data/lab.xlsx", "Raw data!A1:B30")       # a range of a sheet
        local = read_range("data/lab.xlsx", "Results!LocalName")   # a name that belongs to one sheet

    * ``header`` -- the first row holds the column titles (default); ``False``: columns 0, 1, 2 …
    * ``index_col`` -- a column (title or number) to use as the index

    Works for ``.xlsx``/``.xlsm`` workbooks.  Values are the ones
    saved in the workbook (save it in Excel first; nothing is recalculated).
    To show the range formatted as in Excel, use ``sheet(path, range)``.
    """
    import pandas as pd
    from pyreport import sheets as SH

    with open(path, "rb") as fh:
        data = fh.read()
    book = SH.load_book(data, os.path.splitext(path)[1])
    sh, region = SH.resolve(book, range)
    if region is None:
        return pd.DataFrame()
    r1, c1, r2, c2 = region
    rows = []
    for r in range_(r1, r2 + 1):
        row = []
        for c in range_(c1, c2 + 1):
            cell = sh.cells.get((r, c))
            v = None if cell is None else cell.value
            if v is None and cell is not None and cell.text:
                v = cell.text
            row.append(v)
        rows.append(row)
    if header and rows:
        titles, used = [], set()
        for k, v in enumerate(rows[0]):
            t = str(v).strip() if v is not None and str(v).strip() else "Column %d" % (k + 1)
            base, n = t, 2
            while t in used:
                t, n = "%s.%d" % (base, n), n + 1
            used.add(t)
            titles.append(t)
        df = pd.DataFrame(rows[1:], columns=titles)
    else:
        df = pd.DataFrame(rows)
    df = df.infer_objects()
    if index_col is not None:
        df = df.set_index(df.columns[index_col] if isinstance(index_col, int) and index_col not in df.columns
                          else index_col)
    for w in book.warnings:
        import warnings

        warnings.warn(w, stacklevel=2)
    return df


range_ = range  # read_range has a parameter called range
