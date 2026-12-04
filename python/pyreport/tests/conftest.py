import os
import sys

import pytest

TESTS = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(TESTS)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


@pytest.fixture
def tmp_path():
    """Per-test folder inside the project (.test_tmp); pytest's own tmp_path gets
    a restrictive ACL on some Windows machines (same workaround as PySheet)."""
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


# Headless (offscreen) unless PYREPORT_TEST_SCREEN=1: then windows really open on the desktop
# (tests/ui.py drives them with real key and mouse events either way).
if os.environ.get("PYREPORT_TEST_SCREEN") == "1":
    if os.environ.get("QT_QPA_PLATFORM") == "offscreen":
        del os.environ["QT_QPA_PLATFORM"]
else:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if sys.platform == "win32":  # offscreen Qt needs to be told where fonts are
    os.environ.setdefault("QT_QPA_FONTDIR", os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"))
os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu --disable-background-networking")
try:  # custom URL schemes must be registered before the QApplication exists
    from pyreport.gui.editor_view import register_schemes

    register_schemes()
except ImportError:  # PySide6 without QtWebEngine: GUI tests are skipped
    pass


@pytest.fixture(autouse=True)
def _isolated_user_data(tmp_path, monkeypatch):
    monkeypatch.setenv("PYREPORT_DATA_DIR", str(tmp_path / "userdata"))
