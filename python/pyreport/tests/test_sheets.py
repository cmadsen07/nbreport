"""Sheet figures (M8): reading workbooks, addresses, renders, values for code, export, the window."""

import datetime as dt
import json
import os
import sys
import zipfile

import pytest

pytest.importorskip("openpyxl")

from pyreport import sheets as SH
from pyreport.app import workbooks as W
from pyreport.kernel.data import DataContext, DataError
from pyreport.kernel.session import NotebookSession
from pyreport.model.document import ReportDocument
from pyreport.persistence.bundle import load_bundle, new_bundle, save_bundle

import sheetgen

XLSX = sheetgen.xlsx_bytes()


# ----------------------------------------------------------------- reading

def test_xlsx_values_formats_styles():
    book = SH.load_book(XLSX, "xlsx")
    s = book.sheet("results")  # case does not matter
    text = {SH.cell_name(*k): c.text for k, c in s.cells.items()}
    assert text["A1"] == "Parameter" and text["B2"] == "19.63" and text["B3"] == "-14.20"
    assert text["B7"] == "2026-11-20" and text["A9"] == "All values at 25 °C"
    head = s.cells[(0, 0)].style
    assert head["bold"] and head["color"] == "#ffffff" and head["background"] == "#1f4e79"
    assert head["border_bottom"] == "medium #000000"
    assert s.cells[(1, 1)].number and s.cells[(1, 1)].value == 19.634
    assert s.merges == [(8, 0, 8, 2)] and s.print_area == (0, 0, 4, 2)
    assert s.col_px(0) == int(18 * 7 + 5)
    # B8 is a formula openpyxl wrote without a cached value: counted, and warned about
    assert s.uncalculated == 1 and book.warnings and "cached value" in book.warnings[0]
    assert [(c.key, c.title, c.anchor, c.png) for c in s.charts] == [("1", "Gain chart", (1, 4), None)]
    assert [x["name"] for x in SH.describe(book)] == ["Results", "Raw data"]


def test_pysheet_cached_values_and_charts():
    book = SH.load_book(sheetgen.pysheet_bytes(), "pysheet")
    s = book.sheet()
    assert s.name == "Budget" and not book.warnings
    assert s.cells[(3, 1)].text == "200.50" and s.cells[(3, 1)].value == 200.5
    assert s.cells[(0, 0)].style == {"bold": True, "background": "#ddeeff"}
    assert s.merges == [(5, 0, 5, 1)]
    assert [(c.key, c.title, c.width, bool(c.png)) for c in s.charts] == [("E1", "Costs", 200, True)]
    assert (0, 4) not in s.cells  # the chart's cell is not drawn in the grid

    stale = SH.load_book(sheetgen.pysheet_bytes(uncalculated=True), "pysheet")
    assert stale.uncalculated == 2 and "recalculate" in stale.warnings[0]
    assert stale.sheet().charts[0].png is None
    r = SH.render_html(stale, None, "E1")
    assert "not calculated" in r["html"] and any("no picture" in w for w in r["warnings"])


def test_bad_workbooks():
    with pytest.raises(SH.SheetError):
        SH.load_book(b"not a zip", "xlsx")
    with pytest.raises(SH.SheetError):
        SH.load_book(b"not a zip", "pysheet")
    with pytest.raises(SH.SheetError):
        SH.load_book(XLSX, "csv")


def test_addresses():
    book = SH.load_book(XLSX, "xlsx")
    assert SH.split_sheet("'Raw data'!A1:B3") == ("Raw data", "A1:B3")
    assert SH.split_sheet("'It''s'!B2") == ("It's", "B2")
    assert SH.split_sheet("B2:C4") == (None, "B2:C4")
    assert SH.split_sheet("Results") == ("Results", "")
    assert SH.resolve(book, "'Raw data'!B3:A1") == (book.sheet("Raw data"), (0, 0, 2, 1))
    assert SH.resolve(book, "Results")[1] == (0, 0, 4, 2)      # the print area
    assert SH.resolve(book, "Raw data")[1] == (0, 0, 29, 1)    # everything used
    assert SH.resolve(book, None)[0].name == "Results"
    assert SH.quote_sheet("Raw data") == "'Raw data'" and SH.quote_sheet("Results") == "Results"
    assert SH.quote_sheet("B2") == "'B2'"
    with pytest.raises(SH.SheetError):
        SH.resolve(book, "Nope!A1")
    with pytest.raises(SH.SheetError):
        SH.parse_cell("A0")


