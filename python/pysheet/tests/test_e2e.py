"""End-to-end tests of the first usable release (Milestone 8)."""

import json
import os

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QDialog

from pysheet.app.recovery import RecoveryManager, pid_alive
from pysheet.app.selftest import run_self_test
from pysheet.app.settings import AppSettings
from pysheet.core.cell import CalcState
from pysheet.core.charts import chart_code
from pysheet.gui.import_dialog import ImportCsvDialog
from pysheet.gui.main_window import MainWindow
from pyshared.kernel.values import ImageValue
from pysheet.security.trust import TrustStore

from test_gui import no_modal_dialogs, wait_engine  # noqa: F401 - autouse fixture re-export

CSV = "Freq (GHz);Pin (dBm);Pout (dBm)\n1,0;-20;-5,5\n1,5;-20;-6,0\n2,0;-20;-7,25\n2,5;-20;-8,5\n"


def make_window(qtbot, tmp_path, trust_name="trust.json", recovery_dir=None, check_recovery=False):
    w = MainWindow(AppSettings(str(tmp_path / "settings.json")), TrustStore(str(tmp_path / trust_name)),
                   recovery=RecoveryManager(str(recovery_dir or tmp_path / "recovery")), check_recovery=check_recovery)
    qtbot.addWidget(w)
    w.resize(1200, 800)
    w.show()
    return w


def close(w):
    w.controller.stack.mark_clean()
    w.close()


def test_full_workflow_import_compute_chart_button_save_reopen(qtbot, tmp_path, monkeypatch):
    csv_path = tmp_path / "amp sweep.csv"
    csv_path.write_text(CSV, encoding="cp1252")
    w = make_window(qtbot, tmp_path)
    # 1. import through the wizard (accepted with detected options)
    monkeypatch.setattr(ImportCsvDialog, "exec", lambda self: QDialog.Accepted)
    w.import_csv(str(csv_path))
    wb = w.controller.wb
    data = wb.sheet("amp sweep")
    assert data.get(1, 0).value == 1.0 and data.get(4, 2).value == -8.5  # decimal comma handled
    # 2. formulas on another sheet read the imported data
    w.tabs.setCurrentIndex(0)
    s1 = wb.sheets[0].id
    c = w.controller
    c.edit_cell((s1, 0, 0), "Gain (dB)")
    c.edit_cell((s1, 1, 0), "=import numpy as np\n"
                            "pin = np.array(cells(\"'amp sweep'!B2:B5\"), dtype=float)\n"
                            "pout = np.array(cells(\"'amp sweep'!C2:C5\"), dtype=float)\n"
                            "spill(pout - pin)")
    # 3. a chart of the imported data
    c.insert_chart((data.id, 0, 4), chart_code(wb, data.id, (0, 0, 4, 2), "line", title="Sweep"), {"title": "Sweep"})
    # 4. a button that writes a summary
    c.set_code("global", None, "def summarize(event):\n    g = cells('A2:A5')\n    sheet['C1'] = 'max gain %.2f dB' % max(g)\n")
    c.set_control((s1, 0, 1), {"type": "button", "label": "Summarize", "callback": "summarize"})
    w.run_all()
    wait_engine(qtbot, w)
    assert [wb.sheet(s1).display_value(r, 0)[1] for r in range(1, 5)] == [14.5, 14.0, 12.75, 11.5]
    assert isinstance(wb.cell((data.id, 0, 4)).value, ImageValue)
    c.engine.press_button((s1, 0, 1))
    wait_engine(qtbot, w)
    assert wb.cell((s1, 0, 2)).value == "max gain 14.50 dB"
    # 5. save
    path = str(tmp_path / "amp.pysheet")
    w.controller.path = path
    assert w.save()
    close(w)

    # 6. reopen on "another computer" (empty trust store): prompt, accept, run
    w2 = make_window(qtbot, tmp_path, trust_name="other_trust.json")
    prompts = []

    def fake_exec(dlg):
        prompts.append(type(dlg).__name__)
        return QDialog.Accepted

    monkeypatch.setattr(w2, "_exec_dialog", fake_exec)
    w2.open_path(path)
    assert prompts == ["TrustPromptDialog"] and w2.controller.engine.trusted
    wb2 = w2.controller.wb
    s1b = wb2.sheets[0].id
    assert wb2.cell((s1b, 0, 2)).value == "max gain 14.50 dB"  # saved values visible immediately
    assert wb2.cell((s1b, 1, 0)).state is CalcState.CACHED
    w2.run_all()
    wait_engine(qtbot, w2)
    assert wb2.cell((s1b, 1, 0)).state is CalcState.FRESH and wb2.cell((s1b, 1, 0)).value == 14.5
    close(w2)


def test_untrusted_open_declined_keeps_python_disabled(qtbot, tmp_path, monkeypatch):
    w = make_window(qtbot, tmp_path)
    w.controller.edit_cell((w.current_sheet_id, 0, 0), "=1 + 1")
    path = str(tmp_path / "x.pysheet")
    w.controller.path = path
    w.save()
    close(w)
    w2 = make_window(qtbot, tmp_path, trust_name="t2.json")
    monkeypatch.setattr(w2, "_exec_dialog", lambda dlg: QDialog.Rejected)
    w2.open_path(path)
    assert not w2.controller.engine.trusted and not w2.trust_banner.isHidden()
    assert w2.controller.engine.session is None
    close(w2)


