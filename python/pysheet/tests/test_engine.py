"""End-to-end tests: model + engine + real worker processes."""

import time

import pytest

from pysheet.calculation.engine import (
    CancelUnresponsiveEvent,
    ConsoleEvent,
    Engine,
    NotInitializedError,
    NotTrustedError,
    ScriptDoneEvent,
)
from pysheet.core import commands as C
from pysheet.core.cell import CalcState, CellContent, CellType
from pysheet.core.parsing import parse_input
from pysheet.core.workbook import Workbook
from pysheet.core.worksheet import Worksheet
from pysheet.persistence.workbook_file import load_workbook, save_workbook


class Harness:
    def __init__(self, wb=None, trusted=True, **kw):
        self.wb = wb or Workbook()
        self.stack = C.UndoStack(self.wb)
        self.engine = Engine(self.wb, self.stack, trusted=trusted, **kw)
        self.events = []
        self.engine.subscribe(self.events.append)
        self.sid = self.wb.sheets[0].id

    def k(self, ref, sheet=None):
        return self.wb.key(ref, sheet or self.sid)

    def set(self, ref, text, sheet=None):
        self.stack.push(C.SetContents([(self.k(ref, sheet), parse_input(text))]))

    def set_many(self, items, sheet=None):
        self.stack.push(C.SetContents([(self.k(ref, sheet), parse_input(t)) for ref, t in items]))

    def value(self, ref, sheet=None):
        cell = self.wb.cell(self.k(ref, sheet))
        return None if cell is None else cell.value

    def cell(self, ref, sheet=None):
        return self.wb.cell(self.k(ref, sheet))

    def idle(self, timeout=30):
        assert self.engine.wait_idle(timeout), "engine did not become idle"

    def console(self):
        return "".join(e.text for e in self.events if isinstance(e, ConsoleEvent))

    def close(self):
        self.engine.shutdown()


def wait_worker_running(harness, settle=0.4):
    """Wait until the worker has started and is executing the dispatched code
    (a cancel before that point cancels the queued work instead)."""
    harness.engine.session.ready.wait(15)
    time.sleep(settle)


@pytest.fixture
def h():
    harness = Harness()
    yield harness
    harness.close()


def test_untrusted_never_executes():
    hh = Harness(trusted=False)
    hh.set("A1", "=1+1")
    with pytest.raises(NotTrustedError):
        hh.engine.initialize()
    assert hh.engine.session is None
    assert hh.cell("A1").state is CalcState.PENDING
    hh.close()


def test_proof_of_concept_flow(h, tmp_path):
    # §9 steps 2-7: values, formula, reactive update, save/reopen with cache.
    h.set_many([("A1", "10"), ("A2", "20"), ("A3", '=cell("A1") + cell("A2")')])
    assert h.cell("A3").state is CalcState.PENDING  # nothing runs before Run
    h.engine.initialize()
    h.idle()
    assert h.value("A3") == 30
    h.set("A1", "15")
    h.idle()
    assert h.value("A3") == 35
    path = str(tmp_path / "poc.pysheet")
    save_workbook(h.wb, path)
    wb2 = load_workbook(path)
    h2 = Harness(wb2)
    assert h2.value("A3") == 35 and h2.cell("A3").state is CalcState.CACHED
    h2.engine.initialize()
    h2.idle()
    assert h2.value("A3") == 35 and h2.cell("A3").state is CalcState.FRESH
    h2.close()


def test_cross_sheet_dependencies_and_rename(h):
    h.stack.push(C.AddSheet(Worksheet("s-data", "Measurements")))
    h.set("B2", "2.5", sheet="s-data")
    h.set("A1", '=workbook["Measurements"]["B2"] * 2')
    h.set("A2", '=cell("Measurements!B2") + 1')
    h.engine.initialize()
    h.idle()
    assert h.value("A1") == 5.0 and h.value("A2") == 3.5
    h.set("B2", "10", sheet="s-data")
    h.idle()
    assert h.value("A1") == 20 and h.value("A2") == 11
    h.stack.push(C.RenameSheet("s-data", "Data"))
    h.idle()
    assert h.cell("A1").error is not None  # old name no longer resolves
    h.set("A1", '=workbook["Data"]["B2"] * 2')
    h.idle()
    assert h.value("A1") == 20


