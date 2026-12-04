"""Milestone 5: kernel/engine features behind the editors."""

import time

import pytest

from pysheet.calculation.engine import ConsoleEvent, HistoryEvent
from pysheet.core import commands as C
from pysheet.core.cell import CellContent, CellType
from pyshared.kernel.completion import complete

from test_engine import Harness


@pytest.fixture
def h():
    harness = Harness()
    yield harness
    harness.close()


def test_m5_acceptance_define_use_script(h):
    """Spec M5 acceptance: define a function, use it from a formula, then run
    a script that edits workbook cells."""
    h.stack.push(C.SetCode("global", None, "def gain_db(pin, pout):\n    return pout - pin\n"))
    h.set_many([("A1", "-10"), ("B1", "5"), ("C1", '=gain_db(cell("A1"), cell("B1"))')])
    h.stack.push(C.SetContents([(h.k("D1"), CellContent(
        CellType.SCRIPT,
        "for i in range(5):\n"
        "    sheet.cell(i + 2, 0).value = -10 + i\n"
        "    sheet.cell(i + 2, 1).value = 5 + 2 * i\n"
        "    sheet.cell(i + 2, 2).formula = 'gain_db(cell(\"A%d\"), cell(\"B%d\"))' % (i + 3, i + 3)\n"))]))
    h.engine.initialize()
    h.idle()
    assert h.value("C1") == 15
    h.engine.run_script(h.k("D1"))
    h.idle()
    assert [h.value("C%d" % r) for r in range(3, 8)] == [15, 16, 17, 18, 19]
    # Redefining the function updates every formula that uses it
    h.stack.push(C.SetCode("global", None, "def gain_db(pin, pout):\n    return 2 * (pout - pin)\n"))
    h.engine.run_definitions("global")
    h.idle()
    assert h.value("C1") == 30 and h.value("C7") == 38


def test_completion_static_function():
    import math

    ns = {"math": math, "my_value": 3, "my_func": lambda: 1}
    prefix, items = complete("x = my_", [ns])
    assert prefix == "my_" and ("my_value", "variable") in items and ("my_func", "function") in items
    prefix, items = complete("math.sq", [ns])
    assert prefix == "sq" and ("sqrt", "function") in items
    _, items = complete("pri", [ns])
    assert ("print", "function") in items
    _, items = complete("whi", [ns])
    assert ("while", "keyword") in items


def test_completion_does_not_run_properties():
    calls = []

    class Thing:
        @property
        def expensive(self):
            calls.append(1)
            return 1

        def method(self):
            return 2

    ns = {"t": Thing()}
    _, items = complete("t.", [ns])
    names = dict(items)
    assert names["expensive"] == "property" and names["method"] == "function"
    _, items = complete("t.expensive.", [ns])
    assert items == [] and calls == []


def test_live_completions_from_session(h):
    h.stack.push(C.SetCode("global", None, "import numpy as np\nmeasurement_gain = 3\nclass Probe:\n    def sweep(self):\n        pass\nprobe = Probe()\n"))
    h.engine.initialize()
    h.idle()
    got = {}

    def cb(prefix, items):
        got["prefix"] = prefix
        got["items"] = dict(items)

    assert h.engine.request_completions("x = measur", h.sid, cb)
    deadline = time.monotonic() + 10
    while "items" not in got and time.monotonic() < deadline:
        h.engine.process_messages(0.05)
    assert got["items"].get("measurement_gain") == "variable"
    got.clear()
    h.engine.request_completions("probe.sw", h.sid, cb)
    while "items" not in got and time.monotonic() < deadline:
        h.engine.process_messages(0.05)
    assert "sweep" in got["items"]
    got.clear()
    h.engine.request_completions("np.lins", h.sid, cb)
    while "items" not in got and time.monotonic() < deadline:
        h.engine.process_messages(0.05)
    assert "linspace" in got["items"]