@pytest.mark.parametrize("value,fmt,shown", [
    (1234.5, "#,##0", "1,235"), (-3.14159, "0.00", "-3.14"), (0.5, "0%", "50%"), (5, "0.000", "5.000"),
    (12.0, "General", "12"), (0.1 + 0.2, "General", "0.3"), (1e-20, "General", "1E-20"),
    (-5, "0.00;[Red](0.00)", "(5.00)"), (0, '0.0;-0.0;"zero"', "zero"), (1500, '#,##0,"k"', "2k"),
    (7, "000", "007"), (0.000123, "0.00E+00", "1.23E-04"), (19.634, '0.0" dB"', "19.6 dB"),
    (2.5, "#.##", "2.5"), (3, "[$€-407] #,##0.00", "€ 3.00"), (True, "General", "TRUE"),
    (dt.datetime(2026, 3, 4, 14, 5), "dd.mm.yyyy hh:mm", "04.03.2026 14:05"),
    (dt.datetime(2026, 3, 4), "d mmm yy", "4 Mar 26"), ("text", "0.00", "text"),
])
def test_number_formats(value, fmt, shown):
    assert SH.format_excel(value, fmt) == shown


def test_render_outlines_the_range():
    book = SH.load_book(XLSX, "xlsx")
    r = SH.render_html(book, "Results!B2:C3")
    assert r["scroll"] == [1, 1] and r["sheet"] == "Results"
    html = r["html"]
    assert html.count("data-anchor") == 1 and "inset 0 2px 0" in html and "pr-out" in html
    assert "<th>A</th>" in html and "colspan='3'" in html
    assert "Gain chart (at E2): no picture" in html  # charts listed under the grid
    chart = SH.render_html(book, "Results", "1")
    assert "Excel draws Excel charts" in chart["html"] and chart["scroll"] is None
    with pytest.raises(SH.SheetError):
        SH.render_html(book, "Results", "7")


def test_render_png_and_range_table():
    book = SH.load_book(XLSX, "xlsx")
    s = book.sheet()
    t = SH.range_table(s, (0, 0, 8, 2))
    assert len(t["rows"]) == 9 and t["merges"] == [(8, 0, 8, 2)] and t["widths"][0] == 131
    png = SH.render_png(s, (0, 0, 4, 2), scale=2)
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    w, h = SH._png_size(png)
    assert w == 2 * sum(SH.range_table(s, (0, 0, 4, 2))["widths"]) + 2 and h > 100


def test_values_are_json():
    v = SH.values(SH.load_book(XLSX, "xlsx"))
    assert v["Results"]["B2"] == 19.634 and v["Results"]["B7"] == "2026-11-20T00:00:00"
    assert "B8" not in v["Results"]  # no cached value
    json.dumps(v)


# ----------------------------------------------------------------- the bundle side

def bundle_with(md_tpl, **workbooks):
    b = new_bundle()
    ids = {k: b.add_workbook(data, name) for k, (name, data) in workbooks.items()}
    b.document, _ = ReportDocument.from_markdown(md_tpl.format(**ids), b.document.id)
    return b, ids


FIGS = """---
title: T
docno: D
---

::: sheet {{#tbl:res src=workbook:{x} range="Results!A1:C5"}}
Results.
:::

::: sheet {{#fig:cost src=workbook:{p} range=Budget as=image chart=E1}}
Costs.
:::

::: sheet {{#fig:all src=workbook:{x} range="'Raw data'!A1:B30" as=image}}
Raw data.
:::
"""


