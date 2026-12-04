"""nbreport: measurement reports as Jupyter notebooks in VS Code, exported to your Word template.

In a notebook::

    from nbreport import (add_data, annotate, figure_grid, measurement_table, picture, read_range,
                          sheet, table)

    picture("setup")                             # the clipboard picture, saved as images/setup.png
    annotate("setup")                            # arrows, text, blur … (the original is kept)
    add_data()                                   # pick files: copied into data/
    figure_grid("top", "bottom", fig, cols=3)    # pictures and plots side by side: (a), (b), (c)
    table(df)                                    # a DataFrame or list of rows as a Word table
    measurement_table(df)                        # PASS/FAIL from Min/Max/Measured columns
    sheet("data/budget.xlsx", "Results!A1:F30")  # an Excel or PySheet range as a table
    sheet("data/lab.xlsx", "Limits")             # a named range (or Excel table) of the workbook
    sheet("data/lab.xlsx", "Results", chart=1)   # a chart of the workbook
    read_range("data/lab.xlsx", "Limits")        # a named range or range as a DataFrame

Once imported, ``#| caption:`` lines of code cells are also shown in the notebook.

Commands (``python -m nbreport ...``): new, export, paste, add-data, annotate, sketch, extract, pack, unpack.
See README.md.
"""

from __future__ import annotations

import html as _html
import os
from typing import Any, Dict, List, Optional, Sequence

__version__ = "0.4.0"

from .inputs import add_data, annotate, picture  # noqa: E402  (pictures and data from the notebook)
from .figures import (CAPTION_MIME, GRID_MIME, TABLE_MIME, figure_grid, install_captions,  # noqa: E402,F401
                      read_range, table)

install_captions()  # show "#| caption:" lines under the outputs in the notebook (does nothing outside IPython)


def load_ipython_extension(ip) -> None:
    """``%load_ext nbreport``: captions in the notebook without importing anything else."""
    install_captions(ip)

MEASUREMENT_MIME = "application/vnd.nbreport.measurement+json"
SHEET_MIME = "application/vnd.nbreport.sheet+json"

_CSS = ("<style>.nbr-t{border-collapse:collapse;font-size:12px}.nbr-t th,.nbr-t td{border:1px solid #ccc;"
        "padding:2px 8px}.nbr-t th{background:#f3f4f6}.nbr-pass{background:#dcfce7;color:#166534;font-weight:700}"
        ".nbr-fail{background:#fee2e2;color:#991b1b;font-weight:700}.nbr-mfail{color:#b42318;font-weight:600}"
        ".nbr-sum{font-size:12px;color:#555;margin:4px 0}</style>")


class MeasurementTable:
    """A measurement table: shown with PASS/FAIL here, exported as a measurement table to Word."""

    def __init__(self, columns: List[str], rows: List[List[str]], roles: List[str], **signoff: str):
        """Store the table and work out each row's verdict.

        *roles* names what each column is (min, max, measured, result, or "-" for a column without a role);
        a row's verdict is "pass", "fail" or "" (not checkable) from pyreport.model.measure.verdict_of. The
        overall verdict is FAIL if any row fails, PASS if every row passed, INCOMPLETE if only some rows
        could be checked. *signoff* (tested_by, equipment, date ...) goes into the export's sign-off lines.
        """
        from pyreport.model.measure import verdict_of

        self.columns, self.rows, self.roles = columns, rows, roles
        self.signoff = {k: str(v) for k, v in signoff.items() if v}
        self.verdicts = []
        for r in rows:
            named = {role: (r[k] if k < len(r) else "") for k, role in enumerate(roles) if role != "-"}
            self.verdicts.append(verdict_of(named))
        checked = [v for v in self.verdicts if v]
        self.passed, self.failed = self.verdicts.count("pass"), self.verdicts.count("fail")
        self.verdict = "FAIL" if self.failed else ("PASS" if checked and len(checked) == len(rows) else
                                                    "INCOMPLETE" if checked or rows else "")

    def __repr__(self) -> str:
        """Plain-text summary shown where HTML can't be ("<MeasurementTable 5 rows: 4 pass, 1 fail>")."""
        return "<MeasurementTable %d rows: %d pass, %d fail>" % (len(self.rows), self.passed, self.failed)

    def _repr_mimebundle_(self, include=None, exclude=None) -> Dict[str, Any]:
        """What Jupyter shows and stores: an HTML table with green/red PASS/FAIL cells for the notebook, and
        the table as JSON under MEASUREMENT_MIME, which convert.py reads to make the Word measurement table.
        """
        e = _html.escape
        out = [_CSS, "<table class='nbr-t'><tr>%s</tr>" % "".join("<th>%s</th>" % e(c) for c in self.columns)]
        for r, v in zip(self.rows, self.verdicts):
            cells = []
            for k, role in enumerate(self.roles):
                text = r[k] if k < len(r) else ""
                cls = ""
                if role == "result":
                    text, cls = v.upper(), ("nbr-" + v if v else "")
                elif role == "measured" and v == "fail":
                    cls = "nbr-mfail"
                cells.append("<td class='%s'>%s</td>" % (cls, e(text)))
            out.append("<tr>%s</tr>" % "".join(cells))
        out.append("</table><div class='nbr-sum'>%d of %d pass%s</div>" % (
            self.passed, len([v for v in self.verdicts if v]), ", %d fail" % self.failed if self.failed else ""))
        data = {"columns": self.columns, "rows": self.rows, "roles": self.roles, **self.signoff}
        return {"text/html": "".join(out), MEASUREMENT_MIME: data, "text/plain": repr(self)}


