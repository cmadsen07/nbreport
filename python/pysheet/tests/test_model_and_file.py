import datetime as dt
import io
import json
import os
import zipfile

import numpy as np
import pandas as pd
import pytest

from pysheet.core import commands as C
from pysheet.core.cell import CalcState, CellContent, CellType
from pysheet.core.parsing import edit_text, parse_input
from pysheet.core.workbook import Workbook
from pysheet.core.worksheet import Worksheet
from pysheet.kernel.addressing import AddressError, col_to_letters, letters_to_col, parse_ref
from pyshared.kernel.values import OpaqueValue
from pysheet.persistence.workbook_file import WorkbookFileError, load_workbook, save_workbook
from pysheet.security.trust import TrustStore, fingerprint


def k(wb, ref, sheet=None):
    return wb.key(ref, sheet)


# --------------------------------------------------------------- addressing
def test_column_letters_roundtrip():
    for i in (0, 25, 26, 51, 52, 701, 702, 16383):
        assert letters_to_col(col_to_letters(i)) == i
    assert col_to_letters(27) == "AB"


def test_parse_ref_variants():
    assert parse_ref("A1") == (None, 0, 0, 0, 0)
    assert parse_ref("B3:A1") == (None, 0, 0, 2, 1)
    assert parse_ref("Sheet2!C4").sheet == "Sheet2"
    assert parse_ref("'My ''x'' sheet'!A1:B2").sheet == "My 'x' sheet"
    assert parse_ref("$A$1") == (None, 0, 0, 0, 0)
    with pytest.raises(AddressError):
        parse_ref("A0")
    with pytest.raises(AddressError):
        parse_ref("1A")


# ------------------------------------------------------------------ parsing
@pytest.mark.parametrize("text,expected", [
    ("42", 42), ("-1.5e3", -1500.0), ("true", True), ("hello", "hello"),
    ("2026-11-12", dt.date(2026, 11, 12)), ("[1, 2]", [1, 2]), ("{'a': 1}", {"a": 1}),
    ("'42", "42"), ("", None),
])
def test_parse_input_values(text, expected):
    content = parse_input(text)
    assert content.kind is CellType.VALUE
    assert content.value == expected


def test_parse_formula_and_edit_text_roundtrip():
    c = parse_input('= cell("A1") * 2')
    assert c.kind is CellType.FORMULA and c.source == 'cell("A1") * 2'
    assert edit_text(c) == '=cell("A1") * 2'
    assert edit_text(CellContent(CellType.VALUE, value="42")) == "'42"
    assert parse_input(edit_text(CellContent(CellType.VALUE, value="42"))).value == "42"


# -------------------------------------------------------------- model + undo
def test_sparse_storage_and_undo_redo():
    wb = Workbook()
    stack = C.UndoStack(wb)
    sid = wb.sheets[0].id
    stack.push(C.SetContents([((sid, 0, 0), parse_input("10")), ((sid, 1, 0), parse_input("=cell('A1')"))]))
    assert wb.cell((sid, 0, 0)).value == 10
    assert wb.cell((sid, 1, 0)).state is CalcState.PENDING
    stack.push(C.SetContents([((sid, 0, 0), CellContent.blank())]))
    assert wb.cell((sid, 0, 0)) is None  # empty cells are not stored
    stack.undo()
    assert wb.cell((sid, 0, 0)).value == 10
    stack.undo()
    assert wb.cell((sid, 1, 0)) is None
    stack.redo()
    assert wb.cell((sid, 1, 0)).source == "cell('A1')"


def test_styles_are_interned_and_undoable():
    wb = Workbook()
    stack = C.UndoStack(wb)
    sid = wb.sheets[0].id
    keys = [(sid, r, 0) for r in range(100)]
    stack.push(C.SetStyle(keys, {"bold": True, "color": "#F00"}))
    assert len(wb.styles) == 2
    assert wb.style_of((sid, 5, 0)).color == "#ff0000"
    stack.undo()
    assert wb.cell((sid, 5, 0)) is None


def test_merge_clears_hidden_content_and_undo_restores():
    wb = Workbook()
    stack = C.UndoStack(wb)
    sid = wb.sheets[0].id
    stack.push(C.SetContents([((sid, 0, 0), parse_input("a")), ((sid, 0, 1), parse_input("b"))]))
    stack.push(C.Merge(sid, (0, 0, 1, 1)))
    assert wb.sheets[0].merges == [(0, 0, 1, 1)]
    assert wb.cell((sid, 0, 1)) is None
    stack.undo()
    assert wb.sheets[0].merges == []
    assert wb.cell((sid, 0, 1)).value == "b"


