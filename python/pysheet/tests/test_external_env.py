"""Kernel compatibility with external interpreters (3.9+, possibly without NumPy).

Set PYSHEET_TEST_PYTHONS to a path-separated list of interpreters to test;
otherwise common locations are probed.
"""

import os
import shutil

import numpy as np
import pytest

from pysheet.core import commands as C
from pysheet.core.cell import CellContent, CellType
from pysheet.runtime.environment import probe

from test_engine import Harness


def _candidates():
    env = os.environ.get("PYSHEET_TEST_PYTHONS")
    if env:
        return [p for p in env.split(os.pathsep) if p]
    out = []
    for p in ("/tmp/venv39/bin/python", shutil.which("python3.11"), shutil.which("python3.12")):
        if p and os.path.exists(p):
            out.append(p)
    return out


PYTHONS = _candidates()


@pytest.mark.parametrize("python", PYTHONS or [pytest.param(None, marks=pytest.mark.skip("no external Python found"))])
def test_external_interpreter(python):
    res = probe(python)
    assert res.ok, res.error
    h = Harness()
    h.stack.push(C.SetSettings({"python_executable": python}))
    h.stack.push(C.SetCode("global", None, "import sys\nVERSION = sys.version_info[:2]\n"))
    h.set_many([("A1", "2"), ("A2", '=cell("A1") ** 10'), ("A3", "=list(VERSION)"),
                ("A4", '=x = [cell("A1")] * 3\nspill(x)')])
    h.stack.push(C.SetContents([(h.k("B1"), CellContent(CellType.VALUE, value=np.arange(3)))]))
    h.set("B2", '=cell("B1")')
    h.engine.initialize()
    h.idle(60)
    assert h.engine.runtime_info["python"].startswith(res.version.rsplit(".", 1)[0])
    assert h.value("A2") == 1024
    assert h.value("A3") == [int(x) for x in res.version.split(".")[:2]]
    assert h.wb.sheets[0].display_value(4, 0) == (True, 2)
    if res.packages.get("numpy"):
        assert list(h.value("B2")) == [0, 1, 2]
    else:
        # The array cannot be materialised without NumPy: a clear error, not a crash.
        assert "not available" in h.cell("B2").error["message"]
    h.close()
