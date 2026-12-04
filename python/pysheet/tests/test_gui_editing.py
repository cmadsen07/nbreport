"""GUI: insert/delete rows and columns, moving and filling by mouse, Ctrl+Enter,
cut = move, reference highlighting, size reset, export dialogs."""

import os

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from pysheet.core.cell import CellType
from pysheet.gui.grid import CellEditor

from test_gui import no_modal_dialogs  # noqa: F401 - autouse fixture re-export
from test_point_mode import click, start_edit, win  # noqa: F401 - fixture re-export


def sid(win):
    return win.current_sheet_id


def cell(win, r, c):
    return win.controller.wb.cell((sid(win), r, c))


def put(win, items):
    from pysheet.core.parsing import parse_input

    win.controller.set_contents([((sid(win), r, c), parse_input(text)) for (r, c), text in items.items()])


def mouse_drag(win, start: QPoint, end: QPoint, modifiers=Qt.NoModifier):
    vp = win.view.viewport()
    QTest.mousePress(vp, Qt.LeftButton, modifiers, start)
    p = QPointF(end)
    QApplication.sendEvent(vp, QMouseEvent(QEvent.MouseMove, p, vp.mapToGlobal(p), Qt.NoButton, Qt.LeftButton, modifiers))
    QTest.mouseRelease(vp, Qt.LeftButton, modifiers, end)
    QApplication.processEvents()


def rect(win, r, c):
    return win.view.visualRect(win.model.index(r, c))


# --------------------------------------------------------- insert / delete
def test_insert_and_delete_rows_from_header_menu(qtbot, win):
    put(win, {(0, 0): "1", (1, 0): "2", (0, 1): '=cell("A2") * 10'})
    win.settings.set("adjust_references_on_copy", "always")
    chosen = {}

    def run_menu(menu, pos):
        actions = {a.text(): a for a in menu.actions()}
        chosen["labels"] = list(actions)
        assert chosen["pick"] in actions, list(actions)
        actions[chosen["pick"]].trigger()

    win._exec_menu = run_menu
    chosen["pick"] = "Insert 1 row above"
    win._header_menu("row", QPoint(5, win.view.verticalHeader().sectionViewportPosition(1) + 5))
    assert cell(win, 2, 0).value == 2 and cell(win, 1, 0) is None
    assert cell(win, 0, 1).source == 'cell("A3") * 10'
    assert "Reset height" in chosen["labels"] and "Delete row" in chosen["labels"]
    # delete it again through the Edit action (whole row selected)
    win.view.selectRow(1)
    win.actions["edit.delete_rows"].trigger()
    assert cell(win, 1, 0).value == 2 and cell(win, 0, 1).source == 'cell("A2") * 10'
    # columns: select B, insert two columns via the generic action (whole columns -> columns)
    win.view.selectColumn(1)
    from PySide6.QtCore import QItemSelectionModel

    win.view.selectionModel().select(win.model.index(0, 2), QItemSelectionModel.Select | QItemSelectionModel.Columns)
    win.actions["edit.insert_lines"].trigger()
    assert cell(win, 0, 3).source == 'cell("A2") * 10'
    win.controller.stack.undo()
    win.controller.stack.undo()
    assert cell(win, 1, 0) is None and cell(win, 2, 0).value == 2


def test_reset_row_height_and_column_width(qtbot, win):
    win.controller.resize(sid(win), "row", {2: 70})
    win.controller.resize(sid(win), "col", {1: 300})
    win.view.go_to(2, 1)
    win.actions["format.reset_height"].trigger()
    win.actions["format.reset_width"].trigger()
    sheet = win.controller.wb.sheet(sid(win))
    assert sheet.row_heights == {} and sheet.col_widths == {}
    assert win.view.rowHeight(2) == win.view.verticalHeader().defaultSectionSize()


# ------------------------------------------------------------ fill handle
def test_fill_handle_drag_copies_and_adjusts(qtbot, win):
    win.settings.set("adjust_references_on_copy", "always")
    put(win, {(0, 0): "5", (0, 1): '=cell("A1") + 1'})
    win.view.select_region((0, 0, 0, 1))
    QApplication.processEvents()
    handle = rect(win, 0, 1).bottomRight()
    assert win.view._hit_selection(handle) == "fill"
    mouse_drag(win, handle, rect(win, 3, 1).center())
    assert [cell(win, r, 0).value for r in range(4)] == [5, 5, 5, 5]
    assert cell(win, 3, 1).source == 'cell("A4") + 1'
    assert win.view.selected_regions() == [(0, 0, 3, 1)]