def test_sheet_commands():
    wb = Workbook()
    stack = C.UndoStack(wb)
    stack.push(C.AddSheet(Worksheet("s-two", "Data")))
    with pytest.raises(ValueError):
        stack.push(C.AddSheet(Worksheet("s-three", "data")))
    stack.push(C.RenameSheet("s-two", "Measurements"))
    assert wb["measurements"].id == "s-two"
    stack.push(C.MoveSheet("s-two", 0))
    assert wb.sheets[0].id == "s-two"
    stack.push(C.RemoveSheet("s-two"))
    assert len(wb.sheets) == 1
    stack.undo()
    assert wb.sheets[0].name == "Measurements"
    with pytest.raises(ValueError):
        C.RenameSheet("s-two", "bad/name")


def test_clean_state_tracking():
    wb = Workbook()
    stack = C.UndoStack(wb)
    sid = wb.sheets[0].id
    assert stack.is_clean
    stack.push(C.SetContents([((sid, 0, 0), parse_input("1"))]))
    assert not stack.is_clean
    stack.mark_clean()
    stack.undo()
    assert not stack.is_clean
    stack.redo()
    assert stack.is_clean
    stack.undo()
    stack.push(C.SetContents([((sid, 0, 0), parse_input("2"))]))
    assert not stack.is_clean


# ---------------------------------------------------------------- file format
def _sample_workbook():
    wb = Workbook()
    stack = C.UndoStack(wb)
    s1 = wb.sheets[0].id
    stack.push(C.AddSheet(Worksheet("s-meas", "Measurements")))
    df = pd.DataFrame({"f": [1.0, 2.0], "name": ["a", None]})
    stack.push(C.SetContents([
        ((s1, 0, 0), parse_input("10")),
        ((s1, 1, 0), parse_input("hello")),
        ((s1, 2, 0), parse_input("=cell('A1') * 2")),
        ((s1, 3, 0), CellContent(CellType.VALUE, value=np.linspace(0, 1, 5))),
        ((s1, 4, 0), CellContent(CellType.VALUE, value=df)),
        ((s1, 5, 0), CellContent(CellType.SCRIPT, "sheet['A1'] = 1")),
        ((s1, 6, 0), CellContent(CellType.LATEX, r"Z_{in} = R + jX")),
        (("s-meas", 0, 0), CellContent(CellType.VALUE, value=dt.datetime(2026, 11, 12, 10, 30))),
    ]))
    stack.push(C.SetStyle([(s1, 0, 0)], {"bold": True, "number_format": ".2f"}))
    stack.push(C.Merge(s1, (10, 0, 11, 2)))
    stack.push(C.Resize(s1, "col", {0: 150}))
    stack.push(C.SetCode("global", None, "def db(x):\n    return 20 * x\n"))
    stack.push(C.SetCode("sheet", s1, "K = 3\n"))
    stack.push(C.SetCode("module", "rfutils", "def gain(a, b):\n    return b - a\n"))
    # pretend the engine computed a result + a spill
    wb.put_result((s1, 2, 0), 20, None, CalcState.FRESH)
    stack.push(C.SetContents([((s1, 0, 5), parse_input("=spill([[1, 2], [3, 4]])"))]))
    wb.put_result((s1, 0, 5), 1, None, CalcState.FRESH)
    wb.put_spill((s1, 0, 5), (0, 5, 1, 6), [[1, 2], [3, 4]])
    stack.push(C.SetContents([((s1, 8, 0), parse_input("=object()"))]))
    wb.put_result((s1, 8, 0), OpaqueValue("builtins.object", "<object>"), None, CalcState.FRESH)
    return wb


