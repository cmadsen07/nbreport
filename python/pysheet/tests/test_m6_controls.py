"""Milestone 6: embedded controls, callbacks, change events, script undo history."""

import pytest

from pysheet.app.controller import EditError, WorkbookController
from pysheet.app.settings import AppSettings
from pysheet.calculation.engine import ScriptDoneEvent
from pysheet.core import commands as C
from pysheet.core.cell import CellContent, CellType
from pysheet.core.controls import control_of, control_value, dropdown_options, normalize_control, snap_slider
from pysheet.kernel.controls import ControlError
from pysheet.persistence.workbook_file import load_workbook, save_workbook
from pysheet.security.trust import TrustStore, fingerprint

from test_engine import Harness


@pytest.fixture
def ctl(tmp_path):
    c = WorkbookController(AppSettings(str(tmp_path / "s.json")), TrustStore(str(tmp_path / "t.json")))
    events = []
    c.engine.subscribe(events.append)
    c.events = events
    yield c
    c.shutdown()


def k(c, ref):
    return c.wb.key(ref, c.wb.sheets[0].id)


def idle(c, timeout=30):
    assert c.engine.wait_idle(timeout)


def value(c, ref):
    cell = c.wb.cell(k(c, ref))
    return None if cell is None else cell.value


def console(c):
    from pysheet.calculation.engine import ConsoleEvent

    return "".join(e.text for e in c.events if isinstance(e, ConsoleEvent))


# ------------------------------------------------------------------ spec
def test_normalize_control():
    assert normalize_control({"type": "button", "label": "Go", "callback": "run_it"}) == \
        {"type": "button", "label": "Go", "callback": "run_it"}
    s = normalize_control({"type": "slider", "min": 0, "max": 1, "step": 0.1, "link": "B2"})
    assert s["link"] == "B2" and s["step"] == 0.1
    for bad in ({"type": "knob"}, {"type": "button", "callback": "1abc"},
                {"type": "button", "callback": "f", "code": "x"}, {"type": "slider", "min": 2, "max": 1},
                {"type": "checkbox", "link": "A1:B2"}, {"type": "dropdown", "options": [object()]},
                {"type": "dropdown", "options": [1], "options_ref": "A1:A3"}):
        with pytest.raises(ControlError):
            normalize_control(bad)
    sl = normalize_control({"type": "slider", "min": 0, "max": 10, "step": 0.5})
    assert snap_slider(sl, 3.3) == 3.5 and snap_slider(sl, 99) == 10 and snap_slider(sl, -5) == 0
    assert snap_slider(normalize_control({"type": "slider", "min": 0, "max": 10, "step": 2}), 5) in (4, 6)


# ------------------------------------------------------------ acceptance
def test_m6_acceptance_button_populates_range_and_undo_history(ctl):
    """Spec M6: a button populates a range; modifications appear in undo history."""
    ctl.set_code("global", None,
                 "def fill_sweep(event):\n"
                 "    start = event.cell.row + 1\n"
                 "    sheet['A2:A11'] = [1.0 + 0.5 * i for i in range(10)]\n"
                 "    sheet['B1'] = 'filled by ' + event.cell.address\n")
    ctl.set_control(k(ctl, "D1"), {"type": "button", "label": "Fill sweep", "callback": "fill_sweep"})
    ctl.edit_cell(k(ctl, "C1"), '=sum(v or 0 for v in cells("A2:A11"))')
    ctl.engine.initialize()
    idle(ctl)
    depth = len(ctl.stack.history())
    ctl.engine.press_button(k(ctl, "D1"))
    idle(ctl)
    assert [value(ctl, "A%d" % r) for r in range(2, 12)] == [1.0 + 0.5 * i for i in range(10)]
    assert value(ctl, "B1") == "filled by D1"
    assert value(ctl, "C1") == pytest.approx(32.5)
    new = ctl.stack.history()[depth:]
    assert len(new) == 11                       # one undo entry per changed cell
    assert len({c.exec_id for c in new}) == 1   # all from the same button press
    assert all(c.exec_label.startswith("Button 'Fill sweep'") for c in new)
    assert new[0].label.startswith("Button 'Fill sweep' D1: A2")
    # Undo one change, then the rest of the run as a group
    ctl.stack.undo()
    assert value(ctl, "B1") is None and value(ctl, "A11") == 5.5
    assert ctl.stack.undo_group() == 10
    assert value(ctl, "A2") is None
    idle(ctl)
    assert value(ctl, "C1") == 0
    assert ctl.stack.redo_group() == 11  # redo restores the whole run
    idle(ctl)
    assert value(ctl, "C1") == pytest.approx(32.5)
    hist = [r for r in ctl.engine.history if r.kind == "callback"]
    assert hist and hist[-1].status == "ok" and "11 changes" in hist[-1].message