def test_multiline_formula_and_conditional_dependencies(h):
    h.set_many([("A1", "True"), ("B1", "1"), ("C1", "2")])
    h.set("D1", '=if_true = cell("A1")\nif if_true:\n    out = cell("B1")\nelse:\n    out = cell("C1")\nout * 10')
    h.engine.initialize()
    h.idle()
    assert h.value("D1") == 10
    deps = h.engine.graph.deps(h.k("D1")).cells
    assert h.k("C1") not in deps
    h.set("A1", "False")
    h.idle()
    assert h.value("D1") == 20
    h.set("B1", "100")  # no longer a dependency
    h.idle()
    assert h.value("D1") == 20
    h.set("C1", "3")
    h.idle()
    assert h.value("D1") == 30


def test_ranges_numpy_and_chains(h):
    h.set_many([("B%d" % (i + 2), str(i)) for i in range(100)])
    h.set("C1", '=import numpy as np\nnp.mean(np.asarray(cells("B2:B101")))')
    h.set("C2", '=cell("C1") * 2')
    h.engine.initialize()
    h.idle()
    assert h.value("C1") == pytest.approx(49.5)
    assert h.value("C2") == pytest.approx(99)
    h.set("B2", "100")
    h.idle()
    assert h.value("C1") == pytest.approx(50.5)
    assert h.value("C2") == pytest.approx(101)


def test_cycle_detection_and_recovery(h):
    h.set_many([("A1", '=cell("B1") + 1'), ("B1", '=cell("A1") + 1'), ("C1", '=cell("A1")')])
    h.engine.initialize()
    h.idle()
    assert h.cell("A1").error["kind"] == "cycle"
    assert h.cell("B1").error["kind"] == "cycle"
    assert "Circular reference" in h.cell("A1").error["message"]
    assert h.cell("C1").error is not None
    h.set("B1", "5")
    h.idle()
    assert h.value("A1") == 6 and h.cell("A1").error is None
    assert h.value("C1") == 6
    h.set("D1", '=cell("D1")')
    h.idle()
    assert h.cell("D1").error["kind"] == "cycle"


def test_errors_propagate_with_traceback(h):
    h.set_many([("A1", "=1/0"), ("A2", '=cell("A1") + 1'), ("A3", "=undefined_name")])
    h.engine.initialize()
    h.idle()
    e1 = h.cell("A1").error
    assert e1["kind"] == "exception" and "ZeroDivisionError" in e1["message"]
    assert "line 1" in e1["traceback"] and "session.py" not in e1["traceback"]
    assert h.cell("A2").error["kind"] == "ref"
    assert "NameError" in h.cell("A3").error["message"]
    h.set("A1", "=2")
    h.idle()
    assert h.value("A2") == 3


def test_definitions_run_only_on_run_and_invalidate(h):
    h.stack.push(C.SetCode("global", None, "def gain(x):\n    return x * 2\n"))
    h.set_many([("A1", "3"), ("A2", '=gain(cell("A1"))'), ("A3", '=cell("A1") + 1')])
    h.engine.initialize()
    h.idle()
    assert h.value("A2") == 6
    # Editing source alone does not execute it
    h.stack.push(C.SetCode("global", None, "def gain(x):\n    return x * 10\n"))
    h.idle()
    assert h.value("A2") == 6
    h.engine.run_definitions("global")
    h.idle()
    assert h.value("A2") == 30
    # A3 does not use gain -> not recalculated (generation unchanged)
    g = h.engine.gen[h.k("A3")]
    h.engine.run_definitions("global")
    h.idle()
    assert h.engine.gen[h.k("A3")] == g


def test_sheet_namespace_and_embedded_module(h):
    h.stack.push(C.SetCode("module", "rfutils", "def to_db(x):\n    import math\n    return 10 * math.log10(x)\n"))
    h.stack.push(C.SetCode("global", None, "import rfutils\nK = 2\n"))
    h.stack.push(C.SetCode("sheet", h.sid, "K = 5\ndef local():\n    return K\n"))
    h.set_many([("A1", "=rfutils.to_db(100)"), ("A2", "=K"), ("A3", "=local()")])
    h.stack.push(C.AddSheet(Worksheet("s-2", "Other")))
    h.set("A1", "=K", sheet="s-2")
    h.engine.initialize()
    h.idle()
    assert h.value("A1") == pytest.approx(20)
    assert h.value("A2") == 5 and h.value("A3") == 5
    assert h.value("A1", sheet="s-2") == 2


