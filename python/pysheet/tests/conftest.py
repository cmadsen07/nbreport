import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture
def tmp_path():
    """Per-test folder inside the project (.test_tmp).

    pytest's own tmp_path creates folders with mode 0o700, which newer
    Python versions on Windows turn into a restrictive ACL; on some machines
    every test then fails with PermissionError during setup.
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


@pytest.fixture(autouse=True)
def _isolated_user_data(tmp_path, monkeypatch):
    monkeypatch.setenv("PYSHEET_DATA_DIR", str(tmp_path / "userdata"))


try:
    if os.environ.get("PYSHEET_NO_PYTESTQT"):
        raise ImportError("fallback requested")
    import pytestqt  # noqa: F401
except ImportError:
    # pytest-qt is optional: this minimal stand-in covers what the tests use.
    @pytest.fixture(scope="session")
    def qapp():
        from PySide6.QtWidgets import QApplication

        return QApplication.instance() or QApplication([])

    class _QtBot:
        def __init__(self):
            self._widgets = []

        def addWidget(self, widget):
            self._widgets.append(widget)

        @staticmethod
        def keyClick(widget, key, modifier=None, delay=-1):
            from PySide6.QtCore import Qt
            from PySide6.QtTest import QTest

            QTest.keyClick(widget, key, modifier if modifier is not None else Qt.NoModifier, delay)

        @staticmethod
        def keyClicks(widget, text, modifier=None, delay=-1):
            from PySide6.QtCore import Qt
            from PySide6.QtTest import QTest

            QTest.keyClicks(widget, text, modifier if modifier is not None else Qt.NoModifier, delay)

    @pytest.fixture
    def qtbot(qapp):
        bot = _QtBot()
        yield bot
        for w in bot._widgets:
            try:
                w.close()
                w.deleteLater()
            except RuntimeError:
                pass
        qapp.processEvents()


# --------------------------------------------------------------- diagnostics
# When a test fails, append what the Python worker reported (cell errors,
# console output, stderr) so a failure on another machine explains itself.
_ENGINES = []


def _track_engines():
    try:
        from pysheet.calculation import engine as engine_mod
    except Exception:  # pragma: no cover
        return
    if getattr(engine_mod.Engine, "_pysheet_tracked", False):
        return
    original = engine_mod.Engine.__init__

    def __init__(self, *a, **kw):
        original(self, *a, **kw)
        _ENGINES.append(self)

    engine_mod.Engine.__init__ = __init__
    engine_mod.Engine._pysheet_tracked = True


_track_engines()


@pytest.fixture(autouse=True)
def _engine_registry():
    _ENGINES.clear()
    yield
    _ENGINES.clear()


def _engine_report(engine) -> str:
    lines = []
    env = getattr(engine, "env", None)
    if env is not None:
        lines.append("environment: %s" % env.label)
    try:
        lines.append("engine: busy=%r initialized=%r outstanding=%r inflight=%r"
                     % (engine.busy, engine.initialized, list(engine._outstanding)[:10],
                        sorted(engine.inflight)[:10]))
    except Exception:
        pass
    session = getattr(engine, "session", None)
    if session is not None:
        lines.append("worker: %s" % (session.info.get("executable") or session.command[0]))
        tail = session.stderr_tail().strip()
        if tail:
            lines.append("worker stderr:\n" + tail[-3000:])
    for sheet in engine.wb.sheets:
        for (r, c), cell in sorted(sheet.cells.items()):
            err = getattr(cell, "error", None)
            state = getattr(getattr(cell, "state", None), "value", None)
            if state in ("running", "queued", "pending") and getattr(cell, "source", None):
                lines.append("%s!R%dC%d state: %s" % (sheet.name, r + 1, c + 1, state))
            if err:
                ref = "%s!R%dC%d" % (sheet.name, r + 1, c + 1)
                lines.append("%s error: %s: %s" % (ref, err.get("kind"), err.get("message")))
                if err.get("traceback"):
                    lines.append("    " + err["traceback"].strip().replace("\n", "\n    ")[-1500:])
    return "\n".join(lines)


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    if report.when != "call" or not report.failed or not _ENGINES:
        return
    parts = []
    for engine in list(_ENGINES):
        try:
            parts.append(_engine_report(engine))
        except Exception as exc:  # pragma: no cover
            parts.append("(could not collect engine diagnostics: %r)" % (exc,))
    report.sections.append(("PySheet engine diagnostics", "\n\n".join(p for p in parts if p)))
