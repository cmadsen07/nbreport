"""Clicking cells while typing a formula inserts cell("B1") / cells("B1:C3")."""

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from pysheet.app.recovery import RecoveryManager
from pysheet.app.settings import AppSettings
from pysheet.core.cell import CellType
from pysheet.core.worksheet import Worksheet
from pysheet.core import commands as C
from pysheet.gui.grid import CellEditor, expects_reference, reference_text
from pysheet.gui.main_window import MainWindow
from pysheet.security.trust import TrustStore

from test_gui import no_modal_dialogs  # noqa: F401 - autouse fixture re-export


@pytest.fixture
def win(qtbot, tmp_path):
    w = MainWindow(AppSettings(str(tmp_path / "settings.json")), TrustStore(str(tmp_path / "trust.json")),
                   recovery=RecoveryManager(str(tmp_path / "rec")), check_recovery=False)
    qtbot.addWidget(w)
    w.resize(1200, 800)
    w.show()
    yield w
    w.controller.stack.mark_clean()
    w.close()


def center(win, row, col):
    return win.view.visualRect(win.model.index(row, col)).center()


def click(win, row, col):
    QTest.mouseClick(win.view.viewport(), Qt.LeftButton, Qt.NoModifier, center(win, row, col))


def drag(win, a, b):
    vp = win.view.viewport()
    QTest.mousePress(vp, Qt.LeftButton, Qt.NoModifier, center(win, *a))
    p = QPointF(center(win, *b))
    QApplication.sendEvent(vp, QMouseEvent(QEvent.MouseMove, p, vp.mapToGlobal(p), Qt.NoButton, Qt.LeftButton, Qt.NoModifier))
    QTest.mouseRelease(vp, Qt.LeftButton, Qt.NoModifier, center(win, *b))


def start_edit(qtbot, win, row, col, text):
    win.view.go_to(row, col)
    win.view.setFocus()
    qtbot.keyClicks(win.view, text[0])
    editor = QApplication.focusWidget()
    assert isinstance(editor, CellEditor)
    if len(text) > 1:
        qtbot.keyClicks(editor, text[1:])
    return editor


def test_click_inserts_reference_in_cell_editor(qtbot, win):
    sid = win.current_sheet_id
    editor = start_edit(qtbot, win, 0, 0, "=")
    click(win, 0, 1)
    assert editor.toPlainText() == '=cell("B1")'
    assert win.view.currentIndex().column() == 0          # still editing A1
    click(win, 2, 2)                                      # clicking again replaces the reference
    assert editor.toPlainText() == '=cell("C3")'
    qtbot.keyClicks(editor, " * ")
    drag(win, (1, 1), (3, 2))                             # dragging gives a range
    assert editor.toPlainText() == '=cell("C3") * cells("B2:C4")'
    assert win.view.ref_region == (1, 1, 3, 2)
    qtbot.keyClick(editor, Qt.Key_Return)
    cell = win.controller.wb.cell((sid, 0, 0))
    assert cell.kind is CellType.FORMULA and cell.source == 'cell("C3") * cells("B2:C4")'


def test_click_commits_when_no_reference_is_expected(qtbot, win):
    sid = win.current_sheet_id
    editor = start_edit(qtbot, win, 0, 0, "=1+2")         # complete formula: a click is a normal click
    assert not expects_reference(editor, None)
    editor2 = start_edit(qtbot, win, 3, 0, "hello")
    assert not expects_reference(editor2, None)           # plain values never point
    del sid


def test_formula_bar_pointing_and_other_sheet(qtbot, win):
    c = win.controller
    s1 = win.current_sheet_id
    c.stack.push(C.AddSheet(Worksheet("s-data", "My data")))
    win.tabs.setCurrentIndex(0)
    win.view.go_to(4, 0)
    bar = win.formula_bar.editor
    bar.setFocus()
    win._bar_target = (s1, 4, 0)
    bar.set_text("=sum(")
    cur = bar.textCursor()
    cur.movePosition(cur.MoveOperation.End)
    bar.setTextCursor(cur)
    drag(win, (0, 1), (2, 1))
    assert bar.toPlainText() == '=sum(cells("B1:B3")'
    assert win.view.currentIndex().row() == 4             # selection did not move
    bar.insertPlainText(") + ")
    win.tabs.setCurrentIndex(1)                           # point at a cell on another sheet
    click(win, 1, 0)
    assert bar.toPlainText() == """=sum(cells("B1:B3")) + cell("'My data'!A2")"""
    win._commit_formula_bar(bar.toPlainText())
    assert c.wb.cell((s1, 4, 0)).source == """sum(cells("B1:B3")) + cell("'My data'!A2")"""
    assert win.current_sheet_id == s1                     # back on the edited sheet


def test_reference_text():
    from pysheet.core.workbook import Workbook

    wb = Workbook()
    sid = wb.sheets[0].id
    assert reference_text(wb, sid, sid, 0, 1, 0, 1) == 'cell("B1")'
    assert reference_text(wb, sid, sid, 4, 2, 1, 0) == 'cells("A2:C5")'
    assert reference_text(wb, "other", sid, 0, 0, 0, 0) == 'cell("Sheet1!A1")'


def test_click_on_the_edited_cell_keeps_editing(qtbot, win):
    from PySide6.QtWidgets import QAbstractItemView

    sid = win.current_sheet_id
    editor = start_edit(qtbot, win, 3, 0, "[1, 2]")
    click(win, 3, 0)
    assert win.view.state() == QAbstractItemView.EditingState
    assert editor.toPlainText() == "[1, 2]"
    qtbot.keyClick(editor, Qt.Key_Return)
    assert win.controller.wb.cell((sid, 3, 0)).value == [1, 2]
