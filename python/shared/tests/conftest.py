import os
import sys

import pytest

TESTS = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(TESTS)

# tests/echo_kernel.py is imported by the tests and by the worker processes they start
sys.path.insert(0, TESTS)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture
def tmp_path():
    """Per-test folder inside the project (.test_tmp).

    pytest's own tmp_path creates folders with mode 0o700, which newer
    Python versions on Windows turn into a restrictive ACL; on some machines
    every test then fails with PermissionError during setup (same as PySheet).
    """
    import pathlib
    import shutil
    import uuid

    root = pathlib.Path(ROOT) / ".test_tmp"
    path = root / uuid.uuid4().hex[:12]
    os.makedirs(path)
    yield path
    shutil.rmtree(path, ignore_errors=True)
    try:
        root.rmdir()
    except OSError:
        pass
