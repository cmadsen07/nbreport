"""Reference rewriting, insert/delete rows and columns, moving, filling, exports, saving on restrictive shares."""

import datetime as dt
import os
import zipfile

import pytest

from pysheet.core import commands as C
from pysheet.core.cell import CalcState, CellContent, CellType
from pysheet.core.refs import (
    find_references,
    has_relative_references,
    offset_transform,
    rewrite_source,
    structural_transform,
)
from pysheet.core.structure import InsertDelete, MoveCells
from pysheet.core.workbook import Workbook
from pysheet.core.worksheet import Worksheet


def V(v):
    return CellContent(CellType.VALUE, None, v)


def F(src):
    return CellContent(CellType.FORMULA, src)


@pytest.fixture
def book():
    wb = Workbook()
    stack = C.UndoStack(wb)
    sid = wb.sheets[0].id
    return wb, stack, sid


def src(wb, sid, r, c):
    cell = wb.sheets[[s.id for s in wb.sheets].index(sid)].cells.get((r, c))
    return None if cell is None else (cell.source if cell.source is not None else cell.value)


# ------------------------------------------------------------ references
def test_find_references_only_real_references():
    code = ('a = cell("B3") + sum(cells(\'A1:A10\'))\n'
            'b = sheet["C5"]; c = workbook["Data"]["D2"]\n'
            'add_checkbox("E1", link="F2")\n'
            'd = mydict["A1"]          # not a reference\n'
            'e = cell(f"A{n}")        # built at run time\n'
            'link = "A1"              # plain assignment\n'
            's = "cell(\'Z9\')"        # text, not code\n')
    found = [(lit.value, lit.chained_sheet) for lit in find_references(code)]
    assert found == [("B3", None), ("A1:A10", None), ("C5", None), ("D2", "Data"), ("E1", None), ("F2", None)]
    assert find_references("cell('A1'") == []  # incomplete code: untouched


def test_structural_and_offset_transforms():
    code = 'cell("B3") + cell("$B$3") + sum(cells("A1:A10")) + cell("Other!B3")'
    ins = rewrite_source(code, structural_transform("Sheet1", "Sheet1", "row", 2, 2))[0]
    assert ins == 'cell("B5") + cell("$B$5") + sum(cells("A1:A12")) + cell("Other!B3")'
    dele = rewrite_source(code, structural_transform("Sheet1", "Sheet1", "row", 0, -3))[0]
    assert dele == 'cell("#REF!") + cell("#REF!") + sum(cells("A1:A7")) + cell("Other!B3")'
    cols = rewrite_source('cells("B1:D1")', structural_transform("Sheet1", "Sheet1", "col", 2, -1))[0]
    assert cols == 'cells("B1:C1")'
    copied = rewrite_source('cell("B3") + cell("$B$3") + cell("B$3") + cell("$B3")', offset_transform(1, 1))[0]
    assert copied == 'cell("C4") + cell("$B$3") + cell("C$3") + cell("$B4")'
    assert rewrite_source('cell("A1")', offset_transform(-1, 0))[0] == 'cell("#REF!")'
    assert has_relative_references('cell("A1")') and not has_relative_references('cell("$A$1") + 1')
    # other sheet named in the reference
    other = rewrite_source('cell("Data!A2")', structural_transform("Data", "Sheet1", "row", 0, 1))[0]
    assert other == 'cell("Data!A3")'


# ------------------------------------------------------- insert / delete
def test_insert_rows_shifts_cells_sizes_merges_and_references(book):
    wb, stack, sid = book
    sheet = wb.sheets[0]
    stack.push(C.SetContents([((sid, 0, 0), V(1)), ((sid, 1, 0), V(2)), ((sid, 0, 1), F('cell("A1") + cell("A2")')),
                              ((sid, 5, 5), F('sum(cells("A1:A2"))'))]))
    sheet.row_heights[1] = 40
    sheet.merges = [(3, 0, 4, 1)]
    sheet.code = 'base = cell("A2")'
    cmd = stack.push(InsertDelete(sid, "row", 1, 2))
    assert src(wb, sid, 3, 0) == 2 and src(wb, sid, 1, 0) is None
    assert src(wb, sid, 0, 1) == 'cell("A1") + cell("A4")'
    assert src(wb, sid, 7, 5) == 'sum(cells("A1:A4"))'
    assert sheet.row_heights == {3: 40} and sheet.merges == [(5, 0, 6, 1)]
    assert sheet.code == 'base = cell("A4")'
    assert cmd.references_changed == 3
    stack.undo()
    assert src(wb, sid, 1, 0) == 2 and src(wb, sid, 0, 1) == 'cell("A1") + cell("A2")'
    assert sheet.row_heights == {1: 40} and sheet.merges == [(3, 0, 4, 1)] and sheet.code == 'base = cell("A2")'
    stack.redo()
    assert src(wb, sid, 3, 0) == 2


