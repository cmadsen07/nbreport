"""The notebook kernel: directly, and as a worker process in another interpreter."""

import os
import queue
import sys
import time

import pytest

from pyreport.kernel import protocol as P
from pyreport.kernel.session import NotebookSession


class Recorder:
    def __init__(self):
        self.messages = []

    def __call__(self, header, blobs=None):
        self.messages.append((header, list(blobs or [])))

    def of(self, kind):
        return [(h, b) for h, b in self.messages if h["type"] == kind]


def run(s, code, block="code:a", exec_id="e"):
    s.handle({"type": P.RUN, "exec_id": exec_id, "block_id": block, "code": code}, [])


def test_namespace_persists_and_last_expression_is_shown():
    rec = Recorder()
    s = NotebookSession(rec)
    run(s, "x = 40")
    run(s, "y = x + 2\ny")
    outs = rec.of(P.OUTPUT)
    assert [h["item"] for h, _ in outs] == [{"type": "text", "text": "42"}]
    done = rec.of(P.RUN_DONE)
    assert [h["status"] for h, _ in done] == ["ok", "ok"] and done[-1][0]["count"] == 2


def test_errors_show_user_frames_only():
    rec = Recorder()
    s = NotebookSession(rec)
    run(s, "def f():\n    return 1 / 0\nf()", block="code:err")
    err = rec.of(P.OUTPUT)[0][0]["item"]
    assert err["type"] == "error" and "ZeroDivisionError" in err["text"]
    assert "<code code:err>" in err["text"] and "return 1 / 0" in err["text"]
    assert "session.py" not in err["text"]
    assert rec.of(P.RUN_DONE)[0][0]["status"] == "error"
    run(s, "def broken(:\n  pass")
    assert "SyntaxError" in rec.of(P.OUTPUT)[-1][0]["item"]["text"]
    run(s, "raise SystemExit(3)")
    assert rec.of(P.RUN_DONE)[-1][0]["status"] == "error"


def test_display_tables_figures_and_latex():
    pd = pytest.importorskip("pandas")
    pytest.importorskip("matplotlib")
    rec = Recorder()
    s = NotebookSession(rec)
    run(s, "import pandas as pd\npd.DataFrame({'f': [1.0, 2.0], 'g': ['a', 'b']})")
    table = rec.of(P.OUTPUT)[-1][0]["item"]
    assert table["type"] == "table" and table["columns"] == ["f", "g"] and table["rows"] == [["1.0", "a"], ["2.0", "b"]]
    assert table["shape"] == [2, 2] and not table["truncated"]
    run(s, "import matplotlib\nmatplotlib.use('Agg')\nimport matplotlib.pyplot as plt\nplt.plot([1, 2, 3])\nprint('drawn')")
    h, blobs = rec.of(P.OUTPUT)[-1]
    assert h["item"]["type"] == "image" and h["item"]["format"] == "png" and blobs[0].startswith(b"\x89PNG")
    import matplotlib.pyplot as plt

    assert plt.get_fignums() == []  # shown figures are closed
    run(s, "class M:\n    def _repr_latex_(self): return '$x^2$'\nM()")
    assert rec.of(P.OUTPUT)[-1][0]["item"] == {"type": "latex", "latex": "x^2"}
    run(s, "display('hello', caption='Cap')")
    assert rec.of(P.OUTPUT)[-1][0]["item"] == {"type": "text", "text": "hello", "caption": "Cap"}


def test_fields():
    rec = Recorder()
    s = NotebookSession(rec)
    run(s, "gain = 19.6123")
    s.handle({"type": P.FIELDS, "exec_id": "f", "items": [
        {"key": "a", "expr": "gain", "format": ".1f"},
        {"key": "b", "expr": "gain * 2", "format": None},
        {"key": "c", "expr": "missing", "format": None},
        {"key": "d", "expr": "gain", "format": "q"},
    ]}, [])
    v = rec.of(P.FIELDS_DONE)[0][0]["values"]
    assert v["a"] == {"text": "19.6", "state": "ok"}
    assert v["b"]["text"] == "39.2246"
    assert v["c"]["state"] == "error" and "NameError" in v["c"]["error"]
    assert v["d"]["state"] == "error"