def test_renders_signature_and_chart_cache():
    b, ids = bundle_with(FIGS, x=("lab.xlsx", XLSX), p=("budget.pysheet", sheetgen.pysheet_bytes()))
    cache = W.BookCache()
    r = W.renders(b, cache)
    assert set(r) == {"tbl:res", "fig:cost", "fig:all"}
    assert r["tbl:res"]["title"] == "lab.xlsx · Results" and not r["tbl:res"]["chart"]
    assert r["fig:cost"]["chart"] and "<img" in r["fig:cost"]["html"]
    sig = W.signature(b)
    assert not W.has_chart_images(b, ids["x"])
    assert W.store_chart_images(b, ids["x"], XLSX, {"1-1": sheetgen_png()})
    assert W.has_chart_images(b, ids["x"]) and W.signature(b) != sig
    assert cache.get(b, ids["x"]).sheet().charts[0].png is not None
    assert not W.store_chart_images(b, ids["x"], b"other content", {})  # the workbook changed meanwhile
    # the chart pictures are saved with the bundle and dropped when the workbook changes
    b2, _ = load_bundle(save_tmp(b))
    assert W.has_chart_images(b2, ids["x"])
    b2.workbooks[ids["x"]].data = sheetgen.xlsx_bytes(chart=False)
    assert not W.has_chart_images(b2, ids["x"])
    W.drop_renders(b2, ids["x"])
    assert not [n for n in b2.renders if ids["x"] in n]


def sheetgen_png():
    from pyreport.pictures import blank_png

    return blank_png(300, 200)


def save_tmp(b):
    import tempfile

    fd, path = tempfile.mkstemp(suffix=".pyreport")
    os.close(fd)
    save_bundle(b, path)
    return path


def test_big_table_warns():
    b, _ = bundle_with('::: sheet {{#tbl:big src=workbook:{x} range="\'Raw data\'!A1:B30"}}\n:::\n',
                       x=("lab.xlsx", sheetgen.xlsx_bytes()))
    assert not any("too many" in w for w in W.renders(b, W.BookCache())["tbl:big"]["warnings"])
    b, _ = bundle_with('::: sheet {{#tbl:big src=workbook:{x} range="\'Raw data\'!A1:Z30"}}\n:::\n',
                       x=("lab.xlsx", sheetgen.xlsx_bytes()))
    assert any("780 cells" in w for w in W.renders(b, W.BookCache())["tbl:big"]["warnings"])


# ----------------------------------------------------------------- values for code

def test_kernel_workbook(tmp_path):
    from pyreport.app.datafiles import DataFiles

    b, ids = bundle_with(FIGS, x=("lab.xlsx", XLSX), p=("budget.pysheet", sheetgen.pysheet_bytes()))
    books = W.kernel_workbooks(b, W.BookCache())
    assert {"tbl:res", "fig:cost", "fig:all", "lab.xlsx", "lab", "budget.pysheet", "budget"} <= set(books)
    assert books["tbl:res"]["sheet"] == "Results" and books["tbl:res"]["range"] == "A1:C5"
    df = DataFiles()
    try:
        ctx_msg = df.context(b, lambda n: None, books)
        paths = {v["path"] for v in ctx_msg["workbooks"].values()}
        assert len(paths) == 2  # one file per workbook content
        ctx = DataContext()
        ctx.update(ctx_msg)
        wb = ctx.workbook("tbl:res")
        assert wb["B2"] == 19.634 and wb["Results!A3"] == "Return loss" and wb["'Raw data'!B2"] == pytest.approx(0.04)
        assert wb["Z99"] is None and wb.sheets == ["Results", "Raw data"]
        assert ctx.workbook("LAB").file == "lab.xlsx"
        t = wb.table()
        rows = t.values.tolist() if hasattr(t, "values") else t[1:]
        assert rows[0][:2] == ["Gain", 19.634] and len(rows) == 4
        rng = wb.range("A2:B3")
        assert (rng.values.tolist() if hasattr(rng, "values") else rng) == [["Gain", 19.634], ["Return loss", -14.2]]
        assert ctx.workbook("budget")["B4"] == 200.5
        with pytest.raises(DataError, match="no workbook"):
            ctx.workbook("nope")
        with pytest.raises(DataError, match="no sheet"):
            wb["Other!A1"]
        with pytest.raises(DataError, match="cell address"):
            wb["A1B"]
        # through the session, as code in a document uses it
        sent = []
        s = NotebookSession(lambda h, b=None: sent.append(h))
        s.handle(ctx_msg, [])
        s.handle({"type": "run", "exec_id": "e", "block_id": "code:x",
                  "code": "w = workbook('tbl:res')\nw['B2'], w['Results!C2']"}, [])
        assert [h["item"] for h in sent if h["type"] == "output"] == [{"type": "text", "text": "(19.634, 'dB')"}]
    finally:
        df.cleanup()