def test_fill_handle_respects_never_adjust(qtbot, win):
    win.settings.set("adjust_references_on_copy", "never")
    put(win, {(0, 0): '=cell("B1")'})
    win.view.go_to(0, 0)
    QApplication.processEvents()
    mouse_drag(win, rect(win, 0, 0).bottomRight(), rect(win, 0, 3).center())
    assert cell(win, 0, 3).source == 'cell("B1")'


def test_fill_asks_when_set_to_ask(qtbot, win, monkeypatch):
    put(win, {(0, 0): '=cell("B1")'})
    asked = []
    monkeypatch.setattr(type(win), "_ask_adjust", lambda self, contents: asked.append(1) or None)  # user cancels
    win.view.go_to(0, 0)
    QApplication.processEvents()
    mouse_drag(win, rect(win, 0, 0).bottomRight(), rect(win, 2, 0).center())
    assert asked and cell(win, 1, 0) is None


# ------------------------------------------------------------------ move
def test_drag_selection_border_moves_cells(qtbot, win):
    put(win, {(1, 1): "7", (0, 0): '=cell("B2") * 2'})
    win.view.go_to(1, 1)
    QApplication.processEvents()
    r = rect(win, 1, 1)
    edge = QPoint(r.center().x(), r.top() + 1)
    assert win.view._hit_selection(edge) == "move"
    mouse_drag(win, edge, rect(win, 4, 3).center())
    assert cell(win, 1, 1) is None and cell(win, 4, 3).value == 7
    assert cell(win, 0, 0).source == 'cell("D5") * 2'
    assert win.view.currentIndex().row() == 4 and win.view.currentIndex().column() == 3


def test_ctrl_drag_copies(qtbot, win):
    win.settings.set("adjust_references_on_copy", "always")
    put(win, {(0, 0): "1", (0, 1): '=cell("A1")'})
    win.view.go_to(0, 1)
    QApplication.processEvents()
    r = rect(win, 0, 1)
    mouse_drag(win, QPoint(r.left() + 1, r.center().y()), rect(win, 2, 1).center(), Qt.ControlModifier)
    assert cell(win, 0, 1).source == 'cell("A1")' and cell(win, 2, 1).source == 'cell("A3")'


def test_click_on_outline_just_selects(qtbot, win):
    win.view.go_to(1, 1)
    QApplication.processEvents()
    r = rect(win, 1, 1)
    edge = QPoint(r.center().x(), r.bottom() - 1)
    mouse_drag(win, edge, edge)
    assert win.controller.stack.history() == [] or not win.controller.stack.can_undo()


def test_cut_and_paste_moves_with_references(qtbot, win):
    put(win, {(0, 0): "3", (2, 2): '=cell("A1") + 1'})
    win.view.go_to(0, 0)
    win.cut()
    assert win.view.cut_region == (sid(win), (0, 0, 0, 0))
    assert cell(win, 0, 0).value == 3  # nothing changes until pasted
    win.view.go_to(5, 5)
    win.paste()
    assert cell(win, 0, 0) is None and cell(win, 5, 5).value == 3
    assert cell(win, 2, 2).source == 'cell("F6") + 1'
    assert win.view.cut_region is None
    # Escape cancels a pending cut
    win.view.go_to(5, 5)
    win.cut()
    win.view.setFocus()
    QTest.keyClick(win.view, Qt.Key_Escape)
    assert win.view.cut_region is None and win._cut is None


def test_copy_paste_adjusts_when_always(qtbot, win):
    win.settings.set("adjust_references_on_copy", "always")
    put(win, {(0, 0): '=cell("B1") + cell("$B$1")'})
    win.view.go_to(0, 0)
    win.copy()
    win.view.go_to(3, 2)
    win.paste()
    assert cell(win, 3, 2).source == 'cell("D4") + cell("$B$1")'