def test_formulas_cannot_write_scripts_can_and_rollback(h):
    h.set_many([("A1", "1"), ("B1", '=cell("A1") * 100'), ("C1", '=sheet["A1"] = 5')])
    h.stack.push(C.SetContents([(h.k("D1"), CellContent(CellType.SCRIPT, 'sheet["A1"] = 7\nsheet["A2:A4"] = [1, 2, 3]\nsheet["A1"].style.bold = True'))]))
    h.stack.push(C.SetContents([(h.k("D2"), CellContent(CellType.SCRIPT, 'sheet["A1"] = 99\nsheet["E1"] = "x"\nraise RuntimeError("fail")'))]))
    h.engine.initialize()
    h.idle()
    assert "WorkbookWriteError" in h.cell("C1").error["message"]
    with pytest.raises(ValueError):
        h.engine.run_script(h.k("A1"))
    depth = len(h.stack.history())
    h.engine.run_script(h.k("D1"))
    h.idle()
    assert h.value("A1") == 7 and h.value("A3") == 2
    assert h.wb.style_of(h.k("A1")).bold is True
    assert h.value("B1") == 700
    # Each script change is its own undo entry, tagged with the execution id
    new = h.stack.history()[depth:]
    assert len(new) == 5 and len({c.exec_id for c in new}) == 1
    h.stack.undo()  # bold
    h.stack.undo()  # A4
    h.stack.undo()  # A3
    h.stack.undo()  # A2
    h.stack.undo()  # A1
    h.idle()
    assert h.value("A1") == 1 and h.value("B1") == 100
    # Failed script: workbook changes rolled back (session mirror too)
    h.engine.run_script(h.k("D2"))
    h.idle()
    done = [e for e in h.events if isinstance(e, ScriptDoneEvent)][-1]
    assert done.error and "RuntimeError" in done.error and done.rolled_back == 2
    assert h.value("A1") == 1 and h.cell("E1") is None
    h.set("F1", '=cell("A1")')
    h.idle()
    assert h.value("F1") == 1


def test_script_requires_initialisation():
    hh = Harness()
    hh.stack.push(C.SetContents([(hh.k("A1"), CellContent(CellType.SCRIPT, "1"))]))
    with pytest.raises(NotInitializedError):
        hh.engine.run_script(hh.k("A1"))
    hh.close()


def test_spill_and_collision(h):
    h.set("A1", "=spill([[1, 2, 3], [4, 5, 6]])")
    h.set("E1", '=sum(sum(row) for row in cells("A1:C2"))')
    h.set("E2", '=cell("C2")')
    h.engine.initialize()
    h.idle()
    assert h.wb.sheets[0].display_value(1, 2) == (True, 6)
    assert h.value("E1") == 21 and h.value("E2") == 6
    h.set("B2", "blocker")
    h.idle()
    assert h.cell("A1").error["kind"] == "spill"
    assert h.value("E2") is None  # C2 no longer spilled
    h.set("B2", "")
    h.idle()
    assert h.cell("A1").error is None and h.value("E2") == 6
    # Growing the spill updates readers of newly covered cells
    h.set("E3", '=cell("A4")')
    h.idle()
    assert h.value("E3") is None
    h.set("A1", "=import numpy as np\nspill(np.arange(4))")
    h.idle()
    assert h.value("E3") == 3


def test_stale_results_are_discarded(h):
    h.set_many([("A1", "1"), ("B1", '=import time\ntime.sleep(0.5)\ncell("A1")')])
    h.engine.initialize()
    # Change the input while the slow formula is running
    deadline = time.monotonic() + 10
    while h.cell("B1").state is not CalcState.RUNNING and time.monotonic() < deadline:
        h.engine.process_messages(0.01)
    h.set("A1", "2")
    h.idle()
    assert h.value("B1") == 2


def test_cancel_long_running(h):
    h.set("A1", "=import time\nwhile True:\n    time.sleep(0.01)")
    h.set("A2", "=42")
    h.engine.initialize()
    deadline = time.monotonic() + 10
    while h.cell("A1").state is not CalcState.RUNNING and time.monotonic() < deadline:
        h.engine.process_messages(0.01)
    wait_worker_running(h)
    h.engine.cancel()
    h.idle()
    assert h.cell("A1").error["kind"] == "cancelled"
    # Session survives; recalculating works
    h.set("A1", "=1")
    h.idle()
    assert h.value("A1") == 1