def test_inline_code_button_and_failure_rollback(ctl):
    ctl.set_control(k(ctl, "A1"), {"type": "button", "label": "Inline",
                                   "code": "event.cell.sheet['B1'] = event.kind\nsheet['B2'] = 2"})
    ctl.set_control(k(ctl, "A2"), {"type": "button", "label": "Broken",
                                   "code": "sheet['C1'] = 1\nraise RuntimeError('nope')"})
    ctl.set_control(k(ctl, "A3"), {"type": "button", "label": "Missing", "callback": "not_defined"})
    ctl.engine.initialize()
    idle(ctl)
    ctl.engine.press_button(k(ctl, "A1"))
    idle(ctl)
    assert value(ctl, "B1") == "button" and value(ctl, "B2") == 2
    ctl.engine.press_button(k(ctl, "A2"))
    idle(ctl)
    assert ctl.wb.cell(k(ctl, "C1")) is None
    assert "RuntimeError: nope" in console(ctl) and "rolled back" in console(ctl)
    ctl.engine.press_button(k(ctl, "A3"))
    idle(ctl)
    assert "not_defined" in console(ctl) and "not defined" in console(ctl)


def test_checkbox_linked_cell_recalc_and_callback_sees_results(ctl):
    ctl.set_code("global", None,
                 "log = []\n"
                 "def on_toggle(event):\n"
                 "    log.append((event.value, event.old_value, cell('C1')))\n"
                 "    sheet['D1'] = 'on' if event.value else 'off'\n")
    ctl.edit_cell(k(ctl, "B1"), "False")
    ctl.edit_cell(k(ctl, "C1"), '=100 if cell("B1") else 0')
    ctl.set_control(k(ctl, "A1"), {"type": "checkbox", "label": "Enable", "link": "B1", "callback": "on_toggle"})
    ctl.engine.initialize()
    idle(ctl)
    ctl.toggle_checkbox(k(ctl, "A1"))
    idle(ctl)
    assert value(ctl, "B1") is True and value(ctl, "C1") == 100 and value(ctl, "D1") == "on"
    assert control_value(ctl.wb, k(ctl, "A1"), control_of(ctl.wb.cell(k(ctl, "A1")))) is True
    ctl.engine.run_console("log", ctl.wb.sheets[0].id)
    idle(ctl)
    # callback ran after recalculation: it saw C1 == 100
    assert "(True, False, 100)" in console(ctl)
    labels = [c.label for c in ctl.stack.history()]
    assert "Checkbox toggled" in labels


def test_dropdown_and_slider(ctl):
    sid = ctl.wb.sheets[0].id
    for i, name in enumerate(["LNA", "Mixer", "PA"]):
        ctl.edit_cell((sid, 10 + i, 0), name)
    ctl.set_control(k(ctl, "B1"), {"type": "dropdown", "options_ref": "A11:A13"})
    assert dropdown_options(ctl.wb, k(ctl, "B1"), control_of(ctl.wb.cell(k(ctl, "B1")))) == ["LNA", "Mixer", "PA"]
    ctl.set_control_value(k(ctl, "B1"), "Mixer")
    assert value(ctl, "B1") == "Mixer"
    ctl.set_control(k(ctl, "B2"), {"type": "slider", "min": 0, "max": 2, "step": 0.25,
                                   "code": "sheet['C2'] = event.value * 10"})
    assert value(ctl, "B2") == 0  # default value
    ctl.engine.initialize()
    idle(ctl)
    old, new = ctl.set_control_value(k(ctl, "B2"), 1.3)
    assert (old, new) == (0, 1.25)
    idle(ctl)
    assert value(ctl, "C2") == 12.5
    # typing into a control cell keeps the control; clearing keeps it too
    ctl.clear([k(ctl, "B1")])
    assert control_of(ctl.wb.cell(k(ctl, "B1")))["type"] == "dropdown"
    ctl.set_control(k(ctl, "B1"), None)
    assert control_of(ctl.wb.cell(k(ctl, "B1"))) is None
    with pytest.raises(EditError):
        ctl.set_control(k(ctl, "B3"), {"type": "slider", "min": 3, "max": 1})


