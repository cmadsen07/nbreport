"""Conditional formatting: rules, evaluation in the session, persistence,
structural edits, the dialog and the grid."""

import pytest

from pysheet.core import commands as C
from pysheet.core.cell import CellContent, CellType
from pysheet.core.condformat import RuleError, SetConditionalFormats, effective_style, normalize_rules
from pysheet.core.structure import InsertDelete, MoveCells
from pysheet.core.workbook import Workbook

from test_engine import Harness

try:
    from test_gui import no_modal_dialogs  # noqa: F401 - autouse fixture re-export
except Exception:  # pragma: no cover - PySide6 missing
    pass


def rule(rng, code, **style):
    extra = {k: style.pop(k) for k in ("stop", "blanks", "name") if k in style}
    return dict({"range": rng, "code": code, "style": style}, **extra)


@pytest.fixture
def h():
    harness = Harness()
    yield harness
    harness.close()


def styles(h, sheet=0):
    return dict(h.wb.sheets[sheet].cf_styles)


def set_rules(h, *rules, sheet=None):
    h.stack.push(SetConditionalFormats(sheet or h.sid, list(rules)))


# ------------------------------------------------------------- validation
def test_normalize_rules_validates():
    out = normalize_rules([rule("$b$2:B5", "value > 3", background="#F4C7C3", bold=1)])
    assert out[0]["range"] == "B2:B5" and out[0]["style"] == {"background": "#f4c7c3", "bold": True}
    assert out[0]["id"].startswith("cf") and out[0]["stop"] is False
    for bad, msg in ((rule("B2", "x", background="red"), "colour"), (rule("B2", "x", font_size=12), "unknown"),
                     (rule("", "x"), "range"), (rule("B2", "  "), "condition"),
                     (rule("Other!B2", "x"), "own sheet"), (rule("A1:Z99999", "x"), "too large")):
        with pytest.raises(RuleError, match=msg):
            normalize_rules([bad])


# ------------------------------------------------------------- evaluation
def test_rules_follow_values_and_formula_results(h):
    h.set_many([("A1", "1"), ("A2", "5"), ("A3", "10"), ("D1", "4"), ("B1", "=cell('A3') * 2")])
    h.engine.initialize()
    h.idle()
    set_rules(h, rule("A1:B3", 'value > cell("$D$1")', background="#f4c7c3", bold=True),
              rule("A1:A3", "{'color': '#0000ff'} if value == 10 else None"),
              rule("A1:A3", 'value > cell("$D$1")', background="#00ff00"))   # lower priority
    h.idle()
    assert styles(h) == {(1, 0): {"background": "#f4c7c3", "bold": True},
                         (2, 0): {"background": "#f4c7c3", "bold": True, "color": "#0000ff"},
                         (0, 1): {"background": "#f4c7c3", "bold": True}}
    h.set("A3", "2")            # B1 recalculates to 4: no longer > 4
    h.idle()
    assert styles(h) == {(1, 0): {"background": "#f4c7c3", "bold": True}}
    h.set("D1", "0")            # the threshold cell
    h.idle()
    assert set(styles(h)) == {(0, 0), (1, 0), (2, 0), (0, 1)}


def test_stop_blanks_errors_and_failures(h):
    h.set_many([("A1", "5"), ("A3", "=1/0"), ("B1", "x")])
    h.engine.initialize()
    h.idle()
    set_rules(h, rule("A1:A3", "value > 1", background="#b7e1cd", stop=True),
              rule("A1:A3", "True", italic=True),
              rule("A1:A3", "value is None and not error", background="#fce8b2", blanks=True),
              rule("A1:A3", "error", color="#d93025"),
              rule("B1", "value > 3", underline=True))           # str > int -> TypeError
    h.idle()
    got = styles(h)
    assert got[(0, 0)] == {"background": "#b7e1cd"}              # stop: no italic
    assert got[(1, 0)] == {"background": "#fce8b2"}             # blank: only the rule with blanks=True
    assert got[(2, 0)] == {"color": "#d93025"}                   # only the rule that tests `error`
    assert (0, 1) not in got
    errors = list(h.engine.cf_errors.values())
    assert len(errors) == 1 and errors[0].startswith("B1: TypeError")