def measurement_table(df: Any, roles: Optional[Sequence[str]] = None, **signoff: str) -> MeasurementTable:
    """A DataFrame (or ``[header, *rows]``) as a measurement table.

    Column roles are guessed from the names (Parameter, Unit, Min, Nom, Max,
    Measured, Result, Note; also lower/upper, LSL/USL, value, actual …) or
    given as *roles*; a Result column is added if there is none.  Sign-off
    fields: ``tested_by=``, ``date=``, ``equipment=``.
    """
    from pyreport.model.measure import guess_roles

    if hasattr(df, "columns") and hasattr(df, "values"):
        columns = [str(c) for c in df.columns]
        rows = [["" if _missing(v) else _fmt(v) for v in r] for r in df.values.tolist()]
        if getattr(df.index, "name", None) or not _default_index(df.index):
            columns = [str(df.index.name or "Parameter")] + columns
            rows = [[str(i)] + r for i, r in zip(df.index.tolist(), rows)]
    else:
        seq = [list(r) for r in df]
        columns, rows = [str(c) for c in seq[0]], [["" if _missing(v) else _fmt(v) for v in r] for r in seq[1:]]
    roles = list(roles) if roles else guess_roles(columns)
    roles = roles[:len(columns)] + ["-"] * (len(columns) - len(roles))
    if "result" not in roles:
        columns.append("Result")
        roles.append("result")
        rows = [r + [""] for r in rows]
    return MeasurementTable(columns, rows, roles, **signoff)


def _missing(v: Any) -> bool:
    """True for None and NaN (an empty cell in a DataFrame)."""
    try:
        return v is None or v != v  # NaN
    except Exception:
        return False


def _fmt(v: Any) -> str:
    """A cell value as text; floats with up to 6 significant digits."""
    if isinstance(v, float):
        return ("%.6g" % v)
    return str(v)


def _default_index(index: Any) -> bool:
    """True if a DataFrame index is just 0, 1, 2 ... (then it isn't shown as a column)."""
    try:
        return list(index) == list(range(len(index)))
    except Exception:
        return True


