"""Milestone 8: CSV import."""

import datetime as dt

import pytest

from pysheet.app.controller import EditError, WorkbookController
from pysheet.app.settings import AppSettings
from pysheet.core import commands as C
from pysheet.core.cell import CellContent, CellType
from pyshared.kernel.csvio import (
    convert_rows,
    convert_value,
    decode_bytes,
    detect_header,
    load_table,
    read_rows,
    sniff,
    sniff_delimiter,
)
from pysheet.security.trust import TrustStore

from test_engine import Harness


def test_delimiter_and_decimal_sniffing():
    assert sniff_delimiter("a,b,c\n1,2,3\n") == ","
    assert sniff_delimiter("f;S21\n1,5;-3,2\n2,0;-3,1\n") == ";"
    assert sniff_delimiter("f\tS21\n1\t2\n") == "\t"
    s = sniff("Freq;Gain\n1,5;12,25\n2,0;11,75\n")
    assert s == {"delimiter": ";", "decimal": ",", "header": True}
    assert sniff("x,y\n1.5,2\n")["decimal"] == "."


def test_value_conversion():
    assert convert_value("1.5") == 1.5 and convert_value("42") == 42 and convert_value("-1e-3") == -0.001
    assert convert_value("1,5", decimal=",") == 1.5
    assert convert_value("1.234,5", decimal=",", thousands=".") == 1234.5
    assert convert_value("1 234.5", thousands=" ") == 1234.5
    assert convert_value("1.5", decimal=",") == "1.5"  # not a number in a decimal-comma file
    assert convert_value("TRUE") is True and convert_value("") is None
    assert convert_value("2026-11-12") == dt.date(2026, 11, 12)
    assert convert_value("12.11.2026", date_format="%d.%m.%Y") == dt.date(2026, 11, 12)
    assert convert_value("007", "text") == "007" and convert_value("x", "number") == "x"
    assert convert_value("nan") != convert_value("nan")  # float nan


def test_rows_header_skip_and_column_types():
    text = "# Instrument: VNA\n# Date: today\nf,S21,note\n1,10,a\n2,20,b\n\n"
    rows = read_rows(text, {"skip_rows": 2})
    assert rows[0] == ["f", "S21", "note"] and len(rows) == 3
    assert detect_header(rows)
    grid = convert_rows(rows, {"header": True, "column_types": {2: "skip", 0: "text"}})
    assert grid == [["f", "S21"], ["1", 10], ["2", 20]]


def test_encodings():
    assert decode_bytes("æøå;1\n".encode("cp1252"))[1] == "cp1252"
    assert decode_bytes("﻿a,b".encode("utf-8"))[0] == "a,b"
    assert decode_bytes("µ,Ω".encode("utf-8"))[1] == "utf-8"


def test_controller_import_new_sheet_and_undo(tmp_path):
    p = tmp_path / "sweep data.csv"
    p.write_text("Freq (GHz);S21 (dB)\n1,0;12,5\n1,5;12,1\n2,0;11,8\n", encoding="utf-8")
    ctl = WorkbookController(AppSettings(str(tmp_path / "s.json")), TrustStore(str(tmp_path / "t.json")))
    try:
        sid, shape, eff = ctl.import_csv(str(p))
        assert shape == (4, 2) and eff["delimiter"] == ";" and eff["decimal"] == ","
        sheet = ctl.wb.sheet(sid)
        assert sheet.name == "sweep data"
        assert sheet.get(0, 0).value == "Freq (GHz)" and sheet.get(3, 1).value == 11.8
        ctl.stack.undo()  # one step removes sheet and data
        assert len(ctl.wb.sheets) == 1
        # into the current sheet at C5, with explicit options
        s1 = ctl.wb.sheets[0].id
        ctl.import_csv(str(p), {"header": True}, {"sheet_id": s1, "row": 4, "col": 2})
        assert ctl.wb.cell((s1, 5, 2)).value == 1.0 and ctl.wb.cell((s1, 4, 3)).value == "S21 (dB)"
        with pytest.raises(EditError):
            ctl.import_csv(str(tmp_path / "missing.csv"))
    finally:
        ctl.shutdown()


def test_script_import_and_read_table(tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "meas.csv").write_text("f,g\n1,2\n3,4\n")
    h = Harness()
    h.engine.set_base_dir(str(tmp_path))
    h.set("A1", "=sum(r[1] for r in read_table('data/meas.csv')[1:])")
    h.stack.push(C.SetContents([(h.k("Z1"), CellContent(CellType.SCRIPT,
        "workbook.import_csv('data/meas.csv', sheet='Meas')\n"
        "sheet.import_csv('data/meas.csv', at='C3')\n"))]))
    h.engine.initialize()
    h.idle()
    assert h.value("A1") == 6
    h.engine.run_script(h.k("Z1"))
    h.idle()
    meas = h.wb.sheet("Meas")
    assert meas.get(2, 1).value == 4 and h.value("D5") == 4
    # whole script = one run in the undo history
    assert h.stack.undo_group() >= 7
    h.close()


def test_load_table_end_to_end(tmp_path):
    p = tmp_path / "x.tsv"
    p.write_text("t\tv\n2026-01-01 10:00\t1\n2026-01-01 11:00\t2\n")
    rows, eff = load_table(str(p))
    assert eff["delimiter"] == "\t" and rows[1][0] == dt.datetime(2026, 1, 1, 10, 0) and rows[2][1] == 2