def test_rules_cannot_write_and_report_bad_results(h):
    h.set("A1", "1")
    h.engine.initialize()
    h.idle()
    set_rules(h, rule("A1", 'sheet["B1"] = 1', bold=True), rule("A1", "{'font_size': 20}"),
              rule("A1", "[1, 2]", bold=True))
    h.idle()
    msgs = sorted(h.engine.cf_errors.values())
    assert any("not allowed" in m for m in msgs) and any("unknown style property" in m for m in msgs)
    assert h.wb.cell((h.sid, 0, 1)) is None
    assert styles(h) == {(0, 0): {"bold": True}}                 # a non-empty list is true


def test_untrusted_workbook_does_not_evaluate():
    h = Harness(trusted=False)
    try:
        h.set("A1", "5")
        set_rules(h, rule("A1", "value > 1", bold=True))
        assert h.engine.wait_idle(5)
        assert styles(h) == {}
    finally:
        h.close()


def test_removing_rules_clears_formatting_at_once(h):
    h.set("A1", "5")
    h.engine.initialize()
    h.idle()
    set_rules(h, rule("A1", "value > 1", bold=True))
    h.idle()
    assert styles(h)
    h.stack.undo()
    assert styles(h) == {}


# ---------------------------------------------------------- model & file
def test_structural_edits_rewrite_rules():
    wb = Workbook()
    sid = wb.sheets[0].id
    st = C.UndoStack(wb)
    st.push(SetConditionalFormats(sid, [rule("B2:B10", 'value > cell("$D$1")', bold=True), rule("F5", "True")]))
    st.push(InsertDelete(sid, "row", 0, 2))
    assert [(r["range"], r["code"]) for r in wb.sheets[0].cond_formats] == [
        ("B4:B12", 'value > cell("$D$3")'), ("F7", "True")]
    st.push(InsertDelete(sid, "col", 5, -1))                    # column F deleted: its rule goes
    assert [r["range"] for r in wb.sheets[0].cond_formats] == ["B4:B12"]
    st.push(MoveCells(sid, (3, 1, 11, 1), sid, 3, 4))           # move B4:B12 to E4
    assert wb.sheets[0].cond_formats[0]["range"] == "E4:E12"
    st.undo(), st.undo(), st.undo()
    assert [r["range"] for r in wb.sheets[0].cond_formats] == ["B2:B10", "F5"]


def test_persistence_and_trust(tmp_path):
    from pysheet.persistence.workbook_file import WorkbookFileError, load_workbook, save_workbook
    from pysheet.security.trust import fingerprint

    wb = Workbook()
    sid = wb.sheets[0].id
    before = fingerprint(wb)
    SetConditionalFormats(sid, [rule("A1:A5", "value > 1", background="#f4c7c3")]).do(wb)
    assert fingerprint(wb) != before and wb.has_executable_content()
    path = str(tmp_path / "cf.pysheet")
    save_workbook(wb, path)
    again = load_workbook(path)
    assert again.sheets[0].cond_formats == wb.sheets[0].cond_formats
    assert fingerprint(again) == fingerprint(wb)
    # a broken rule in a file is rejected
    import json
    import zipfile

    with zipfile.ZipFile(path) as zf:
        members = {n: zf.read(n) for n in zf.namelist()}
    name = [n for n in members if n.startswith("sheets/")][0]
    data = json.loads(members[name])
    data["conditional_formats"][0]["style"] = {"background": "javascript:"}
    members[name] = json.dumps(data).encode()
    with zipfile.ZipFile(path, "w") as zf:
        for n, d in members.items():
            zf.writestr(n, d)
    with pytest.raises(WorkbookFileError, match="conditional formatting"):
        load_workbook(path)


def test_effective_style_and_exports(tmp_path):
    from pysheet.persistence.export import export_html, export_xlsx

    wb = Workbook()
    sid = wb.sheets[0].id
    wb.put_contents([((sid, 0, 0), CellContent(CellType.VALUE, None, 5))])
    bold = wb.styles.derive(0, {"bold": True})
    wb.put_style_ids([((sid, 0, 0), bold)])
    wb.put_cf_styles(sid, {(0, 0): {"background": "#f4c7c3"}, (1, 0): {"background": "#b7e1cd"}})
    st = effective_style(wb, sid, 0, 0)
    assert st.bold and st.background == "#f4c7c3"
    assert effective_style(wb, sid, 2, 2) == wb.styles.get(0)
    xlsx = str(tmp_path / "cf.xlsx")
    export_xlsx(wb, xlsx)
    openpyxl = pytest.importorskip("openpyxl")
    ws = openpyxl.load_workbook(xlsx).worksheets[0]
    assert ws["A1"].fill.fgColor.rgb == "FFF4C7C3" and ws["A1"].font.b
    html = str(tmp_path / "cf.html")
    export_html(wb, html)
    assert "background:#f4c7c3" in open(html, encoding="utf-8").read()