# ------------------------------------------------------------ Ctrl+Enter
def test_ctrl_enter_fills_selection(qtbot, win):
    win.settings.set("adjust_references_on_copy", "always")
    win.view.select_region((0, 2, 2, 2), (0, 2))
    win.view.setFocus()
    qtbot.keyClicks(win.view, "=")
    editor = QApplication.focusWidget()
    assert isinstance(editor, CellEditor)
    qtbot.keyClicks(editor, 'cell("A1") * 2')
    QTest.keyClick(editor, Qt.Key_Return, Qt.ControlModifier)
    QApplication.processEvents()
    assert [cell(win, r, 2).source for r in range(3)] == ['cell("A1") * 2', 'cell("A2") * 2', 'cell("A3") * 2']
    assert win.view.currentIndex().row() == 0  # stays on the active cell
    win.view.select_region((5, 0, 6, 1), (5, 0))
    win.view.setFocus()
    qtbot.keyClicks(win.view, "x")
    QTest.keyClick(QApplication.focusWidget(), Qt.Key_Return, Qt.ControlModifier)
    assert {cell(win, r, c).value for r in (5, 6) for c in (0, 1)} == {"x"}


def test_ctrl_enter_from_formula_bar(qtbot, win):
    win.view.select_region((0, 0, 1, 0), (0, 0))
    bar = win.formula_bar.editor
    bar.setFocus()
    QApplication.processEvents()
    bar.setPlainText("9")
    QTest.keyClick(bar, Qt.Key_Return, Qt.ControlModifier)
    assert cell(win, 0, 0).value == 9 and cell(win, 1, 0).value == 9


# ---------------------------------------------------- reference highlights
def test_references_highlighted_while_editing(qtbot, win):
    editor = start_edit(qtbot, win, 5, 5, '=cell("B2") + sum(cells("C1:C3")) + cell("B2")')
    regions = [region for region, _ in win.view.ref_highlights]
    assert regions == [(1, 1, 1, 1), (0, 2, 2, 2), (1, 1, 1, 1)]
    colors = [color.name() for _, color in win.view.ref_highlights]
    assert colors[0] == colors[2] != colors[1]  # same reference, same colour
    assert len(editor.extraSelections()) == 3
    QTest.keyClick(editor, Qt.Key_Escape)
    assert win.view.ref_highlights == []


def test_formula_bar_highlights(qtbot, win):
    win.view.go_to(0, 0)
    bar = win.formula_bar.editor
    bar.setFocus()
    QApplication.processEvents()
    bar.setPlainText('=cell("D4")')
    assert [r for r, _ in win.view.ref_highlights] == [(3, 3, 3, 3)]
    QTest.keyClick(bar, Qt.Key_Escape)
    assert win.view.ref_highlights == []


# ----------------------------------------------------------------- export
def test_export_actions(qtbot, win, tmp_path, monkeypatch):
    put(win, {(0, 0): "Name", (0, 1): "3.5"})
    target = {}
    monkeypatch.setattr(type(win), "_ask_save_path", lambda self, title, default, filters: target["path"])
    monkeypatch.setattr(type(win), "_csv_options", lambda self: {"delimiter": ";", "decimal": ",", "formatted": False})
    for kind, name in (("xlsx", "out.xlsx"), ("csv", "out.csv"), ("html", "out.html")):
        target["path"] = str(tmp_path / name)
        assert win.export_dialog(kind) == target["path"]
        assert os.path.getsize(target["path"]) > 0
    assert open(str(tmp_path / "out.csv"), encoding="utf-8-sig").read().splitlines()[0] == "Name;3,5"
    assert win.actions["file.export_xlsx"].text().startswith("Excel")


def test_late_result_does_not_overwrite_typing(qtbot, win):
    """A calculation result for the cell being edited (model dataChanged)
    must not replace the text being typed."""
    put(win, {(0, 0): "=2 ** 8"})
    editor = start_edit(qtbot, win, 0, 0, "=2 * ")
    idx = win.model.index(0, 0)
    win.model.dataChanged.emit(idx, idx)
    QApplication.processEvents()
    assert editor.toPlainText() == "=2 * "
    win.controller.wb.notify_results([(sid(win), 0, 0)])
    QApplication.processEvents()
    assert editor.toPlainText() == "=2 * "
    QTest.keyClick(editor, Qt.Key_Escape)
