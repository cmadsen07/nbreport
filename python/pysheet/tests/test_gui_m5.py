"""Milestone 5 GUI tests: code docks, cell editor, console, navigation."""

import time

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from pysheet.app.settings import AppSettings
from pysheet.core.cell import CellType
from pysheet.gui.code_analysis import fold_regions
from pysheet.gui.code_views import CodeDock
from pysheet.gui.console import is_complete
from pysheet.gui.main_window import MainWindow
from pysheet.security.trust import TrustStore

from test_gui import no_modal_dialogs, wait_engine  # noqa: F401 - autouse fixture re-export


@pytest.fixture
def win(qtbot, tmp_path):
    w = MainWindow(AppSettings(str(tmp_path / "settings.json")), TrustStore(str(tmp_path / "trust.json")))
    qtbot.addWidget(w)
    w.show()
    yield w
    w.controller.stack.mark_clean()
    w.close()


def key(win, ref):
    return win.controller.wb.key(ref, win.current_sheet_id)


def pump(win, seconds=0.3):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        QApplication.processEvents()
        win.controller.engine.process_messages(0.01)


def test_code_dock_run_defines_function_used_by_formula(qtbot, win):
    win.show_code(("global", None))
    editor = win.code_dock.pane.editor
    editor.setPlainText("def gain(pin, pout):\n    return pout - pin\n")
    assert win.code_dock.dirty_label.text()  # edited, not run
    assert win.controller.wb.global_code == ""  # not committed yet
    win.controller.edit_cell(key(win, "A1"), "-3")
    win.controller.edit_cell(key(win, "B1"), "7")
    win.controller.edit_cell(key(win, "C1"), '=gain(cell("A1"), cell("B1"))')
    win.code_dock.run()
    wait_engine(qtbot, win)
    assert win.controller.wb.global_code.startswith("def gain")
    assert win.controller.wb.cell(key(win, "C1")).value == 10
    assert win.code_dock.dirty_label.text() == ""
    # Code edits are undoable workbook operations; the editor follows undo
    editor.setPlainText("def gain(pin, pout):\n    return 2 * (pout - pin)\n")
    win.code_dock.run()
    wait_engine(qtbot, win)
    assert win.controller.wb.cell(key(win, "C1")).value == 20
    win.view.setFocus()
    win.undo()
    assert "2 *" not in editor.toPlainText()


def test_new_window_shares_document_and_floats(qtbot, win):
    win.show_code(("global", None))
    dock = win.open_code_window(("global", None))
    assert dock.isFloating() and dock.pinned
    dock.pane.editor.setPlainText("X = 1\n")
    assert win.code_dock.pane.editor.toPlainText() == "X = 1\n"
    dock.close()
    QApplication.processEvents()
    assert all(not d.pinned or not d.isVisible() for d in win.findChildren(CodeDock))


def test_sheet_and_module_scopes(qtbot, win):
    sid = win.current_sheet_id
    win.controller.set_code("module", "rfutils", "def double(x):\n    return 2 * x\n")
    win.show_code(("sheet", sid))
    win.code_dock.pane.editor.setPlainText("import rfutils\nK = rfutils.double(21)\n")
    win.controller.edit_cell(key(win, "A1"), "=K")
    win.code_store.commit_all()
    win.run_all()
    wait_engine(qtbot, win)
    assert win.controller.wb.cell(key(win, "A1")).value == 42
    labels = [win.code_dock.scope_box.itemText(i) for i in range(win.code_dock.scope_box.count())]
    assert "Module: rfutils" in labels and any(l.startswith("Sheet:") for l in labels)


def test_cell_editor_multiline_formula_and_script(qtbot, win):
    win.view.go_to(0, 0)
    win.open_cell_editor()
    ce = win.cell_editor
    assert ce.isVisible() and ce.address.text().endswith("A1")
    ce.pane.editor.setPlainText("values = [1, 2, 3]\ntotal = 0\nfor v in values:\n    total += v\ntotal")
    assert ce.dirty
    ce.apply()
    cell = win.controller.wb.cell(key(win, "A1"))
    assert cell.kind is CellType.FORMULA and cell.source.endswith("total")
    # Script cell edited and run from the editor (M5 acceptance flow)
    win.view.go_to(0, 3)
    win.open_cell_editor()
    ce.kind_box.setCurrentIndex(ce.kind_box.findData(CellType.SCRIPT))
    ce.pane.editor.setPlainText("for r in range(3):\n    sheet.cell(r + 1, 0).value = (r + 1) * 10")
    ce.apply_and_run()
    wait_engine(qtbot, win)
    assert [win.controller.wb.cell(key(win, "A%d" % i)).value for i in (2, 3, 4)] == [10, 20, 30]
    assert win.controller.wb.cell(key(win, "A1")).value == 6


