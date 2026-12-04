"""GUI smoke tests (offscreen Qt)."""

import time

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from pysheet.app.controller import parse_tsv
from pysheet.app.settings import AppSettings
from pysheet.core.cell import CellType
from pysheet.gui.main_window import MainWindow
from pysheet.security.trust import TrustStore


@pytest.fixture(autouse=True)
def no_modal_dialogs(monkeypatch):
    """Modal dialogs would block offscreen tests: answer them automatically."""
    from PySide6.QtWidgets import QMessageBox

    shown = []

    def question(parent, title, text, buttons=None, *a, **k):
        shown.append(("question", title, text))
        if buttons is not None and buttons & QMessageBox.Discard:
            return QMessageBox.Discard
        return QMessageBox.Yes

    def note(kind):
        def fn(parent, title, text, *a, **k):
            shown.append((kind, title, text))
            return QMessageBox.Ok
        return fn

    monkeypatch.setattr(QMessageBox, "question", question)
    from PySide6.QtWidgets import QDialog

    from pysheet.gui.main_window import MainWindow

    monkeypatch.setattr(MainWindow, "_exec_dialog", lambda self, dlg: shown.append(("dialog", type(dlg).__name__, "")) or QDialog.Rejected)
    for kind in ("warning", "critical", "information"):
        monkeypatch.setattr(QMessageBox, kind, note(kind))
    return shown


@pytest.fixture
def win(qtbot, tmp_path):
    w = MainWindow(AppSettings(str(tmp_path / "settings.json")), TrustStore(str(tmp_path / "trust.json")))
    qtbot.addWidget(w)
    w.show()
    yield w
    w.controller.stack.mark_clean()
    w.close()


def wait_engine(qtbot, win, timeout=30):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        QApplication.processEvents()
        win.controller.engine.process_messages(0.02)
        e = win.controller.engine
        if not e.busy and not e._initializing and not [k for k in e.pending if k not in e.waiting]:
            QApplication.processEvents()
            return
    raise AssertionError("engine busy")


def key(win, ref):
    return win.controller.wb.key(ref, win.current_sheet_id)


def type_into(qtbot, win, row, col, text):
    win.view.go_to(row, col)
    win.view.setFocus()
    qtbot.keyClicks(win.view, text[0])
    editor = QApplication.focusWidget()
    if len(text) > 1:
        qtbot.keyClicks(editor, text[1:])
    qtbot.keyClick(editor, Qt.Key_Return)


def test_type_values_and_formula_and_recalc(qtbot, win):
    type_into(qtbot, win, 0, 0, "10")
    type_into(qtbot, win, 1, 0, "20")
    type_into(qtbot, win, 2, 0, '=cell("A1") + cell("A2")')
    assert win.controller.wb.cell(key(win, "A1")).value == 10
    assert win.view.currentIndex().row() == 3  # Enter moved down
    win.run_all()
    wait_engine(qtbot, win)
    assert win.model.data(win.model.index(2, 0)) == "30"
    type_into(qtbot, win, 0, 0, "15")
    wait_engine(qtbot, win)
    assert win.model.data(win.model.index(2, 0)) == "35"
    # Undo restores and recalculates
    win.undo()
    wait_engine(qtbot, win)
    assert win.model.data(win.model.index(2, 0)) == "30"


def test_formula_bar_multiline_commit(qtbot, win):
    win.view.go_to(0, 1)
    bar = win.formula_bar.editor
    bar.setFocus()
    bar.set_text('=x = 2\ny = 3\nx * y')
    qtbot.keyClick(bar, Qt.Key_Return)
    cell = win.controller.wb.cell(key(win, "B1"))
    assert cell.kind is CellType.FORMULA and cell.source == "x = 2\ny = 3\nx * y"
    win.run_all()
    wait_engine(qtbot, win)
    assert cell.value == 6