def test_unresponsive_cancel_and_restart():
    hh = Harness(cancel_grace=0.5)
    # Busy loop inside C code that ignores KeyboardInterrupt
    hh.set("A1", "=import time\nwhile True:\n    try:\n        time.sleep(0.05)\n    except KeyboardInterrupt:\n        pass")
    hh.engine.initialize()
    deadline = time.monotonic() + 10
    while hh.cell("A1").state is not CalcState.RUNNING and time.monotonic() < deadline:
        hh.engine.process_messages(0.01)
    hh.engine.session.ready.wait(10)
    time.sleep(0.5)  # let the worker enter the loop (a cancel before that never starts it)
    hh.engine.cancel()
    deadline = time.monotonic() + 5
    while not any(isinstance(e, CancelUnresponsiveEvent) for e in hh.events) and time.monotonic() < deadline:
        hh.engine.process_messages(0.05)
    assert any(isinstance(e, CancelUnresponsiveEvent) for e in hh.events)
    hh.engine.restart_runtime()
    assert not hh.engine.initialized and hh.engine.session is None
    hh.set("A1", "=5")
    hh.engine.initialize()
    hh.idle()
    assert hh.value("A1") == 5
    hh.close()


def test_stdout_and_mutable_objects_persist_in_session(h):
    h.stack.push(C.SetCode("global", None, "store = []\n"))
    h.set("A1", '=print("hello console")\nstore.append(1)\nlen(store)')
    h.engine.initialize()
    h.idle()
    assert "hello console" in h.console()
    assert h.value("A1") == 1
    h.set("A2", "=len(store)")
    h.idle()
    assert h.value("A2") == 1


def test_opaque_results_stay_live_in_session(h):
    h.set("A1", "=class Thing:\n    def __init__(self):\n        self.x = 41\nThing()")
    h.set("A2", '=cell("A1").x + 1')
    h.engine.initialize()
    h.idle()
    assert "Thing" in repr(h.value("A1"))
    assert h.value("A2") == 42


def test_missing_package_hint(h):
    h.set("A1", "=import surely_not_installed_pkg")
    h.engine.initialize()
    h.idle()
    err = h.cell("A1").error
    assert "ModuleNotFoundError" in err["message"]
    assert "surely_not_installed_pkg" in err["hint"]
    assert "pip install" in h.console() or "environment" in h.console()


def test_dataframe_results_roundtrip(h):
    h.set("A1", '=import pandas as pd\npd.DataFrame({"f": [1.0, 2.0], "g": ["a", "b"]})')
    h.set("A2", '=cell("A1")["f"].sum()')
    h.engine.initialize()
    h.idle()
    assert h.value("A1").shape == (2, 2)
    assert h.value("A2") == 3.0


def test_parallel_opt_in(h):
    h.set_many([("A1", "3"), ("B1", '=cell("A1") * 2'), ("C1", '=cell("B1") + 1')])
    for ref in ("B1",):
        content = h.wb.content(h.k(ref))
        content.flags = {"parallel": True}
        h.stack.push(C.SetContents([(h.k(ref), content)]))
    h.engine.initialize()
    h.idle(60)
    assert h.value("B1") == 6 and h.value("C1") == 7
    assert h.engine._pool.workers  # ran in a pool worker
    h.set("A1", "10")
    h.idle(60)
    assert h.value("B1") == 20 and h.value("C1") == 21


def test_worker_crash_is_reported(h):
    h.set("A1", "=import os\nos._exit(3)")
    h.engine.initialize()
    deadline = time.monotonic() + 15
    while h.engine.session is not None and time.monotonic() < deadline:
        h.engine.process_messages(0.05)
    assert h.engine.session is None and not h.engine.initialized
    assert "exited unexpectedly" in h.console()


def test_auto_recalc_off(h):
    h.stack.push(C.SetSettings({"auto_recalc": False}))
    h.set_many([("A1", "1"), ("A2", '=cell("A1") + 1')])
    h.engine.initialize()
    h.idle()
    assert h.value("A2") == 2  # initialise always calculates
    h.set("A1", "5")
    h.idle()
    assert h.cell("A2").state is CalcState.PENDING and h.value("A2") == 2  # stale value kept
    h.engine.calculate_now()
    h.idle()
    assert h.value("A2") == 6