# -------------------------------------------------------------------- GUI
@pytest.fixture
def win(qtbot, tmp_path):
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication

    from pysheet.app.settings import AppSettings
    from pysheet.gui.main_window import MainWindow
    from pysheet.security.trust import TrustStore

    w = MainWindow(AppSettings(str(tmp_path / "settings.json")), TrustStore(str(tmp_path / "trust.json")))
    qtbot.addWidget(w)
    w.resize(1200, 800)
    w.show()
    QApplication.processEvents()
    yield w
    w.controller.stack.mark_clean()
    w.close()


def test_dialog_presets_build_python(qtbot):
    pytest.importorskip("PySide6")
    from pysheet.gui.condformat_dialog import ConditionalFormatDialog

    dlg = ConditionalFormatDialog([], "B2:B9", {})
    qtbot.addWidget(dlg)
    assert len(dlg.rules) == 1 and dlg.range_edit.text() == "B2:B9"       # starts with a new rule
    dlg.preset.setCurrentIndex([p[0] for p in __import__("pysheet.gui.condformat_dialog", fromlist=["PRESETS"]).PRESETS].index("Between"))
    dlg.value_a.setText("1,5")
    dlg.value_b.setText("$D$1")
    assert dlg.code.toPlainText() == '1.5 <= value <= cell("$D$1")' and dlg.code.isReadOnly()
    dlg.bold.setChecked(True)
    dlg.color.set_color("#A50E0E")
    dlg._editor_changed()
    dlg.preset.setCurrentIndex(9)   # Text contains
    dlg.value_a.setText("FAIL")
    assert dlg.code.toPlainText() == 'isinstance(value, str) and "FAIL" in value'
    dlg.new_rule()
    dlg.preset.setCurrentIndex(0)   # custom
    dlg.code.setPlainText("row % 2 == 0")
    dlg.range_edit.setText("A1:F20")
    dlg.move_rule(-1)
    rules = dlg.result_rules()
    assert [r["code"] for r in rules] == ["row % 2 == 0", 'isinstance(value, str) and "FAIL" in value']
    assert rules[1]["style"] == {"background": "#f4c7c3", "color": "#a50e0e", "bold": True}
    dlg.range_edit.setText("nonsense")
    with pytest.raises(RuleError, match="Rule 1"):
        dlg.result_rules()


def test_dialog_from_window_and_grid_rendering(qtbot, win):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QDialog

    from pysheet.core.parsing import parse_input
    from pysheet.gui.spreadsheet_model import StyleRole

    sid = win.current_sheet_id
    win.controller.set_contents([((sid, r, 0), parse_input(v)) for r, v in enumerate(["1", "5", "9"])])
    win.run_all()
    win.controller.engine.wait_idle(30)
    win.view.select_region((0, 0, 2, 0), (0, 0))

    def run(dlg):
        assert dlg.range_edit.text() == "A1:A3"
        dlg.preset.setCurrentIndex(1)          # Greater than
        dlg.value_a.setText("4")
        dlg.bold.setChecked(True)
        dlg.accept()
        return QDialog.Accepted

    win._exec_dialog = run
    win.actions["format.conditional"].trigger()
    assert win.controller.wb.sheet(sid).cond_formats[0]["code"] == "value > 4"
    win.controller.engine.wait_idle(30)
    from PySide6.QtWidgets import QApplication

    QApplication.processEvents()
    style = win.model.data(win.model.index(1, 0), StyleRole)
    assert style.bold and style.background == "#f4c7c3"
    assert not win.model.data(win.model.index(0, 0), StyleRole).bold
    font = win.model.data(win.model.index(2, 0), Qt.FontRole)
    assert font is None or font.bold()
    win.controller.stack.undo()                # one undo step removes the rule and its formatting
    assert win.controller.wb.sheet(sid).cond_formats == [] and not win.model.data(win.model.index(1, 0), StyleRole).bold
    # cancelling changes nothing
    win._exec_dialog = lambda dlg: QDialog.Rejected
    assert win.conditional_formatting() is None and win.controller.wb.sheet(sid).cond_formats == []