# ----------------------------------------------------------------- export

def test_export_tables_charts_pictures(tmp_path):
    pytest.importorskip("docx")
    from pyreport.export.docx_writer import export_docx
    from pyreport.export.sample_template import build_sample_template

    prof = build_sample_template(str(tmp_path / "t.dotx"))
    b, ids = bundle_with(FIGS, x=("lab.xlsx", XLSX), p=("budget.pysheet", sheetgen.pysheet_bytes()))
    out = str(tmp_path / "r.docx")
    log = export_docx(b, prof, out)
    z = zipfile.ZipFile(out)
    xml = z.read("word/document.xml").decode("utf-8")
    assert not log.errors
    assert "Parameter" in xml and "19.63" in xml and 'w:fill="1F4E79"' in xml and 'w:color w:val="FFFFFF"' in xml
    assert '<w:tblLayout w:type="fixed"/>' in xml
    assert len([n for n in z.namelist() if n.startswith("word/media/")]) == 2  # the chart and the big range
    assert "SEQ Table" in xml and "SEQ Figure" in xml
    assert any("cached value" in w for w in log.warnings)  # B8 of lab.xlsx
    # merged cells become gridSpan; a range with cell borders keeps them instead of the table style
    b2, _ = bundle_with('::: sheet {{src=workbook:{x} range="Results!A8:C9"}}\n:::\n', x=("lab.xlsx", XLSX))
    export_docx(b2, prof, str(tmp_path / "m.docx"))
    xml2 = zipfile.ZipFile(str(tmp_path / "m.docx")).read("word/document.xml").decode("utf-8")
    assert '<w:gridSpan w:val="3"/>' in xml2 and "All values at 25" in xml2


def test_export_missing_chart_picture_warns(tmp_path):
    pytest.importorskip("docx")
    from pyreport.export.docx_writer import export_docx
    from pyreport.export.sample_template import build_sample_template

    prof = build_sample_template(str(tmp_path / "t.dotx"))
    b, _ = bundle_with('::: sheet {{#fig:g src=workbook:{x} range=Results as=image chart=1}}\nGain.\n:::\n',
                       x=("lab.xlsx", XLSX))
    log = export_docx(b, prof, str(tmp_path / "r.docx"))
    assert any("has no picture" in w for w in log.warnings)


@pytest.mark.skipif(os.environ.get("PYREPORT_TEST_EXCEL") != "1", reason="set PYREPORT_TEST_EXCEL=1 to use Excel")
def test_excel_draws_charts():
    from pyreport.export.excel_charts import excel_available, export_in_helper

    assert excel_available()
    pictures = export_in_helper(XLSX)
    assert list(pictures) == ["1-1"] and pictures["1-1"][:4] == b"\x89PNG"


# ----------------------------------------------------------------- in the window

pytest.importorskip("PySide6.QtWebEngineWidgets")

from PySide6.QtWidgets import QDialog, QMessageBox  # noqa: E402

from test_gui import js, wait_until  # noqa: E402
from test_measure import show, win  # noqa: E402,F401  (fixture)


def figure(win):
    return next(b for b in win.ctl.document.doc["content"] if b["type"] == "sheetFigure")


