"""Measurement tables, data files and the kernel's data functions."""

import math
import os
import sys
import zipfile

import pytest

from pyreport.kernel.data import DataContext, DataError, parse_number, read_touchstone
from pyreport.kernel.session import NotebookSession
from pyreport.model.markdown_in import parse
from pyreport.model.measure import evaluate, guess_roles, new_table, overall, roles_of
from pyreport.model import schema as S

TABLE = """::: measurement {#tbl:m roles="label unit min max measured result"}
| Parameter | Unit | Min | Max | Measured | Result |
| --- | --- | --: | --: | --: | --- |
| Gain | dB | 18 | 22 | 19.6 | |
| Noise figure | dB | | 3,0 | 3.4 | |
| P1dB | dBm | 10 | | | |
| Remark | | | | | |
:::
"""


def block(md=TABLE):
    return parse(md).doc["content"][0]


# ----------------------------------------------------------------- model

def test_numbers():
    cases = {"19.6 dB": 19.6, "1,5": 1.5, "-3e-3 V": -0.003, "1 000": 1000, "−2.5": -2.5, "abc": None,
             "": None, "1,234.5": 1234.5, "1.234,5": 1234.5, ".5": 0.5, "2.5E3 Hz": 2500.0}
    assert {k: parse_number(k) for k in cases} == cases


def test_roles_and_verdicts():
    b = block()
    assert roles_of(b, 6) == ["label", "unit", "min", "max", "measured", "result"]
    m = evaluate(b)
    assert m["rows"] == ["pass", "fail", "", ""] and m["verdict"] == "fail"
    assert m["summary"] == "1 of 3 pass, 1 fail, 1 not measured"
    assert overall([m]) == "FAIL" and overall([{"verdict": "pass"}, {"verdict": "incomplete"}]) == "INCOMPLETE"
    assert overall([{"verdict": "pass"}]) == "PASS" and overall([]) == ""
    # without stored roles they are guessed from the header
    assert guess_roles(["Test", "Lower limit", "USL", "Value"])[0] == "label"
    assert guess_roles(["Parameter", "Unit", "Min", "Typ", "Max", "Measured", "Result", "Notes"]) == \
        ["label", "unit", "min", "nom", "max", "measured", "result", "note"]


def test_measured_values_from_fields():
    b = block(TABLE.replace("| 19.6 |", "| {=g} |"))
    assert evaluate(b)["rows"][0] == ""
    assert evaluate(b, lambda n: "17.2")["rows"][0] == "fail"


def test_new_table_is_valid_and_roundtrips():
    from pyreport.model.markdown_out import to_markdown

    n = new_table(["label", "unit", "min", "max", "measured", "result"], 3)
    d = {"type": "doc", "content": [S.normalize({"type": "doc", "content": [n]})["content"][0]]}
    S.validate(d)
    md = to_markdown({}, d)
    assert 'roles="label unit min max measured result"' in md
    assert parse(md, ids=False).doc == S.normalize(d)


# ----------------------------------------------------------------- data files

S2P = """! a two-port
# GHz S MA R 50
1.0  0.5 0  2.0 90  0.1 0  0.25 -90
2.0  0.4 0  1.0 180  0.1 0  0.2 0
"""


def test_touchstone(tmp_path):
    p = tmp_path / "amp.s2p"
    p.write_text(S2P, encoding="utf-8")
    ts = read_touchstone(str(p))
    assert ts.nports == 2 and list(ts.f) == [1e9, 2e9] and ts.z0 == 50
    s21 = ts.s[0][1][0]
    assert abs(s21 - 2j) < 1e-9 and abs(ts.s[0][0][1] - 0.1) < 1e-9 and abs(ts.s[1][1][0] + 1) < 1e-9
    p1 = tmp_path / "ant.s1p"
    p1.write_text("# MHz S DB R 75\n100 -10 0\n200 -20 90\n", encoding="utf-8")
    ts1 = read_touchstone(str(p1))
    assert ts1.z0 == 75 and abs(abs(ts1.s[1][0][0]) - 0.1) < 1e-9 and list(ts1.f) == [1e8, 2e8]
    bad = tmp_path / "bad.s2p"
    bad.write_text("# GHz S MA R 50\n1 2 3\n", encoding="utf-8")
    with pytest.raises(DataError):
        read_touchstone(str(bad))