def test_delete_columns_and_cross_sheet_references(book):
    wb, stack, sid = book
    other = Worksheet("s-other", "Data")
    wb.put_sheet(other)
    stack.push(C.SetContents([((sid, 0, 0), V(1)), ((sid, 0, 2), V(3)),
                              (("s-other", 0, 0), F('cell("Sheet1!C1") + cell("A1")')),
                              ((sid, 1, 3), F('cell("B1")'))]))
    stack.push(InsertDelete(sid, "col", 1, -1))  # delete column B
    assert src(wb, sid, 0, 1) == 3
    assert src(wb, "s-other", 0, 0) == 'cell("Sheet1!B1") + cell("A1")'  # A1 on Data untouched
    assert src(wb, sid, 1, 2) == 'cell("#REF!")'


def test_insert_shifts_controls_and_chart_anchor(book):
    wb, stack, sid = book
    ctl = {"control": {"type": "checkbox", "label": "x", "link": "A3"}}
    stack.push(C.SetContents([((sid, 0, 0), CellContent(CellType.VALUE, None, True, ctl)),
                              ((sid, 4, 0), CellContent(CellType.FORMULA, "fig()", None, {"chart": {"anchor": [4, 2]}}))]))
    stack.push(InsertDelete(sid, "row", 1, 1))
    assert wb.sheets[0].cells[(0, 0)].flags["control"]["link"] == "A4"
    assert wb.sheets[0].cells[(5, 0)].flags["chart"]["anchor"] == [5, 2]


# ------------------------------------------------------------------ move
def test_move_cells_references_follow(book):
    wb, stack, sid = book
    stack.push(C.SetContents([((sid, 0, 0), V(1)), ((sid, 1, 0), V(2)), ((sid, 0, 3), F('cell("A1") + cell("A2")')),
                              ((sid, 2, 0), F('cell("A1") * 10'))]))
    cmd = stack.push(MoveCells(sid, (0, 0, 2, 0), sid, 5, 1))  # A1:A3 -> B6:B8
    assert src(wb, sid, 5, 1) == 1 and src(wb, sid, 0, 0) is None
    assert src(wb, sid, 0, 3) == 'cell("B6") + cell("B7")'
    assert src(wb, sid, 7, 1) == 'cell("B6") * 10'  # moved together with its input
    assert cmd.references_changed == 3
    stack.undo()
    assert src(wb, sid, 0, 0) == 1 and src(wb, sid, 0, 3) == 'cell("A1") + cell("A2")'


def test_move_to_other_sheet_qualifies_references(book):
    wb, stack, sid = book
    wb.put_sheet(Worksheet("s-2", "Other"))
    stack.push(C.SetContents([((sid, 0, 0), V(1)), ((sid, 0, 1), F('cell("A1") + cell("Z9")')),
                              ((sid, 3, 3), F('cell("A1")'))]))
    stack.push(MoveCells(sid, (0, 0, 0, 1), "s-2", 2, 2))
    assert src(wb, "s-2", 2, 3) == 'cell("C3") + cell("Sheet1!Z9")'
    assert src(wb, sid, 3, 3) == 'cell("Other!C3")'


def test_move_overwrites_and_rejects_outside(book):
    wb, stack, sid = book
    stack.push(C.SetContents([((sid, 0, 0), V("a")), ((sid, 3, 3), V("old"))]))
    stack.push(MoveCells(sid, (0, 0, 0, 0), sid, 3, 3))
    assert src(wb, sid, 3, 3) == "a"
    with pytest.raises(ValueError):
        MoveCells(sid, (0, 0, 0, 0), sid, -1, 0)


# ------------------------------------------------------- controller level
@pytest.fixture
def controller(tmp_path):
    from pysheet.app.controller import WorkbookController
    from pysheet.app.settings import AppSettings
    from pysheet.security.trust import TrustStore

    ctl = WorkbookController(AppSettings(str(tmp_path / "s.json")), TrustStore(str(tmp_path / "t.json")))
    yield ctl
    ctl.shutdown()


