import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(1, os.path.join(os.path.dirname(ROOT), "pyreport", "tests"))  # sheetgen: sample workbooks
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if sys.platform == "win32":
    os.environ.setdefault("QT_QPA_FONTDIR", os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"))


@pytest.fixture
def tmp_path():
    """A per-test folder inside the project (.test_tmp): pytest's own gets a restrictive ACL on some Windows machines."""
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


@pytest.fixture(autouse=True)
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("PYREPORT_DATA_DIR", str(tmp_path / "userdata"))