def test_save_load_roundtrip(tmp_path):
    wb = _sample_workbook()
    path = str(tmp_path / "book.pysheet")
    save_workbook(wb, path)
    wb2 = load_workbook(path)
    s1 = wb2.sheets[0]
    assert wb2.id == wb.id
    assert [s.name for s in wb2.sheets] == ["Sheet1", "Measurements"]
    assert s1.get(0, 0).value == 10
    assert wb2.styles.get(s1.get(0, 0).style_id).bold is True
    f = s1.get(2, 0)
    assert f.kind is CellType.FORMULA and f.value == 20 and f.state is CalcState.CACHED
    np.testing.assert_array_equal(s1.get(3, 0).value, np.linspace(0, 1, 5))
    pd.testing.assert_frame_equal(s1.get(4, 0).value, wb.sheets[0].get(4, 0).value)
    assert s1.get(5, 0).kind is CellType.SCRIPT
    assert s1.get(6, 0).source == r"Z_{in} = R + jX"
    assert wb2.sheets[1].get(0, 0).value == dt.datetime(2026, 11, 12, 10, 30)
    assert s1.merges == [(10, 0, 11, 2)]
    assert s1.col_widths == {0: 150}
    assert wb2.global_code.startswith("def db")
    assert s1.code == "K = 3\n"
    assert wb2.modules["rfutils"].startswith("def gain")
    assert s1.spill_regions == {(0, 5): (0, 5, 1, 6)}
    assert s1.display_value(1, 6) == (True, 4)
    assert isinstance(s1.get(8, 0).value, OpaqueValue)
    assert fingerprint(wb2) == fingerprint(wb)


def test_save_is_atomic_and_keeps_original_on_failure(tmp_path, monkeypatch):
    wb = _sample_workbook()
    path = str(tmp_path / "book.pysheet")
    save_workbook(wb, path)
    before = open(path, "rb").read()
    import pysheet.persistence.workbook_file as wf

    monkeypatch.setattr(wf, "load_workbook", lambda p: (_ for _ in ()).throw(WorkbookFileError("validation failed")))
    with pytest.raises(WorkbookFileError):
        save_workbook(wb, path)
    assert open(path, "rb").read() == before
    assert [n for n in os.listdir(tmp_path) if n.endswith(".tmp")] == []


def _write_zip(path, members):
    with zipfile.ZipFile(path, "w") as zf:
        for name, data in members.items():
            zf.writestr(name, data)


def test_rejects_path_traversal_and_unknown_members(tmp_path):
    wb = _sample_workbook()
    good = str(tmp_path / "good.pysheet")
    save_workbook(wb, good)
    with zipfile.ZipFile(good) as zf:
        members = {n: zf.read(n) for n in zf.namelist()}
    for evil in ("../evil.py", "python/../../x.py", "sheets/x.pickle", "/abs.json"):
        bad = dict(members)
        bad[evil] = b"x"
        p = str(tmp_path / "bad.pysheet")
        _write_zip(p, bad)
        with pytest.raises(WorkbookFileError):
            load_workbook(p)


def test_rejects_pickle_payloads(tmp_path):
    wb = Workbook()
    stack = C.UndoStack(wb)
    sid = wb.sheets[0].id
    stack.push(C.SetContents([((sid, 0, 0), CellContent(CellType.VALUE, value=np.arange(3)))]))
    good = str(tmp_path / "good.pysheet")
    save_workbook(wb, good)
    with zipfile.ZipFile(good) as zf:
        members = {n: zf.read(n) for n in zf.namelist()}
    blob = [n for n in members if n.startswith("data/")][0]
    buf = io.BytesIO()
    np.save(buf, np.array([object()], dtype=object), allow_pickle=True)
    members[blob] = buf.getvalue()
    p = str(tmp_path / "pickle.pysheet")
    _write_zip(p, members)
    with pytest.raises(WorkbookFileError):
        load_workbook(p)


def test_rejects_newer_format_and_garbage(tmp_path):
    p = str(tmp_path / "new.pysheet")
    _write_zip(p, {"manifest.json": json.dumps({"format": "pysheet-workbook", "format_version": 99, "workbook_id": "wb-x"})})
    with pytest.raises(WorkbookFileError, match="newer"):
        load_workbook(p)
    p2 = str(tmp_path / "junk.pysheet")
    open(p2, "wb").write(b"not a zip")
    with pytest.raises(WorkbookFileError):
        load_workbook(p2)


def test_trust_store(tmp_path):
    store = TrustStore(str(tmp_path / "trust.json"))
    wb = _sample_workbook()
    assert not store.is_trusted(wb)
    store.trust(wb)
    assert TrustStore(str(tmp_path / "trust.json")).is_trusted(wb)
    C.UndoStack(wb).push(C.SetCode("global", None, "import os"))
    assert not store.is_trusted(wb)
    assert store.is_trusted(Workbook())  # no executable content
