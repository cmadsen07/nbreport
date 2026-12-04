"""The shared worker host, end to end, with a minimal session (tests/echo_kernel.py)."""

import os
import queue
import sys
import time

import pytest

from pyshared.runtime.environment import KernelSpec, PythonEnvironment, kernel_search_path, resolve_environment
from pyshared.runtime.process import WorkerProcess

import echo_kernel

SPEC = KernelSpec(bootstrap=echo_kernel.BOOTSTRAP, packages=("echo_kernel", "pyshared"),
                  kernel_exe="echo-kernel.exe", app_name="Echo")


def _start(executable=None):
    env = PythonEnvironment(executable or sys.executable, "global", SPEC)
    inbox: "queue.Queue" = queue.Queue()
    proc = WorkerProcess(env.worker_command(), "session", lambda p, h, b: inbox.put(h), lambda p, c, t: inbox.put(None))
    proc.start()
    info = proc.wait_ready(60)
    return proc, inbox, info


def _wait(inbox, kind, timeout=20.0):
    deadline = time.monotonic() + timeout
    seen = []
    while time.monotonic() < deadline:
        try:
            h = inbox.get(timeout=0.1)
        except queue.Empty:
            continue
        if h is None:
            raise AssertionError("worker exited; messages: %r" % seen)
        seen.append(h)
        if h.get("type") == kind:
            return h, seen
    raise AssertionError("no %r message; got %r" % (kind, seen))


def test_search_path_lists_module_and_package_parents():
    parts = kernel_search_path(SPEC).split(os.pathsep)
    assert os.path.dirname(os.path.abspath(echo_kernel.__file__)) in parts
    import pyshared

    assert os.path.dirname(os.path.dirname(os.path.abspath(pyshared.__file__))) in parts


def test_resolve_environment_order():
    assert resolve_environment(SPEC, "a", "b").source == "document"
    assert resolve_environment(SPEC, None, "b").source == "global"
    assert resolve_environment(SPEC, None, None).is_bundled
    unset = resolve_environment(SPEC, None, None, allow_bundled=False)
    assert unset.source == "unset" and unset.executable is None


def test_ready_stream_exec_and_completion():
    proc, inbox, info = _start()
    try:
        assert info["protocol"] == 7 and info["role"] == "session"
        proc.send({"type": "exec", "exec_id": "e1", "code": "x_value = 41 + 1\nprint('hello', x_value)"})
        done, seen = _wait(inbox, "done")
        assert done["error"] is None and done["exec_id"] == "e1"
        text = "".join(h["text"] for h in seen if h.get("type") == "stream")
        if "hello 42" not in text:  # stdout may arrive just after "done"
            _wait(inbox, "stream")
        proc.send({"type": "complete", "text": "x_"})
        comp, _ = _wait(inbox, "completions")
        assert comp["items"] == ["x_value"]
        # print() from C level (fd 1) must not corrupt the protocol channel
        proc.send({"type": "exec", "exec_id": "e2", "code": "import os\nos.write(1, b'raw bytes\\n')"})
        done, _ = _wait(inbox, "done")
        assert done["error"] is None
    finally:
        proc.shutdown()


def test_interrupt_stops_user_code():
    proc, inbox, _ = _start()
    try:
        proc.send({"type": "exec", "exec_id": "loop", "code": "while True:\n    pass\n"})
        time.sleep(0.5)
        proc.interrupt("loop")
        done, _ = _wait(inbox, "done", timeout=15)
        assert done["error"] == "interrupted"
        # the worker is still usable afterwards
        proc.send({"type": "exec", "exec_id": "after", "code": "y = 1"})
        done, _ = _wait(inbox, "done")
        assert done["error"] is None
    finally:
        proc.shutdown()


@pytest.mark.skipif(not os.environ.get("PYSHARED_TEST_PYTHON"), reason="set PYSHARED_TEST_PYTHON to an external interpreter")
def test_external_interpreter_without_pyshared_installed():
    proc, inbox, info = _start(os.environ["PYSHARED_TEST_PYTHON"])
    try:
        proc.send({"type": "exec", "exec_id": "x", "code": "import pyshared.kernel.values as v\nassert v.roundtrip([1, 'a']) == [1, 'a']"})
        done, _ = _wait(inbox, "done")
        assert done["error"] is None, done["error"]
    finally:
        proc.shutdown()