def test_crash_recovery_cycle(qtbot, tmp_path, monkeypatch):
    rec_dir = tmp_path / "recovery"
    w = make_window(qtbot, tmp_path, recovery_dir=rec_dir)
    w.controller.path = str(tmp_path / "work.pysheet")
    w.controller.edit_cell((w.current_sheet_id, 0, 0), "precious")
    w.controller.set_code("global", None, "K = 1\n")
    assert w.autosave_now()
    assert w.wait_for_writes()  # written on a worker thread
    # simulate a crash: the process "died" (fake pid) without a clean close
    meta = [p for p in os.listdir(rec_dir) if p.endswith(".json")][0]
    info = json.loads((rec_dir / meta).read_text())
    info["pid"] = 2 ** 22 + 12345
    assert not pid_alive(info["pid"])
    (rec_dir / meta).write_text(json.dumps(info))
    w.controller.engine.shutdown()
    w.recovery = RecoveryManager(str(tmp_path / "other"))  # so closing w does not delete the snapshot
    close(w)

    w2 = make_window(qtbot, tmp_path, recovery_dir=rec_dir)

    def choose_restore(dlg):
        dlg.choice = ("restore", dlg.entries[0])
        return QDialog.Accepted

    monkeypatch.setattr(w2, "_exec_dialog", choose_restore)
    w2.check_recovery()
    c = w2.controller
    assert c.wb.cell((c.wb.sheets[0].id, 0, 0)).value == "precious"
    assert c.path == str(tmp_path / "work.pysheet") and c.dirty
    assert c.engine.trusted  # trusted session, unchanged code -> still trusted
    assert w2.windowTitle().startswith("*work.pysheet")
    # the restored work is protected again under the new session; a save clears it
    assert any(n.startswith(w2.recovery.session) for n in os.listdir(rec_dir))
    assert w2.save(wait=True)
    assert not any(n.startswith(w2.recovery.session) for n in os.listdir(rec_dir))
    close(w2)


def test_exception_handler_autosaves(qtbot, tmp_path, monkeypatch):
    w = make_window(qtbot, tmp_path)
    w.controller.edit_cell((w.current_sheet_id, 0, 0), "unsaved")
    shown = []
    monkeypatch.setattr(w, "_exec_dialog", lambda dlg: shown.append(dlg.text()) or 0)
    try:
        raise RuntimeError("boom")
    except RuntimeError as exc:
        w.handle_exception(type(exc), exc, exc.__traceback__)
    assert shown and "recovery copy" in shown[0]
    assert os.listdir(tmp_path / "recovery")
    close(w)
    assert not os.listdir(tmp_path / "recovery")  # clean exit removes it


def test_import_wizard_preview_and_options(qtbot, tmp_path):
    p = tmp_path / "meas.txt"
    p.write_text("# instrument header\nf\tS21\tcomment\n1.5\t-3.2\tok\n2.5\t-3.4\tok\n", encoding="utf-8")
    dlg = ImportCsvDialog(str(p), "B2")
    qtbot.addWidget(dlg)
    dlg.skip.setValue(1)
    dlg.refresh()
    eff = dlg.effective_options()
    assert eff["delimiter"] == "\t" and eff["header"] is True and eff["skip_rows"] == 1
    assert dlg.table.rowCount() == 4 and dlg.table.item(2, 1).text() == "-3.2"
    dlg._set_type(2, "skip")
    dlg.refresh()
    assert dlg.options()["column_types"] == {2: "skip"}
    dlg.dest_here.setChecked(True)
    assert dlg.destination() == {"ref": "B2"}


def test_self_test_passes_in_process(qtbot):
    ok, report = run_self_test(timeout=60)
    assert ok, report
    assert "RESULT: OK" in report


def test_preferences_and_trusted_list(qtbot, tmp_path, monkeypatch):
    w = make_window(qtbot, tmp_path)
    w.settings.data["autosave_minutes"] = 0
    w._apply_autosave_interval()
    assert not w._autosave.isActive()
    w.settings.data["autosave_minutes"] = 1
    w._apply_autosave_interval()
    assert w._autosave.isActive() and w._autosave.interval() == 60000
    w.controller.edit_cell((w.current_sheet_id, 0, 0), "=1")
    w.controller.path = str(tmp_path / "t.pysheet")
    w.save(wait=True)  # saving a trusted workbook records its fingerprint
    entries = w.controller.trust_store.entries()
    assert entries and entries[0][1]["path"].endswith("t.pysheet")
    from pysheet.gui.release_dialogs import TrustedWorkbooksDialog

    dlg = TrustedWorkbooksDialog(w.controller.trust_store, w)
    assert dlg.table.rowCount() == len(entries)
    dlg.table.selectRow(0)
    dlg.remove_selected()
    assert dlg.table.rowCount() == len(entries) - 1
    close(w)