def test_data_context(tmp_path):
    csv = tmp_path / "run.csv"
    csv.write_text("f;gain\n1;19,5\n2;20,25\n", encoding="utf-8")
    ctx = DataContext()
    ctx.update({"files": {"run.csv": {"path": str(csv), "id": "abcd1234", "options": {"delimiter": ";", "decimal": ",",
                                                                                        "header": True}}},
                "tables": {"tbl:m": {"header": ["Parameter", "Measured"], "rows": [["Gain", "19.6 dB"]],
                                     "roles": ["label", "measured"]}},
                "verdict": "PASS"})
    df = ctx.data("run.csv")
    assert list(df.columns) == ["f", "gain"] and df["gain"].tolist() == [19.5, 20.25]
    assert ctx.data("abcd1234").shape == (2, 2) and ctx.asset_path("RUN.CSV") == str(csv)
    t = ctx.table("tbl:m")
    assert t["Measured"].tolist() == [19.6] and t["Parameter"].tolist() == ["Gain"] and t.attrs["roles"][1] == "measured"
    assert ctx.verdict() == "PASS"
    with pytest.raises(DataError, match="run.csv"):
        ctx.data("nope.csv")


def test_session_uses_the_context(tmp_path):
    csv = tmp_path / "run.csv"
    csv.write_text("x,y\n1,2\n3,4\n", encoding="utf-8")
    sent = []
    s = NotebookSession(lambda h, b=None: sent.append(h))
    s.handle({"type": "context", "files": {"run.csv": {"path": str(csv), "id": "a1b2c3d4", "options": {"header": True}}},
              "tables": {}, "verdict": "FAIL"}, [])
    s.handle({"type": "run", "exec_id": "e", "block_id": "code:x", "code": "df = data('run.csv')\nint(df.y.sum()), verdict()"}, [])
    out = [h["item"] for h in sent if h["type"] == "output"]
    assert out == [{"type": "text", "text": "(6, 'FAIL')"}]


# ----------------------------------------------------------------- outputs and export

def test_measurement_style_output():
    from pyreport.app.outputs import item_html

    item = {"type": "table", "columns": ["Min", "Max", "Measured"], "index": ["Gain", "NF"],
            "rows": [["18", "22", "19.6"], ["", "3", "3.4"]], "shape": [2, 3], "truncated": False, "style": "measurement"}
    html = item_html(item, [], 0)
    assert 'class="pr-out-pass">PASS' in html and 'class="pr-out-fail">FAIL' in html
    assert 'data-action="measurement"' in html


def test_export_measurement_table(tmp_path):
    pytest.importorskip("docx")
    from pyreport.export.docx_writer import export_docx
    from pyreport.export.sample_template import build_sample_template
    from pyreport.model.document import ReportDocument
    from pyreport.persistence.bundle import new_bundle

    prof = build_sample_template(str(tmp_path / "t.dotx"))
    b = new_bundle()
    md = "---\ntitle: T\ndocno: D\n---\n\n" + TABLE.replace('result"}', 'result" mode=protocol tested_by="A. Tester"}')
    b.document, _ = ReportDocument.from_markdown(md, b.document.id)
    out = str(tmp_path / "r.docx")
    log = export_docx(b, prof, out)
    xml = zipfile.ZipFile(out).read("word/document.xml").decode("utf-8")
    assert "PASS" in xml and "FAIL" in xml and 'w:fill="DCFCE7"' in xml and 'w:fill="FEE2E2"' in xml
    assert "1 of 3 pass, 1 fail, 1 not measured" in xml and "A. Tester" in xml
    assert any("1 fail" in w for w in log.warnings)


# ----------------------------------------------------------------- in the window

pytest.importorskip("PySide6.QtWebEngineWidgets")

from PySide6.QtWidgets import QDialog, QMessageBox  # noqa: E402

from pyshared.security.trust import TrustStore  # noqa: E402

from pyreport.app.controller import DocumentController, recovery_manager  # noqa: E402
from pyreport.app.settings import AppSettings  # noqa: E402
from pyreport.gui.main_window import MainWindow  # noqa: E402

from test_gui import app, js, wait_until  # noqa: E402


@pytest.fixture
def win(tmp_path, monkeypatch):
    app()
    s = AppSettings(str(tmp_path / "s.json"))
    s.set("python_executable", sys.executable)
    w = MainWindow(s, recovery_manager(str(tmp_path / "rec")), check_recovery=False,
                   trust=TrustStore(str(tmp_path / "t.json"), id_key="document_id"))
    w.kernel.ask = lambda *a, **k: QMessageBox.StandardButton.Yes
    w.show()
    wait_until(lambda: w.editor.is_ready)
    yield w
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Discard)
    w.close()


