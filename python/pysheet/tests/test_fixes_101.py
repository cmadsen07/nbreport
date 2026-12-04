"""1.0.1: pictures, paint fast path, slider painting, interpreter discovery."""

import os
import sys

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage

from pysheet.app.recovery import RecoveryManager
from pysheet.app.settings import AppSettings
from pysheet.core.charts import chart_of, is_picture
from pysheet.gui.main_window import MainWindow
from pyshared.kernel.values import ImageValue
from pysheet.persistence.workbook_file import load_workbook
from pysheet.runtime.environment import discover_interpreters
from pysheet.security.trust import TrustStore

from test_gui import no_modal_dialogs  # noqa: F401 - autouse fixture re-export


@pytest.fixture
def win(qtbot, tmp_path):
    w = MainWindow(AppSettings(str(tmp_path / "settings.json")), TrustStore(str(tmp_path / "trust.json")),
                   recovery=RecoveryManager(str(tmp_path / "rec")), check_recovery=False)
    qtbot.addWidget(w)
    w.resize(1200, 800)
    w.show()
    yield w
    w.controller.stack.mark_clean()
    w.close()


def picture_file(tmp_path, name="logo.png", size=(300, 150)):
    img = QImage(size[0], size[1], QImage.Format_RGB32)
    img.fill(QColor("#1a73e8"))
    path = str(tmp_path / name)
    assert img.save(path)
    return path


def test_picture_in_cell_and_floating(qtbot, win, tmp_path):
    path = picture_file(tmp_path)
    sid = win.current_sheet_id
    win.view.go_to(1, 1)
    win.insert_picture(False, path)
    cell = win.controller.wb.cell((sid, 1, 1))
    assert is_picture(cell) and (cell.value.width, cell.value.height) == (300, 150)
    assert win.controller.wb.sheet(sid).row_heights[1] == 150          # row grew to show it
    info = win.model.paint_info(1, 1)
    assert info[9] is cell.value and info[2] == ""                     # drawn as an image, no text
    assert not (win.model.flags(win.model.index(1, 1)) & Qt.ItemIsEditable)
    win.controller.stack.undo()                                         # one step
    assert win.controller.wb.cell((sid, 1, 1)) is None
    # floating picture: overlay, proportional resize, survives save/load
    win.view.go_to(3, 3)
    win.insert_picture(True, path)
    key = (sid, 3, 3)
    ch = chart_of(win.controller.wb.cell(key))
    assert (ch["width"], ch["height"]) == (300, 150) and key in win.overlays.items
    win.controller.set_chart_options(key, width=200, height=999)
    assert chart_of(win.controller.wb.cell(key))["height"] == 100
    out = str(tmp_path / "pic.pysheet")
    win.controller.save(out)
    wb2 = load_workbook(out)
    c2 = wb2.cell((wb2.sheets[0].id, 3, 3))
    assert isinstance(c2.value, ImageValue) and chart_of(c2)["width"] == 200
    # formulas can read the picture; Delete removes it
    win.controller.delete_chart(key)
    assert win.controller.wb.cell(key) is None and key not in win.overlays.items


def test_jpg_and_bad_file(qtbot, win, tmp_path):
    from pysheet.app.controller import EditError

    jpg = picture_file(tmp_path, "photo.jpg", (64, 48))
    v = win._image_value(jpg)
    assert v.format == "png" and v.data[:4] == b"\x89PNG" and (v.width, v.height) == (64, 48)
    bad = tmp_path / "notes.png"
    bad.write_text("not an image")
    with pytest.raises(EditError):
        win._image_value(str(bad))


def test_paint_info_fast_path(qtbot, win):
    sid = win.current_sheet_id
    assert win.model.paint_info(5, 5) is None                           # empty cell: nothing to do
    win.controller.edit_cell((sid, 0, 0), "12.5")
    win.controller.apply_style([(sid, 0, 0)], {"bold": True, "color": "#ff0000", "background": "#eeeeee"})
    cell, style, text, font, fg, bg, align, ctl, latex, image, spilled = win.model.paint_info(0, 0)
    assert text == "12.5" and font.bold() and fg.name() == "#ff0000" and bg.name() == "#eeeeee"
    assert align & Qt.AlignRight and ctl is None and not spilled
    win.controller.set_control((sid, 1, 0), {"type": "slider", "min": 0, "max": 10, "step": 1})
    win.view.viewport().repaint()                                       # slider painting does not raise
    assert win.model.paint_info(1, 0)[7][0]["type"] == "slider"


def test_discover_interpreters_lists_current_python():
    found = discover_interpreters()
    paths = [os.path.normcase(os.path.realpath(e["path"])) for e in found]
    assert os.path.normcase(os.path.realpath(sys.executable)) in paths
    assert all(os.path.isfile(e["path"]) and e["label"] for e in found)
    assert len(set(paths)) == len(paths)
