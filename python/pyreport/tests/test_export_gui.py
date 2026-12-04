"""Export from the window: profiles, the problems prompt, run-first, the Export dialog."""

import os
import sys
import zipfile

import pytest

pytest.importorskip("PySide6.QtWebEngineWidgets")
pytest.importorskip("docx")

from PySide6.QtWidgets import QDialog, QMessageBox

from pyshared.security.trust import TrustStore

from pyreport.app.controller import DocumentController, recovery_manager
from pyreport.app.settings import AppSettings
from pyreport.export.profile import list_profiles
from pyreport.gui.export_ui import ExportDialog, ProfilesDialog
from pyreport.gui.main_window import MainWindow
from pyreport.model import schema as S

from test_gui import app, wait_until

DOC = """---
title: Export test
docno: TR-9
---

# Intro

Gain {=g:.1f} dB.

```python {#code:a}
g = 12.345
print("from the kernel")
```
"""


@pytest.fixture
def win(tmp_path, monkeypatch):
    app()
    s = AppSettings(str(tmp_path / "s.json"))
    s.set("python_executable", sys.executable)
    w = MainWindow(s, recovery_manager(str(tmp_path / "rec")), check_recovery=False,
                   trust=TrustStore(str(tmp_path / "t.json"), id_key="document_id"), profiles=str(tmp_path / "profiles"))
    w.kernel.ask = lambda *a, **k: QMessageBox.StandardButton.Yes
    w.export.show_log = lambda log, title: None
    w.show()
    wait_until(lambda: w.editor.is_ready)
    ProfilesDialog(w).sample()
    yield w
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Discard)
    w.close()


def show(win, md=DOC):
    ctl = DocumentController()
    ctl.set_markdown(md)
    ctl._saved_content = S.normalize(ctl.document.doc)
    ctl._saved_meta = dict(ctl.document.meta)
    loaded = []
    win.editor.loaded.connect(lambda: loaded.append(1))
    win._replace_controller(ctl)
    wait_until(lambda: loaded)


def text_of(path):
    return zipfile.ZipFile(path).read("word/document.xml").decode("utf-8")


def profile(win):
    return list_profiles(win.export.profiles_dir)[0]


def test_sample_profile_is_created(win):
    ps = list_profiles(win.export.profiles_dir)
    assert [p.name for p in ps] == ["sample-report"]
    assert os.path.isfile(ps[0].template_path())


def test_export_after_running(win, tmp_path):
    show(win)
    win.kernel.run_all()
    wait_until(lambda: win.ctl.bundle.fields_cache and not win.kernel.runner.busy(), 60)
    base = str(tmp_path / "out" / "report")
    win.export.export(profile(win), {"docx": True, "pdf": False, "base": base, "open": False})
    wait_until(lambda: win.export.last_result is not None, 30)
    assert win.export.last_result["error"] is None and win.export.last_result["outputs"] == [base + ".docx"]
    xml = text_of(base + ".docx")
    assert "Export test" in xml and "TR-9" in xml and "12.3" in xml and "from the kernel" in xml


def test_problems_ask_before_writing(win, tmp_path):
    show(win, DOC.replace("docno: TR-9\n", ""))
    asked = []
    win.export.confirm = lambda log: asked.append(log.errors) or False
    base = str(tmp_path / "r")
    win.export.export(profile(win), {"docx": True, "pdf": False, "base": base, "open": False})
    assert asked and any("docno" in e for e in asked[0]) and any("{=g}" in e for e in asked[0])
    assert not os.path.exists(base + ".docx") and win.export.last_result is None
    win.export.confirm = lambda log: True
    win.export.export(profile(win), {"docx": True, "pdf": False, "base": base, "open": False})
    wait_until(lambda: win.export.last_result is not None, 30)
    assert os.path.exists(base + ".docx")


def test_run_first_then_export(win, tmp_path):
    show(win)
    base = str(tmp_path / "r")
    win.export.run_then_export(profile(win), {"docx": True, "pdf": False, "base": base, "open": False})
    wait_until(lambda: win.export.last_result is not None, 90)
    assert "from the kernel" in text_of(base + ".docx") and "12.3" in text_of(base + ".docx")


def test_export_dialog_remembers_the_profile(win, tmp_path, monkeypatch):
    show(win)
    base = str(tmp_path / "d")
    win.export.confirm = lambda log: True

    def fake(dlg):
        if isinstance(dlg, ExportDialog):
            dlg.path.setText(base)
            dlg.pdf.setChecked(False)
            dlg.open_after.setChecked(False)
            return QDialog.DialogCode.Accepted
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(win, "_exec_dialog", fake)
    win.export.export_dialog()
    wait_until(lambda: win.export.last_result is not None, 30)
    assert os.path.exists(base + ".docx")
    assert win.ctl.bundle.settings["template_profile"] == "sample-report" and win.ctl.dirty


@pytest.mark.skipif(os.environ.get("PYREPORT_TEST_WORD") != "1", reason="set PYREPORT_TEST_WORD=1 to drive Word")
def test_pdf_from_the_window(win, tmp_path):
    show(win)
    win.export.confirm = lambda log: True
    base = str(tmp_path / "p")
    win.export.export(profile(win), {"docx": True, "pdf": True, "base": base, "open": False})
    wait_until(lambda: win.export.last_result is not None, 200)
    assert win.export.last_result["error"] is None
    assert open(base + ".pdf", "rb").read(5) == b"%PDF-" and os.path.exists(base + ".docx")