def test_insert_edit_and_render(win, monkeypatch):
    show(win, "Text\n")
    win.sheets.excel_charts = lambda data: {"1-1": sheetgen_png()}  # stands in for Excel

    def fake_insert(dlg):
        assert dlg.sheet.count() == 2 and dlg.range.text() == ""
        dlg.range.setText("a1:c3")
        dlg.caption.setText("Lab results")
        dlg.label.setText("tbl:lab")
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(win, "_exec_dialog", fake_insert)
    win.sheets.insert_bytes("lab.xlsx", XLSX)
    wait_until(lambda: any(b["type"] == "sheetFigure" for b in win.ctl.document.doc["content"]))
    f = figure(win)
    assert f["attrs"]["id"] == "tbl:lab" and f["attrs"]["range"] == "Results!A1:C3" and f["attrs"]["as"] == "table"
    assert f["content"][0]["content"][0]["text"] == "Lab results"
    assert win.ctl.dirty
    # the editor shows the rendered sheet with the range outlined
    wait_until(lambda: js(win, "document.querySelectorAll('.pr-sheet-frame td').length") > 20)
    assert js(win, "document.querySelectorAll('.pr-sheet-frame [data-anchor]').length") == 1
    assert "lab.xlsx · Results" in js(win, "document.querySelector('.pr-sheet-title').textContent")
    # Excel's chart picture arrives in the background
    wait_until(lambda: W.has_chart_images(win.ctl.bundle, f["attrs"]["src"][9:]))
    wait_until(lambda: js(win, "document.querySelectorAll('.pr-sheet-charts img').length") == 1)

    def fake_edit(dlg):
        assert dlg.range.text() == "A1:C3" and not dlg.new
        dlg.chart_btn.setChecked(True)
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(win, "_exec_dialog", fake_edit)
    js(win, "document.querySelector('.pr-sheetFigure .pr-figure-body').dispatchEvent(new MouseEvent('dblclick', {bubbles: true}))")
    wait_until(lambda: figure(win)["attrs"]["extra"].get("chart") == "1")
    f = figure(win)
    assert f["attrs"]["as"] == "image" and f["attrs"]["range"] == "Results" and f["attrs"]["id"] == "tbl:lab"
    wait_until(lambda: js(win, "document.querySelectorAll('.pr-sheet-chart-frame img').length") == 1)


def test_edit_outside_copies_saves_back(win, monkeypatch, tmp_path):
    show(win, "Text\n")
    monkeypatch.setattr(win, "_exec_dialog", lambda dlg: QDialog.DialogCode.Accepted)
    win.sheets.excel_charts = lambda data: {}
    win.sheets.insert_bytes("lab.xlsx", sheetgen.xlsx_bytes(chart=False))
    wait_until(lambda: any(b["type"] == "sheetFigure" for b in win.ctl.document.doc["content"]))
    bid = figure(win)["attrs"]["id"]
    wid = figure(win)["attrs"]["src"][9:]
    launched = []
    win.sheets.launcher = lambda path, ext: launched.append((path, ext))
    win.sheets.request("sheet_edit:" + bid)  # the figure's "Edit workbook" button
    assert len(launched) == 1 and launched[0][1] == "xlsx" and os.path.isfile(launched[0][0])
    path = launched[0][0]
    # "Excel" saves a changed workbook: the watcher copies it back and the render follows
    import openpyxl

    wb = openpyxl.load_workbook(path)
    wb["Results"]["A2"] = "Gain (changed)"
    wb.save(path)
    wait_until(lambda: SH.load_book(win.ctl.bundle.workbooks[wid].data, "xlsx").sheet().cells[(1, 0)].text
               == "Gain (changed)", 10)
    wait_until(lambda: "Gain (changed)" in js(win, "document.querySelector('.pr-sheet-frame').textContent"))
    assert wid in win.ctl.bundle.workbooks and win.ctl.dirty
    # closing asks while the workbook is open outside
    asked = []
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: asked.append(a[2]) or QMessageBox.StandardButton.Cancel)
    assert not win._confirm_discard()
    assert "may still be open" in asked[0]
    folder = win.sheets.editing[wid].folder
    win.sheets.stop_editing()
    assert not os.path.exists(folder)


def test_kernel_reads_the_figure(win):
    show(win, "Text\n")
    wid = win.ctl.bundle.add_workbook(XLSX, "lab.xlsx")
    show_md = ('::: sheet {#tbl:lab src=workbook:%s range="Results!A1:C5"}\nLab.\n:::\n\n'
               '```python {#code:w}\nworkbook("tbl:lab")["B2"] * 2\n```\n' % wid)
    data = win.ctl.bundle.workbooks[wid]
    show(win, show_md)
    win.ctl.bundle.workbooks[wid] = data  # the new controller keeps the same embedded workbook
    win.sheets.refresh(force=True)
    win.kernel.run_blocks(["code:w"])
    wait_until(lambda: win.ctl.bundle.outputs.get("code:w") is not None, 60)
    assert win.ctl.bundle.outputs["code:w"].data["items"][0] == {"type": "text", "text": "39.268"}