def test_cancelled_runs_are_skipped():
    rec = Recorder()
    s = NotebookSession(rec)
    s.cancel_requested = True
    run(s, "x = 1")
    assert rec.of(P.RUN_DONE)[0][0]["status"] == "cancelled" and "x" not in s.ns


def test_completions():
    s = NotebookSession(Recorder())
    run(s, "measurement_value = 1")
    got = s.completions({"type": P.COMPLETE, "req": "r", "text": "measurement_v"})
    assert got["req"] == "r" and ("measurement_value", "variable") in [tuple(i) for i in got["items"]]


# ----------------------------------------------------------------- as a worker process

def _worker(executable=None):
    from pyreport.kernel.client import KERNEL_SPEC
    from pyshared.runtime.environment import PythonEnvironment
    from pyshared.runtime.process import WorkerProcess

    inbox = queue.Queue()
    env = PythonEnvironment(executable or sys.executable, "global", KERNEL_SPEC)
    proc = WorkerProcess(env.worker_command(), "session", lambda p, h, b: inbox.put((h, b)),
                         lambda p, c, t: inbox.put(None))
    proc.start()
    proc.wait_ready(60)
    return proc, inbox


def _until(inbox, kind, timeout=30):
    end = time.monotonic() + timeout
    seen = []
    while time.monotonic() < end:
        try:
            item = inbox.get(timeout=0.1)
        except queue.Empty:
            continue
        assert item is not None, "worker exited: %r" % seen
        seen.append(item[0])
        if item[0]["type"] == kind:
            return item, seen
    raise AssertionError("no %s; got %r" % (kind, seen))


def test_worker_runs_streams_and_interrupts():
    proc, inbox = _worker()
    try:
        proc.send({"type": P.RUN, "exec_id": "a", "block_id": "code:x", "code": "print('out')\n6 * 7"})
        (done, _), seen = _until(inbox, P.RUN_DONE)
        assert done["status"] == "ok"
        assert any(h["type"] == P.OUTPUT and h["item"] == {"type": "text", "text": "42"} for h in seen)
        streams = [h for h in seen if h["type"] == P.STREAM]
        if not any("out" in h["text"] for h in streams):
            (h, _), _ = _until(inbox, P.STREAM)
            streams.append(h)
        assert any(h["exec_id"] == "a" and "out" in h["text"] for h in streams)
        proc.send({"type": P.RUN, "exec_id": "loop", "block_id": "code:y", "code": "while True:\n    pass"})
        time.sleep(0.5)
        proc.interrupt("loop")
        (done, _), _ = _until(inbox, P.RUN_DONE, 15)
        assert done["status"] == "interrupted"
    finally:
        proc.shutdown()


@pytest.mark.skipif(not os.environ.get("PYREPORT_TEST_PYTHON"), reason="set PYREPORT_TEST_PYTHON to a bare interpreter")
def test_worker_in_a_bare_interpreter():
    proc, inbox = _worker(os.environ["PYREPORT_TEST_PYTHON"])
    try:
        proc.send({"type": P.RUN, "exec_id": "a", "block_id": None, "code": "import sys\nsys.version_info >= (3, 9)"})
        (done, _), seen = _until(inbox, P.RUN_DONE)
        assert done["status"] == "ok"
        assert any(h["type"] == P.OUTPUT and h["item"]["text"] == "True" for h in seen)
    finally:
        proc.shutdown()


def test_kernel_package_imports_only_what_the_users_python_has():
    """pyreport/kernel runs in the user's Python: standard library, pyshared.kernel and itself only."""
    import ast

    import pyreport.kernel as k

    root = os.path.dirname(k.__file__)
    stdlib = set(sys.stdlib_module_names)
    optional = {"numpy", "pandas", "matplotlib", "skrf", "PIL"}
    for name in os.listdir(root):
        if not name.endswith(".py") or name == "client.py":  # client.py is the application side
            continue
        tree = ast.parse(open(os.path.join(root, name), encoding="utf-8").read(), feature_version=(3, 9))
        for node in ast.walk(tree):
            mods = []
            if isinstance(node, ast.Import):
                mods = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                mods = [node.module or ""]
            for m in mods:
                top = m.split(".")[0]
                assert top in stdlib or top in optional or m.startswith(("pyshared.kernel", "pyreport.kernel")), (name, m)