def test_large_sparse_sheet_performance(h):
    n = 5000
    items = [((h.sid, r, 0), parse_input(str(r))) for r in range(n)]
    items += [((h.sid, r, 1), parse_input('=cell("A%d") * 2' % (r + 1))) for r in range(n)]
    h.stack.push(C.SetContents(items))
    t0 = time.perf_counter()
    h.engine.initialize()
    h.idle(120)
    elapsed = time.perf_counter() - t0
    assert h.value("B5000") == 2 * 4999
    assert elapsed < 30, elapsed
    t0 = time.perf_counter()
    h.set("A10", "1000")
    h.idle()
    assert h.value("B10") == 2000
    assert time.perf_counter() - t0 < 2


def test_cancel_works_even_when_sigint_is_ignored(h):
    """Cancel must not depend on the Ctrl+C signal machinery alone."""
    h.set("A1", "=import signal, time\nsignal.signal(signal.SIGINT, lambda *a: None)\nwhile True:\n    time.sleep(0.01)")
    h.engine.initialize()
    deadline = time.monotonic() + 10
    while h.cell("A1").state is not CalcState.RUNNING and time.monotonic() < deadline:
        h.engine.process_messages(0.01)
    wait_worker_running(h)
    h.engine.cancel()
    h.idle(10)
    assert h.cell("A1").error["kind"] == "cancelled"


def test_worker_sees_user_site_packages(h):
    """Packages installed with `pip install --user` must be importable in formulas."""
    import os
    import site

    user_site = site.getusersitepackages()
    if not site.ENABLE_USER_SITE:
        pytest.skip("user site-packages disabled")
    try:
        os.makedirs(user_site, exist_ok=True)
        path = os.path.join(user_site, "pysheet_usersite_probe.py")
        with open(path, "w") as fh:
            fh.write("VALUE = 123\n")
    except OSError:
        pytest.skip("user site-packages not writable")
    try:
        h.set("A1", "=import pysheet_usersite_probe\npysheet_usersite_probe.VALUE")
        h.engine.initialize()
        h.idle()
        assert h.cell("A1").error is None and h.value("A1") == 123
    finally:
        os.remove(path)


def test_late_interrupt_signal_is_ignored_after_cancel(h):
    """Windows: the simulated Ctrl+C can arrive after the fallback already
    cancelled the code.  It must neither hang the batch nor cancel later work."""
    h.set("A1", "=import _thread, threading, time\n"
                "orig = _thread.interrupt_main\n"
                "_thread.interrupt_main = lambda *a: threading.Timer(1.0, orig).start()\n"
                "while True:\n    time.sleep(0.01)")
    h.set("A2", "=42")
    h.engine.initialize()
    deadline = time.monotonic() + 10
    while h.cell("A1").state is not CalcState.RUNNING and time.monotonic() < deadline:
        h.engine.process_messages(0.01)
    wait_worker_running(h)
    h.engine.cancel()
    h.idle(10)
    assert h.cell("A1").error["kind"] == "cancelled"
    # The delayed signal fires while this formula sleeps; it must be ignored.
    h.set("A1", "=import time\ntime.sleep(1.5)\n7")
    h.idle(10)
    assert h.cell("A1").error is None and h.value("A1") == 7


def test_cancel_formula_that_evaluated_another_cell_first(h):
    """Nested evaluation must not mark user code as finished too early."""
    h.set("B1", "=1")
    h.set("A1", "=import time\nx = cell(\"B1\")\nwhile True:\n    time.sleep(0.01)")
    h.engine.initialize()
    deadline = time.monotonic() + 10
    while h.cell("A1").state is not CalcState.RUNNING and time.monotonic() < deadline:
        h.engine.process_messages(0.01)
    wait_worker_running(h)
    h.engine.cancel()
    h.idle(10)
    assert h.cell("A1").error["kind"] == "cancelled"


def test_cancel_before_slow_worker_started_the_code(monkeypatch):
    """Windows: the worker can still be starting when Cancel is pressed; the
    queued calculation must then be cancelled, not run for ever."""
    monkeypatch.setenv("PYSHEET_TEST_KERNEL_START_DELAY", "1.5")
    hh = Harness()
    try:
        hh.set("A1", "=import time\nwhile True:\n    time.sleep(0.01)")
        hh.set("A2", "=42")
        hh.engine.initialize()
        deadline = time.monotonic() + 10
        while hh.cell("A1").state is not CalcState.RUNNING and time.monotonic() < deadline:
            hh.engine.process_messages(0.01)
        hh.engine.cancel()
        hh.idle(15)
        assert hh.cell("A1").error["kind"] == "cancelled"
        hh.set("A1", "=1")
        hh.idle(15)
        assert hh.value("A1") == 1
    finally:
        hh.close()