def show(win, md):
    ctl = DocumentController()
    ctl.set_markdown(md)
    ctl._saved_content = S.normalize(ctl.document.doc)
    loaded = []
    win.editor.loaded.connect(lambda: loaded.append(1))
    win._replace_controller(ctl)
    wait_until(lambda: loaded)


def cells(win):
    return js(win, "Array.from(document.querySelectorAll('.pr-measurementTable td')).map(td => "
                   "[td.textContent, td.getAttribute('data-verdict') || '', td.className])")


def set_cell(win, row, col, text):
    """Put text into body cell (row, col) of the first measurement table, like typing."""
    js(win, "(() => { const ed = pyreportEditor; let tpos = null; ed.state.doc.descendants((n, p) => {"
            " if (tpos === null && n.type.name === 'measurementTable') tpos = p; return tpos === null; });"
            " const table = ed.state.doc.nodeAt(tpos).firstChild; let pos = tpos + 2;"
            " for (let r = 0; r < %d; r++) pos += table.child(r).nodeSize;"
            " pos += 1; const rowNode = table.child(%d);"
            " for (let c = 0; c < %d; c++) pos += rowNode.child(c).nodeSize;"
            " const cell = rowNode.child(%d); ed.chain().setTextSelection({from: pos + 2, to: pos + cell.nodeSize - 2})"
            ".insertContent(%r).run(); })()" % (row, row, col, col, text))


def test_verdicts_show_and_follow_edits(win):
    show(win, TABLE)
    wait_until(lambda: any(v == "PASS" for _, v, _ in cells(win)))
    verdicts = [v for _, v, c in cells(win) if "pr-role-result" in c]
    assert verdicts == ["PASS", "FAIL", "", ""]
    assert "1 of 3 pass, 1 fail" in js(win, "document.querySelector('.pr-measure-head').textContent")
    set_cell(win, 2, 4, "2.5")  # noise figure now passes
    wait_until(lambda: [v for _, v, c in cells(win) if "pr-role-result" in c] == ["PASS", "PASS", "", ""])
    assert not any(p["kind"] == "measurement" for p in win.structure.last["problems"])


def test_protocol_mode_locks_all_but_measured_values(win):
    show(win, TABLE.replace('result"}', 'result" mode=protocol}'))
    wait_until(lambda: any("pr-locked" in c for _, _, c in cells(win)))
    before = win.ctl.document.to_markdown()
    set_cell(win, 1, 0, "Changed label")     # refused
    set_cell(win, 3, 4, "12.5")              # the measured column: allowed
    wait_until(lambda: "12.5" in win.ctl.document.to_markdown())
    assert "Changed label" not in win.ctl.document.to_markdown()
    # adding a row is refused too
    js(win, "pyreportEditor.commands.addRowAfter()")
    assert win.ctl.document.to_markdown().count("| P1dB |") == 1
    assert before != win.ctl.document.to_markdown()
    # Tab goes to the next empty measured cell
    js(win, "(() => { const ed = pyreportEditor; let p = null; ed.state.doc.descendants((n, pos) => {"
            " if (p === null && n.isText && n.text === '19.6') p = pos; }); ed.commands.setTextSelection(p + 1);"
            " ed.view.dom.dispatchEvent(new KeyboardEvent('keydown', {key: 'Tab', bubbles: true, cancelable: true})); })()")
    js(win, "pyreportEditor.commands.insertContent('7')")
    wait_until(lambda: "| Remark | | | | 7 |" in win.ctl.document.to_markdown().replace("  ", " "))


def test_insert_and_settings_dialogs(win, monkeypatch):
    show(win, "Text\n")

    def fake_new(dlg):
        dlg.checks["nom"].setChecked(False)
        dlg.checks["note"].setChecked(True)
        dlg.rows.setValue(2)
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(win, "_exec_dialog", fake_new)
    win.measure.insert_table()
    wait_until(lambda: any(b["type"] == "measurementTable" for b in win.ctl.document.doc["content"]))
    mt = next(b for b in win.ctl.document.doc["content"] if b["type"] == "measurementTable")
    assert mt["attrs"]["extra"]["roles"] == "label unit min max measured result note"
    assert len(mt["content"][0]["content"]) == 3

    def fake_settings(dlg):
        dlg.mode.setCurrentIndex(1)
        dlg.signoff["tested_by"].setText("B. Engineer")
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(win, "_exec_dialog", fake_settings)
    js(win, "document.querySelector('.pr-measure-head').dispatchEvent(new MouseEvent('dblclick', {bubbles: true}))")
    wait_until(lambda: next(b for b in win.ctl.document.doc["content"] if b["type"] == "measurementTable")
               ["attrs"]["mode"] == "protocol")
    mt = next(b for b in win.ctl.document.doc["content"] if b["type"] == "measurementTable")
    assert mt["attrs"]["extra"]["tested_by"] == "B. Engineer"
    wait_until(lambda: "Tested by: B. Engineer" in js(win, "document.querySelector('.pr-signoff').textContent"))