class SheetFigure:
    """A range or chart of a workbook next to the notebook: shown here, a sheet figure in Word."""

    def __init__(self, path: str, address: Optional[str], chart: Optional[str], as_: str):
        """Remember what to show: a workbook path and a range, or a chart. The workbook is read when the object
        is displayed.
        """
        self.path, self.address, self.chart, self.as_ = path, address, chart, as_

    def __repr__(self) -> str:
        """Plain-text summary ("<SheetFigure data/lab.xlsx Results!A1:C5>")."""
        return "<SheetFigure %s %s>" % (self.path, self.chart and "chart %s" % self.chart or self.address or "")

    def _repr_mimebundle_(self, include=None, exclude=None) -> Dict[str, Any]:
        """Read the workbook and show the range as an HTML table (or the chart's picture) in the notebook; the
        spec (path, range, chart, as) goes under SHEET_MIME for the export, which reads the workbook again.
        """
        from pyreport import sheets as SH

        e = _html.escape
        spec = {"path": self.path.replace(os.sep, "/"), "range": self.address, "chart": self.chart, "as": self.as_}
        try:
            with open(self.path, "rb") as fh:
                data = fh.read()
            book = SH.load_book(data, os.path.splitext(self.path)[1])
            sheet, region = SH.resolve(book, self.address)
            warn = "".join("<div class='nbr-sum'>&#9888; %s</div>" % e(w) for w in book.warnings)
            if self.chart:
                ch = sheet.chart(str(self.chart))
                if ch is None:
                    raise SH.SheetError("no chart %r on sheet %s" % (self.chart, sheet.name))
                if ch.png:
                    import base64

                    body = "<img src='data:image/png;base64,%s' style='max-width:100%%'>" % base64.b64encode(ch.png).decode()
                else:
                    body = "<div class='nbr-sum'>Chart “%s”: drawn by Excel when the report is exported</div>" % e(ch.title)
            elif region is None:
                body = "<div class='nbr-sum'>Sheet %s is empty</div>" % e(sheet.name)
            else:
                t = SH.range_table(sheet, region)
                rows = []
                for r in t["rows"]:
                    rows.append("<tr>%s</tr>" % "".join("<td style=\"%s\">%s</td>" % (e(SH.cell_css(c), True), e(c.text if c else ""))
                                                          for c in r))
                body = "<table class='nbr-t'>%s</table>" % "".join(rows)
            head = "<div class='nbr-sum'>%s · %s%s</div>" % (e(os.path.basename(self.path)), e(sheet.name),
                                                                 " · " + SH.region_name(region) if region and not self.chart else "")
            html = _CSS + head + body + warn
        except (OSError, SH.SheetError) as exc:
            html = "<div class='nbr-sum' style='color:#b42318'>%s</div>" % e(str(exc))
        return {"text/html": html, SHEET_MIME: spec, "text/plain": repr(self)}


def sheet(path: str, range: Optional[str] = None, chart: Any = None, as_: str = "table") -> SheetFigure:
    """A workbook range (``"Results!A1:F30"``; empty: the print area or everything used) or chart.

    *range* can also be the name of a **named range** or an **Excel table**
    (``"Limits"``; ``"Results!Local"`` for a name that belongs to one sheet).

    *path* is relative to the notebook (``data/lab.xlsx``).  *as_*: ``"table"``
    (a Word table, up to ~400 cells) or ``"image"``.  *chart*: the chart's
    position on the sheet for Excel (1, 2, …) or its cell for PySheet (``"E1"``).
    Values are the ones saved in the workbook; nothing is recalculated.
    """
    if as_ not in ("table", "image"):
        raise ValueError("as_ must be 'table' or 'image'")
    return SheetFigure(path, range, str(chart) if chart is not None else None, as_)


def _this_notebook() -> str:
    """The notebook this code runs in: VS Code tells the kernel (``__vsc_ipynb_file__``), else the only one here."""
    try:
        from IPython import get_ipython

        ip = get_ipython()
        path = ip.user_ns.get("__vsc_ipynb_file__") if ip is not None else None
        if path and os.path.isfile(path):
            return path
    except ImportError:
        pass
    notebooks = [f for f in os.listdir(".") if f.endswith(".ipynb")]
    if len(notebooks) == 1:
        return os.path.abspath(notebooks[0])
    raise RuntimeError("cannot tell which notebook to export (%s): give it, export_report('report.ipynb')"
                       % (", ".join(notebooks) or "no notebook in this folder"))


class _Exported:
    """The result of export_report(): the files written and the export's messages, shown as links in the notebook.
    """
    def __init__(self, written, log):
        """Keep the written paths and the log lines."""
        self.written, self.log = written, log

    def __repr__(self) -> str:
        """The log lines and "Wrote <path>" lines as text."""
        return "\n".join(self.log + ["Wrote %s" % p for p in self.written])

    def _repr_html_(self) -> str:
        """The log lines and file:// links to the written files, for the notebook."""
        from urllib.parse import quote

        e = _html.escape
        log = "".join("<div class='nbr-sum'>%s</div>" % e(line) for line in self.log)
        links = "".join("<div>Wrote <a href='file:///%s'>%s</a></div>" % (quote(p.replace(os.sep, "/")), e(p))
                        for p in self.written)
        return _CSS + log + links


def export_report(notebook: Optional[str] = None, pdf: bool = False, profile: Optional[str] = None) -> _Exported:
    """Export this notebook to Word (and PDF through Word with ``pdf=True``), next to it.

    **Save the notebook first (Ctrl+S)**: the export reads the saved file, with
    the outputs as they were saved.  Put ``#| export: false`` on the cell that
    calls this, so it is not part of the report.
    """
    from .export import export

    written, log = export(notebook or _this_notebook(), None, profile, pdf=pdf)
    return _Exported(written, log)
