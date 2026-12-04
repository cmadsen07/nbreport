"""Milestone 6 GUI tests: operating controls with mouse/keyboard, dialogs, undo history."""

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from pysheet.app.settings import AppSettings
from pysheet.core.controls import control_of
from pysheet.gui.dialogs import ControlDialog
from pysheet.gui.main_window import MainWindow
from pysheet.gui.spreadsheet_model import ControlRole
from pysheet.security.trust import TrustStore

from test_gui import no_modal_dialogs, wait_engine  # noqa: F401 - autouse fixture re-export


@pytest.fixture
def win(qtbot, tmp_path):
    w = MainWindow(AppSettings(str(tmp_path / "settings.json")), TrustStore(str(tmp_path / "trust.json")))
    qtbot.addWidget(w)
    w.resize(1200, 800)
    w.show()
    yield w
    w.controller.stack.mark_clean()
    w.close()


def key(win, ref):
    return win.controller.wb.key(ref, win.current_sheet_id)


def value(win, ref):
    cell = win.controller.wb.cell(key(win, ref))
    return None if cell is None else cell.value


def center(win, row, col):
    win.view.scrollTo(win.model.index(row, col))
    return win.view.visualRect(win.model.index(row, col)).center()


def test_button_click_populates_range_and_undo_history(qtbot, win):
    """M6 acceptance through the GUI."""
    win.controller.set_code("global", None,
                            "def populate(event):\n"
                            "    sheet['A1:A5'] = [10, 20, 30, 40, 50]\n")
    win.controller.set_control(key(win, "C1"), {"type": "button", "label": "Populate", "callback": "populate"})
    assert win.model.data(win.model.index(0, 2), ControlRole)[0]["label"] == "Populate"
    # Clicking before Run asks to initialise (auto-answered Yes), then runs the callback
    QTest.mouseClick(win.view.viewport(), Qt.LeftButton, Qt.NoModifier, center(win, 0, 2))
    wait_engine(qtbot, win)
    assert [value(win, "A%d" % i) for i in range(1, 6)] == [10, 20, 30, 40, 50]
    # The undo history panel shows each change, grouped by the run
    win.undo_dock.show()
    win.undo_dock.raise_()
    QApplication.processEvents()
    items = [win.undo_panel.list.item(i).text() for i in range(win.undo_panel.list.count())]
    assert sum(1 for t in items if t.startswith("Button 'Populate' C1:")) == 5
    # Click the entry before the run -> everything from the run is undone
    first_run_row = next(i for i, t in enumerate(items) if t.startswith("Button 'Populate'"))
    win.undo_panel._clicked(win.undo_panel.list.item(first_run_row - 1))
    assert value(win, "A1") is None
    win.view.setFocus()
    win.controller.stack.redo_group()
    assert value(win, "A5") == 50


def test_checkbox_click_and_space_key(qtbot, win):
    win.controller.set_control(key(win, "B2"), {"type": "checkbox", "label": "On", "link": "D2"})
    QTest.mouseClick(win.view.viewport(), Qt.LeftButton, Qt.NoModifier, center(win, 1, 1))
    assert value(win, "D2") is True
    win.view.setFocus()
    QTest.keyClick(win.view, Qt.Key_Space)
    assert value(win, "D2") is False
    assert win.view.currentIndex().row() == 1 and win.view.currentIndex().column() == 1
    # Control cells are not text-editable: typing does not open an editor
    QTest.keyClicks(win.view, "x")
    assert win.view.state() != win.view.State.EditingState
    assert control_of(win.controller.wb.cell(key(win, "B2")))["type"] == "checkbox"


def test_slider_drag_sets_snapped_value(qtbot, win):
    win.controller.set_control(key(win, "A1"), {"type": "slider", "min": 0, "max": 10, "step": 1})
    win.view.setColumnWidth(0, 260)
    QApplication.processEvents()
    rect = win.view.visualRect(win.model.index(0, 0))
    from pysheet.gui.grid import slider_track

    track = slider_track(rect)
    y = rect.center().y()
    vp = win.view.viewport()
    QTest.mousePress(vp, Qt.LeftButton, Qt.NoModifier, QPoint(track.left() + 1, y))
    QTest.mouseMove(vp, QPoint(track.left() + int(track.width() * 0.71), y))
    assert win.view.slider_drag is not None and win.view.slider_drag[1] == 7  # live preview
    assert value(win, "A1") == 0  # nothing committed while dragging
    QTest.mouseRelease(vp, Qt.LeftButton, Qt.NoModifier, QPoint(track.left() + int(track.width() * 0.71), y))
    assert value(win, "A1") == 7
    win.view.setFocus()
    QTest.keyClick(win.view, Qt.Key_Plus)
    assert value(win, "A1") == 8
    assert len(win.controller.stack.history()) == 3  # insert + drag + step


def test_control_dialog_spec_and_validation(qtbot, win):
    dlg = ControlDialog({"type": "dropdown"}, ["alpha", "mod.beta"], "B3", win, "dropdown")
    dlg.label_edit.setText("Part")
    dlg.options_edit.setPlainText("LNA\nMixer\n3")
    dlg.cb_func.setChecked(True)
    dlg.func_box.setCurrentText("mod.beta")
    dlg._accept()
    assert dlg.result_spec == {"type": "dropdown", "label": "Part", "callback": "mod.beta", "options": ["LNA", "Mixer", 3]}
    bad = ControlDialog({"type": "slider"}, [], "B3", win, "slider")
    bad.min_spin.setValue(5)
    bad.max_spin.setValue(1)
    bad._accept()
    assert "min must be less" in bad.error.text()


def test_dropdown_action_and_context_menu_items(qtbot, win, monkeypatch):
    win.controller.set_control(key(win, "A1"), {"type": "dropdown", "options": ["x", "y"]})
    assert win.model.data(win.model.index(0, 0), ControlRole)[1] == "x"
    chosen = {}

    def fake_exec(menu, pos):
        acts = [act for act in menu.actions() if act.text() == "y"]
        chosen["n"] = len(menu.actions())
        acts[0].trigger()

    monkeypatch.setattr(win, "_exec_menu", fake_exec)
    QTest.mouseClick(win.view.viewport(), Qt.LeftButton, Qt.NoModifier, center(win, 0, 0))
    assert chosen["n"] == 2 and value(win, "A1") == "y"
    win.view.go_to(0, 0)
    win.remove_control()
    assert control_of(win.controller.wb.cell(key(win, "A1"))) is None