def test_formatting_merge_and_layout(qtbot, win):
    win.view.select_region((0, 0, 1, 1))
    win.toggle_style("bold")
    assert win.controller.wb.style_of(key(win, "B2")).bold
    win.merge()
    assert win.view.rowSpan(0, 0) == 2 and win.view.columnSpan(0, 0) == 2
    win.view.setFocus()
    win.undo()
    assert win.view.rowSpan(0, 0) == 1
    win.borders("outer")
    assert win.controller.wb.style_of(key(win, "A1")).border_top.startswith("thin")
    win.set_style({"number_format": ".2f"})
    type_into(qtbot, win, 0, 0, "3.14159")
    assert win.model.data(win.model.index(0, 0)) == "3.14"


def test_copy_paste_and_tsv(qtbot, win):
    win.settings.set("adjust_references_on_copy", "never")  # copied as is
    type_into(qtbot, win, 0, 0, "1")
    type_into(qtbot, win, 1, 0, "=cell('A1') + 1")
    win.view.select_region((0, 0, 1, 0))
    win.copy()
    win.view.go_to(0, 3)
    win.paste()
    assert win.controller.wb.cell(key(win, "D2")).source == "cell('A1') + 1"
    assert parse_tsv('a\t"b\nc"\td\n1\t2\t3') == [["a", "b\nc", "d"], ["1", "2", "3"]]
    QApplication.clipboard().setText("5\t6\n7\t8")
    win.view.go_to(5, 0)
    win.paste()
    assert win.controller.wb.cell(key(win, "B7")).value == 8


def test_sheets_tabs_and_cross_sheet(qtbot, win):
    win.new_sheet()
    assert win.tabs.count() == 2
    sid2 = win.current_sheet_id
    win.controller.rename_sheet(sid2, "Data")
    assert win.tabs.tabText(1) == "Data"
    type_into(qtbot, win, 0, 0, "7")
    win.tabs.setCurrentIndex(0)
    type_into(qtbot, win, 0, 0, '=workbook["Data"]["A1"] * 3')
    win.run_all()
    wait_engine(qtbot, win)
    assert win.model.data(win.model.index(0, 0)) == "21"
    win.delete_sheet  # exists
    win.controller.stack.undo()  # undo the formula entry
    win.controller.stack.undo()  # undo value in Data
    assert win.controller.wb.cell((sid2, 0, 0)) is None


def test_untrusted_workbook_banner(qtbot, win, tmp_path):
    type_into(qtbot, win, 0, 0, "=1+1")
    path = str(tmp_path / "x.pysheet")
    win.controller.path = path
    win.save(wait=True)
    # Another user/computer: empty trust store
    win.controller.trust_store = TrustStore(str(tmp_path / "other_trust.json"))
    win.open_path(path)
    assert not win.controller.engine.trusted
    assert not win.trust_banner.isHidden()
    win.controller.trust()
    win._update_trust_banner()
    assert win.trust_banner.isHidden()


def test_script_cell_runs_from_gui(qtbot, win):
    type_into(qtbot, win, 0, 0, "1")
    win.view.go_to(0, 2)
    win.set_cell_type(CellType.SCRIPT)
    win.controller.edit_cell(key(win, "C1"), 'sheet["A1"] = 41 + 1')
    win.view.go_to(0, 2)
    win.run_script()
    wait_engine(qtbot, win)
    assert win.controller.wb.cell(key(win, "A1")).value == 42


def test_error_display_and_details(qtbot, win):
    type_into(qtbot, win, 0, 0, "=1/0")
    win.run_all()
    wait_engine(qtbot, win)
    assert win.model.data(win.model.index(0, 0)) == "#ERROR!"
    win.details_dock.show()
    win.view.go_to(0, 0)
    win._refresh_details()
    assert "ZeroDivisionError" in win.details.toPlainText()


def test_ctrl_arrow_navigation(qtbot, win):
    for r in range(5):
        win.controller.edit_cell((win.current_sheet_id, r, 0), str(r))
    win.view.go_to(0, 0)
    win.view.setFocus()
    qtbot.keyClick(win.view, Qt.Key_Down, Qt.ControlModifier)
    assert win.view.currentIndex().row() == 4
    qtbot.keyClick(win.view, Qt.Key_Up, Qt.ControlModifier)
    assert win.view.currentIndex().row() == 0