def test_callback_not_run_before_initialisation(ctl):
    ctl.set_control(k(ctl, "A1"), {"type": "checkbox", "code": "sheet['B1'] = 1"})
    ctl.toggle_checkbox(k(ctl, "A1"))
    assert value(ctl, "A1") is True
    assert "did not run" in console(ctl)


def test_scripts_create_controls_and_persistence(ctl, tmp_path):
    ctl.set_code("global", None, "def import_data():\n    sheet['A5'] = 'imported'\n")
    ctl.set_contents([(k(ctl, "E1"), CellContent(CellType.SCRIPT,
        "sheet.add_button('D2', text='Import data', callback='import_data')\n"
        "sheet.add_checkbox('D3', label='Verbose', value=True)\n"
        "sheet.add_dropdown('D4', options=['a', 'b'])\n"
        "sheet.add_slider('D5', min=0, max=1, step=0.1, value=0.33)\n"
        "assert sheet['D3'].control['type'] == 'checkbox'\n"))])
    ctl.engine.initialize()
    idle(ctl)
    ctl.engine.run_script(k(ctl, "E1"))
    idle(ctl)
    assert control_of(ctl.wb.cell(k(ctl, "D2"))) == {"type": "button", "label": "Import data", "callback": "import_data"}
    assert value(ctl, "D3") is True and value(ctl, "D4") == "a" and value(ctl, "D5") == pytest.approx(0.3)
    ctl.engine.press_button(k(ctl, "D2"))
    idle(ctl)
    assert value(ctl, "A5") == "imported"
    path = str(tmp_path / "controls.pysheet")
    save_workbook(ctl.wb, path)
    wb2 = load_workbook(path)
    assert control_of(wb2.cell(wb2.key("D2", wb2.sheets[0].id)))["callback"] == "import_data"
    # Callback code is executable content: editing it invalidates trust
    fp = fingerprint(ctl.wb)
    ctl.set_control(k(ctl, "D2"), {"type": "button", "label": "Import data", "code": "import os"})
    assert fingerprint(ctl.wb) != fp
    # Formulas cannot add controls
    ctl.edit_cell(k(ctl, "F1"), "=sheet.add_button('F2')")
    idle(ctl)
    assert "WorkbookWriteError" in ctl.wb.cell(k(ctl, "F1")).error["message"]


def test_on_change_handlers():
    h = Harness()
    h.stack.push(C.SetCode("global", None,
        "calls = []\n"
        "@on_change('Sheet1!A1:A10')\n"
        "def track(event):\n"
        "    calls.append([(c.address, old, new) for c, old, new in event.changes])\n"
        "    sheet['B1'] = sum(v for v in cells('A1:A10') if isinstance(v, (int, float)))\n"
        "def guard(event):\n"
        "    if event.value == 'bad':\n"
        "        sheet['C1'] = 'should be rolled back'\n"
        "        raise ValueError('rejected')\n"
        "on_change('Sheet1!E1', guard)\n"))
    h.engine.initialize()
    h.idle()
    h.set("A1", "5")
    h.idle()
    assert h.value("B1") == 5
    h.set_many([("A2", "1"), ("A3", "2")])  # one paste -> one event with two changes
    h.idle()
    assert h.value("B1") == 8
    h.engine.run_console("calls[-1]", h.sid)
    h.idle()
    assert "('A2', None, 1), ('A3', None, 2)" in h.console()
    # undo / script edits do not trigger handlers (no recursion)
    h.stack.undo()   # the handler's own B1 change
    h.stack.undo()   # the user's paste -> no handler call, so B1 is not recomputed
    h.idle()
    assert h.cell("A2") is None and h.value("B1") == 5
    h.stack.redo()
    h.stack.redo()
    h.idle()
    assert h.value("B1") == 8
    h.stack.push(C.SetContents([(h.k("Z1"), CellContent(CellType.SCRIPT, "sheet['A5'] = 100"))]))
    h.engine.run_script(h.k("Z1"))
    h.idle()
    assert h.value("A5") == 100 and h.value("B1") == 8
    # failing handler rolls back its own edits; the user's edit stays
    h.set("E1", "bad")
    h.idle()
    assert h.value("E1") == "bad" and h.cell("C1") is None
    assert "rejected" in h.console()
    # a fresh Run re-registers handlers without duplicating them
    h.engine.initialize()
    h.idle()
    assert h.engine._handler_count == 2
    events_before = len([e for e in h.events if isinstance(e, ScriptDoneEvent)])
    h.set("Q1", "1")  # outside every watched range: no handler runs, nothing logged
    h.idle()
    assert len([e for e in h.events if isinstance(e, ScriptDoneEvent)]) == events_before
    h.close()