def test_csv_import_code_and_kernel(win, monkeypatch, tmp_path):
    show(win, "Data:\n\n" + TABLE)
    csv = tmp_path / "sweep.csv"
    csv.write_text("f;gain\n1;19,5\n2;20,25\n", encoding="utf-8")
    monkeypatch.setattr(win, "_exec_dialog", lambda dlg: QDialog.DialogCode.Accepted)
    monkeypatch.setattr(win.measure, "ask_use", lambda name, can_table, can_sheet=False: "code")
    win.measure.import_path(str(csv))
    wait_until(lambda: any(b["type"] == "codeBlock" for b in win.ctl.document.doc["content"]))
    asset = next(a for a in (win.ctl.bundle.assets.get(i) for i in win.ctl.bundle.assets.ids()) if a.kind == "data")
    assert asset.name == "sweep.csv" and asset.meta["import"]["delimiter"] == ";" and asset.meta["import"]["decimal"] == ","
    code = next(b for b in win.ctl.document.doc["content"] if b["type"] == "codeBlock")
    assert code["content"][0]["text"] == "sweep = data('sweep.csv')\nsweep.head()"
    bid = code["attrs"]["id"]
    win.kernel.run_blocks([bid])
    wait_until(lambda: win.ctl.bundle.outputs.get(bid) is not None, 60)
    item = win.ctl.bundle.outputs[bid].data["items"][0]
    assert item["type"] == "table" and item["columns"] == ["f", "gain"] and item["rows"][1] == ["2", "20.25"]
    # the measurement table and the verdict are available to code
    win.kernel.run_console("print(table('tbl:m')['Measured'].tolist(), verdict())")
    wait_until(lambda: "[19.6, 3.4, nan, nan] FAIL" in win.kernel.console.text() or
               "[19.6, 3.4, None, None] FAIL" in win.kernel.console.text(), 30)


def test_touchstone_import_runs(win, monkeypatch, tmp_path):
    pytest.importorskip("matplotlib")
    show(win, "x\n")
    monkeypatch.setattr(win.measure, "ask_use", lambda name, can_table, can_sheet=False: "code")
    win.measure.import_bytes("amp.s2p", S2P.encode("utf-8"))
    wait_until(lambda: any(b["type"] == "codeBlock" for b in win.ctl.document.doc["content"]))
    bid = next(b for b in win.ctl.document.doc["content"] if b["type"] == "codeBlock")["attrs"]["id"]
    win.kernel.run_blocks([bid])
    wait_until(lambda: win.ctl.bundle.outputs.get(bid) is not None, 60)
    items = win.ctl.bundle.outputs[bid].data["items"]
    assert [i["type"] for i in items] == ["image"], items


def test_output_becomes_a_measurement_table(win):
    pytest.importorskip("pandas")
    show(win, "```python {#code:t}\nimport pandas as pd\n"
              "display(pd.DataFrame({'Min': [18], 'Max': [22], 'Measured': [19.6]}, index=['Gain']), style='measurement')\n```\n")
    win.kernel.run_blocks(["code:t"])
    wait_until(lambda: win.ctl.bundle.outputs.get("code:t") is not None, 60)
    wait_until(lambda: js(win, "document.querySelector('.pr-out-action') !== null"))
    assert js(win, "document.querySelector('.pr-output td.pr-out-pass').textContent") == "PASS"
    js(win, "document.querySelector('.pr-out-action').dispatchEvent(new MouseEvent('mousedown', {bubbles: true}))")
    wait_until(lambda: any(b["type"] == "measurementTable" for b in win.ctl.document.doc["content"]))
    mt = next(b for b in win.ctl.document.doc["content"] if b["type"] == "measurementTable")
    assert mt["attrs"]["extra"]["roles"] == "label min max measured result"
    wait_until(lambda: [v for _, v, c in cells(win) if "pr-role-result" in c] == ["PASS"])