def test_completions_answered_while_busy(h):
    h.stack.push(C.SetCode("global", None, "busy_marker = 1\n"))
    h.set("A1", "=import time\ntime.sleep(3)\n1")
    h.engine.initialize()
    deadline = time.monotonic() + 10
    while not h.engine._batch_inflight and time.monotonic() < deadline:
        h.engine.process_messages(0.02)
    got = {}
    t0 = time.monotonic()
    h.engine.request_completions("busy_m", h.sid, lambda p, items: got.setdefault("items", dict(items)))
    while "items" not in got and time.monotonic() - t0 < 2.5:
        h.engine.process_messages(0.02)
    assert "busy_marker" in got.get("items", {}), "completion blocked by running calculation"
    h.engine.cancel()
    h.idle()


def test_console_repl_persistent_and_echo(h):
    h.set("A1", "5")
    h.engine.initialize()
    h.idle()
    h.engine.run_console("x = cell('A1') * 2", h.sid)
    h.idle()
    h.engine.run_console("x + 1", h.sid)
    h.idle()
    outs = [e.text for e in h.events if isinstance(e, ConsoleEvent) and e.source == "console"]
    assert outs[-1].strip() == "11"
    # Console may write to the workbook (undoable) ...
    h.engine.run_console("sheet['B1'] = x", h.sid)
    h.idle()
    assert h.value("B1") == 10
    # ... and failures roll back
    h.engine.run_console("sheet['B2'] = 1\n1/0", h.sid)
    h.idle()
    assert h.cell("B2") is None
    assert "ZeroDivisionError" in h.console()
    # Variables live in the sheet namespace, visible to formulas
    h.set("C1", "=x * 100")
    h.idle()
    assert h.value("C1") == 1000
    kinds = [e.record.kind for e in h.events if isinstance(e, HistoryEvent)]
    assert "console" in kinds and "calc" in kinds and "run" not in kinds  # no definitions blocks


def test_history_records(h):
    h.stack.push(C.SetCode("global", None, "A = 1\n"))
    h.set("A1", "=A")
    h.engine.initialize()
    h.idle()
    recs = h.engine.history
    assert [r.kind for r in recs][:2] == ["run", "calc"]
    assert all(r.status == "ok" and r.duration is not None for r in recs)


def test_module_paths_relative_and_reload(h, tmp_path):
    libdir = tmp_path / "lib"
    libdir.mkdir()
    (libdir / "rfhelpers.py").write_text("def vswr(g):\n    return (1 + abs(g)) / (1 - abs(g))\n")
    h.engine.base_dir = str(tmp_path)
    h.stack.push(C.SetSettings({"module_paths": ["lib"]}))
    h.stack.push(C.SetCode("global", None, "import rfhelpers\n"))
    h.set("A1", "=rfhelpers.vswr(0.5)")
    h.engine.initialize()
    h.idle()
    assert h.value("A1") == pytest.approx(3.0)
    (libdir / "rfhelpers.py").write_text("def vswr(g):\n    return 42\n")
    h.engine.initialize()  # full Run re-imports external modules
    h.idle()
    assert h.value("A1") == 42


def test_import_module_file(tmp_path):
    from pysheet.app.controller import EditError, WorkbookController
    from pysheet.app.settings import AppSettings
    from pysheet.security.trust import TrustStore

    src = tmp_path / "filters.py"
    src.write_text("def lp(x):\n    return x\n")
    ctl = WorkbookController(AppSettings(str(tmp_path / "s.json")), TrustStore(str(tmp_path / "t.json")))
    assert ctl.import_module_file(str(src)) == "filters"
    assert ctl.wb.modules["filters"].startswith("def lp")
    bad = tmp_path / "my-module.py"
    bad.write_text("x = 1\n")
    with pytest.raises(EditError):
        ctl.import_module_file(str(bad))
    ctl.stack.undo()
    assert "filters" not in ctl.wb.modules
    ctl.shutdown()