def test_cell_editor_keeps_unapplied_edits_when_selection_moves(qtbot, win):
    win.controller.edit_cell(key(win, "A1"), "=1")
    win.view.go_to(0, 0)
    win.open_cell_editor()
    win.cell_editor.pane.editor.setPlainText("2")
    win.view.go_to(5, 5)
    win._refresh_panels()
    assert win.cell_editor.key == key(win, "A1") and win.cell_editor.dirty
    win.cell_editor.revert()
    win.view.go_to(4, 4)
    win._refresh_panels()
    assert win.cell_editor.key == key(win, "E5")


def test_console_repl_and_history(qtbot, win):
    win.run_all()
    wait_engine(qtbot, win)
    inp = win.console.input
    inp.setFocus()
    inp.setPlainText("x = 21")
    qtbot.keyClick(inp, Qt.Key_Return)
    wait_engine(qtbot, win)
    inp.setPlainText("x * 2")
    qtbot.keyClick(inp, Qt.Key_Return)
    wait_engine(qtbot, win)
    out = win.console.text.toPlainText()
    assert ">>> x * 2" in out and "\n42\n" in out
    # history navigation
    qtbot.keyClick(inp, Qt.Key_Up)
    assert inp.toPlainText() == "x * 2"
    qtbot.keyClick(inp, Qt.Key_Up)
    assert inp.toPlainText() == "x = 21"
    qtbot.keyClick(inp, Qt.Key_Down)
    qtbot.keyClick(inp, Qt.Key_Down)
    assert inp.toPlainText() == ""
    kinds = [win.console.history.item(r, 1).text() for r in range(win.console.history.rowCount())]
    assert kinds.count("console") == 2
    assert all(win.console.history.item(r, 4).text() == "ok" for r in range(win.console.history.rowCount()))


def test_console_multiline_input_completeness():
    assert is_complete("x = 1")
    assert not is_complete("for i in range(3):")
    assert not is_complete("for i in range(3):\n    print(i)")
    assert is_complete("for i in range(3):\n    print(i)\n")
    assert is_complete("1 +* 2")  # syntax error: let the session report it


def test_traceback_navigation_to_code_and_cell(qtbot, win):
    win.controller.set_code("global", None, "a = 1\nb = 2\nraise ValueError('boom')\n")
    win.controller.edit_cell(key(win, "B2"), "=x = 1\ny = 0\nx / y")
    win.run_all()
    wait_engine(qtbot, win)
    text = win.console.text.toPlainText()
    line = [l for l in text.splitlines() if 'File "<global>"' in l][0]
    from pysheet.gui.code_analysis import find_location

    win.navigate_to_location(find_location(line))
    assert win.code_dock.pane.editor.textCursor().blockNumber() == 2
    tb = win.controller.wb.cell(key(win, "B2")).error["traceback"]
    loc = find_location([l for l in tb.splitlines() if "line" in l][-1])
    assert loc.kind == "cell" and loc.line == 3
    win.navigate_to_location(loc)
    assert win.cell_editor.key == key(win, "B2")
    assert win.cell_editor.pane.editor.textCursor().blockNumber() == 2


def test_live_completion_in_code_dock(qtbot, win):
    win.controller.set_code("global", None, "measurement_gain = 3\n")
    win.run_all()
    wait_engine(qtbot, win)
    win.show_code(("sheet", win.current_sheet_id))
    ed = win.code_dock.pane.editor
    ed.setFocus()
    qtbot.keyClicks(ed, "y = measur")
    pump(win, 1.0)
    assert ed.completer.popup().isVisible()
    assert "measurement_gain" in ed.completer.model().stringList()


def test_find_delegates_to_code_pane(qtbot, win):
    win.show_code(("global", None))
    ed = win.code_dock.pane.editor
    ed.setPlainText("alpha = 1\nbeta = alpha\n")
    ed.setFocus()
    QApplication.processEvents()
    win.show_find()
    bar = win.code_dock.pane.find_bar
    assert bar.isVisible()
    bar.find_edit.setText("alpha")
    assert bar.count.text() == "2"
    assert win.find_dialog is None  # grid find dialog not used


def test_folding_regions_basic():
    lines = ["def f():", "    x = 1", "", "    return x", "y = 2"]
    assert fold_regions(lines) == {0: 3}