def test_fill_and_fill_selection(controller):
    wb = controller.wb
    sid = wb.sheets[0].id
    controller.set_contents([((sid, 0, 0), V(1)), ((sid, 0, 1), F('cell("A1") * 2 + cell("$A$1")'))])
    style = wb.styles.derive(0, {"bold": True})
    wb.put_style_ids([((sid, 0, 1), style)])
    controller.fill(sid, (0, 0, 0, 1), (0, 0, 3, 1), adjust=True)
    assert wb.cell((sid, 2, 1)).source == 'cell("A3") * 2 + cell("$A$1")'
    assert wb.cell((sid, 3, 0)).value == 1 and wb.cell((sid, 3, 1)).style_id == style
    controller.stack.undo()
    controller.fill(sid, (0, 1, 0, 1), (0, 1, 2, 1), adjust=False)
    assert wb.cell((sid, 2, 1)).source == 'cell("A1") * 2 + cell("$A$1")'
    keys = [(sid, r, 4) for r in range(3)]
    controller.fill_selection((sid, 0, 4), keys, '=cell("D1") + 1', adjust=True)
    assert [wb.cell(k).source for k in keys] == ['cell("D1") + 1', 'cell("D2") + 1', 'cell("D3") + 1']
    controller.fill_selection((sid, 0, 5), [(sid, 0, 5), (sid, 1, 5)], "42")
    assert wb.cell((sid, 1, 5)).value == 42
    controller.reset_sizes(sid, "row", [0])  # nothing to reset: no error, no undo step
    wb.sheets[0].row_heights[2] = 50
    controller.resize(sid, "row", {3: 60})
    controller.reset_sizes(sid, "row", [2, 3])
    assert wb.sheets[0].row_heights == {}


def test_paste_with_offset_adjusts(controller):
    wb = controller.wb
    sid = wb.sheets[0].id
    controller.set_contents([((sid, 0, 0), F('cell("B1")'))])
    _, grid = controller.copy_block(sid, (0, 0, 0, 0))
    controller.paste_block((sid, 2, 1), grid, offset=(2, 1))
    assert wb.cell((sid, 2, 1)).source == 'cell("C3")'


def test_structural_edit_recalculates(controller):
    wb = controller.wb
    sid = wb.sheets[0].id
    controller.trust()
    controller.set_contents([((sid, 0, 0), V(2)), ((sid, 1, 0), V(3)), ((sid, 2, 0), F('cell("A1") * cell("A2")'))])
    controller.engine.initialize()
    assert controller.engine.wait_idle(30)
    assert wb.cell((sid, 2, 0)).value == 6
    controller.insert_lines(sid, "row", 1, 1)
    assert wb.cell((sid, 3, 0)).source == 'cell("A1") * cell("A3")'
    assert controller.engine.wait_idle(30)
    assert wb.cell((sid, 3, 0)).value == 6 and wb.cell((sid, 3, 0)).state is CalcState.FRESH
    controller.set_contents([((sid, 2, 0), V(10))])
    assert controller.engine.wait_idle(30)
    assert wb.cell((sid, 3, 0)).value == 20
    controller.delete_lines(sid, "row", 0, 1)
    assert controller.engine.wait_idle(30)
    assert wb.cell((sid, 2, 0)).error is not None  # its input A1 was deleted: #REF!
    controller.stack.undo()
    assert controller.engine.wait_idle(30)
    assert wb.cell((sid, 3, 0)).value == 20


# --------------------------------------------------------------- exports
def _sample_book():
    wb = Workbook()
    sid = wb.sheets[0].id
    wb.put_contents([((sid, 0, 0), V("Name")), ((sid, 0, 1), V(3.25)), ((sid, 1, 0), V(True)),
                     ((sid, 1, 1), V(dt.date(2026, 11, 13))), ((sid, 2, 0), F('cell("B1") * 2')),
                     ((sid, 3, 0), CellContent(CellType.LATEX, r"\frac{a}{b}")), ((sid, 4, 0), F("1/0"))])
    wb.put_result((sid, 2, 0), 6.5, None, CalcState.FRESH)
    wb.put_result((sid, 4, 0), None, {"kind": "exception", "message": "ZeroDivisionError: division by zero"}, CalcState.ERROR)
    style = wb.styles.derive(0, {"bold": True, "background": "#ffff00", "number_format": ",.2f"})
    wb.put_style_ids([((sid, 0, 1), style)])
    wb.put_merges(sid, [(5, 0, 5, 2)])
    wb.sheets[0].col_widths[0] = 150
    return wb, sid


def test_export_csv(tmp_path):
    from pysheet.persistence.export import export_csv

    wb, sid = _sample_book()
    path = str(tmp_path / "out.csv")
    export_csv(wb, sid, path, delimiter=";", decimal=",")
    text = open(path, encoding="utf-8-sig").read().splitlines()
    assert text[:5] == ["Name;3,25", "TRUE;2026-11-13", "6,5", "\\frac{a}{b}", "#ERROR: ZeroDivisionError: division by zero"]
    export_csv(wb, sid, path, formatted=True)
    assert open(path, encoding="utf-8-sig").read().splitlines()[0] == "Name,3.25"


def test_export_xlsx_is_valid(tmp_path):
    from pysheet.persistence.export import excel_number_format, export_xlsx

    wb, sid = _sample_book()
    path = str(tmp_path / "out.xlsx")
    export_xlsx(wb, path)
    with zipfile.ZipFile(path) as zf:
        assert "xl/worksheets/sheet2.xml" in zf.namelist()  # the code sheet
    openpyxl = pytest.importorskip("openpyxl")
    book = openpyxl.load_workbook(path)
    ws = book.worksheets[0]
    assert ws["A1"].value == "Name" and ws["B1"].value == 3.25 and ws["A2"].value is True
    assert ws["B2"].value == dt.datetime(2026, 11, 13) and ws["A3"].value == 6.5
    assert ws["B1"].font.b and ws["B1"].number_format == "#,##0.00" and ws["B1"].fill.fgColor.rgb == "FFFFFF00"
    assert str(list(ws.merged_cells.ranges)[0]) == "A6:C6"
    code = book["PySheet code"]
    assert [c.value for c in code[2]] == ["Sheet1", "A3", "Formula", 'cell("B1") * 2']
    assert excel_number_format("%Y-%m-%d %H:%M") == "yyyy-mm-dd hh:mm" and excel_number_format(".1%") == "0.0%"


def test_export_html_standalone(tmp_path):
    from pyshared.kernel.values import ImageValue
    from pysheet.persistence.export import export_html

    wb, sid = _sample_book()
    png = bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010806000000"
                        "1f15c4890000000d49444154789c6360000002000154a24f5d0000000049454e44ae426082")
    wb.put_contents([((sid, 6, 0), V(ImageValue(png, "png", 1, 1)))])
    path = str(tmp_path / "out.html")
    export_html(wb, path, title="Test & <b>")
    page = open(path, encoding="utf-8").read()
    assert "<title>Test &amp; &lt;b&gt;</title>" in page
    assert "data:image/png;base64," in page and "title='=cell(&quot;B1&quot;) * 2'" in page
    assert "colspan='3'" in page and "#ERROR: ZeroDivisionError" in page
    assert "http" not in page.replace("http://www.w3.org", "")  # nothing loaded from the net


# --------------------------------------------------------------- saving
def test_save_falls_back_when_replace_is_denied(tmp_path, monkeypatch):
    """Network shares that allow writing but not replacing files."""
    from pysheet.persistence import workbook_file as wf

    wb, sid = _sample_book()
    path = str(tmp_path / "Book.pysheet")
    wf.save_workbook(wb, path, keep_backup=False)         # first save: plain rename
    real_replace = os.replace

    calls = []

    def deny_existing(src, dst):
        # no delete right: an existing file can be neither renamed nor replaced
        calls.append((os.path.basename(src), os.path.basename(dst)))
        if os.path.exists(dst) or not os.path.basename(src).startswith(".~"):
            raise PermissionError(13, "Access is denied", src)
        return real_replace(src, dst)

    monkeypatch.setattr(wf.os, "replace", deny_existing)
    wb.put_contents([((sid, 0, 0), V("changed"))])
    wf.save_workbook(wb, path, keep_backup=True)
    again = wf.load_workbook(path)
    assert again.sheets[0].cells[(0, 0)].value == "changed"
    assert wf.load_workbook(path + ".bak").sheets[0].cells[(0, 0)].value == "Name"
    assert any(dst == "Book.pysheet" for _, dst in calls)  # the normal path was tried first
    calls.clear()
    wb.put_contents([((sid, 0, 0), V("third"))])
    wf.save_workbook(wb, path, keep_backup=True)          # remembered: no rename attempts
    assert calls == [] and wf.load_workbook(path).sheets[0].cells[(0, 0)].value == "third"
    leftovers = [n for n in os.listdir(tmp_path) if n.startswith(".~")]
    assert leftovers == []
