"""Pictures behind the cells (core.backgrounds, gui.backgrounds)."""

import json
import struct
import zipfile
import zlib

import pytest

from pysheet.app.controller import EditError, WorkbookController
from pysheet.app.settings import AppSettings
from pysheet.core import commands as C
from pysheet.core.backgrounds import BackgroundError, BackgroundPicture, SetBackgrounds, normalize_background
from pysheet.core.cell import CellContent, CellType
from pysheet.core.parsing import parse_input
from pysheet.core.structure import InsertDelete, MoveCells
from pysheet.core.workbook import FORMAT_VERSION, Workbook
from pyshared.kernel.values import ImageValue
from pysheet.persistence.export import export_html
from pysheet.persistence.workbook_file import WorkbookFileError, load_workbook, save_workbook
from pysheet.security.trust import TrustStore


def png(w, h, rgb=(255, 0, 0)):
    raw = b"".join(b"\x00" + bytes(rgb) * w for _ in range(h))

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def image(w=60, h=40, rgb=(255, 0, 0)):
    return ImageValue(png(w, h, rgb), "png", w, h, 1.0, "plot.png")


def picture(**kw):
    args = dict(row=2, col=1, dx=5, dy=6, width=300, height=200, opacity=1.0, name="plot.png")
    args.update(kw)
    return BackgroundPicture(image(), **args)


def setup():
    wb = Workbook()
    return wb, C.UndoStack(wb), wb.sheets[0].id


# ------------------------------------------------------------------ model
def test_set_backgrounds_is_one_undo_step():
    wb, stack, sid = setup()
    events = []
    wb.subscribe(events.append)
    stack.push(SetBackgrounds(sid, [picture()]))
    assert wb.sheets[0].backgrounds[0].width == 300
    assert any(type(e).__name__ == "BackgroundsChanged" for e in events)
    stack.undo()
    assert wb.sheets[0].backgrounds == []
    stack.redo()
    assert len(wb.sheets[0].backgrounds) == 1


@pytest.mark.parametrize("bad", [dict(width=2), dict(height=9000), dict(opacity=0.0), dict(opacity=True),
                                 dict(row=-1), dict(dx=99999), dict(col=20000)])
def test_invalid_pictures_are_refused(bad):
    with pytest.raises(BackgroundError):
        normalize_background(picture(**bad))
    with pytest.raises(BackgroundError):
        normalize_background(BackgroundPicture("not an image"))


def test_rows_and_columns_move_the_anchor():
    wb, stack, sid = setup()
    stack.push(SetBackgrounds(sid, [picture(row=4, col=3)]))
    stack.push(InsertDelete(sid, "row", 1, 2))            # above: moves down
    assert (wb.sheets[0].backgrounds[0].row, wb.sheets[0].backgrounds[0].col) == (6, 3)
    stack.push(InsertDelete(sid, "row", 20, 5))           # below: stays
    assert wb.sheets[0].backgrounds[0].row == 6
    stack.push(InsertDelete(sid, "col", 0, -2))           # columns left of it deleted
    assert wb.sheets[0].backgrounds[0].col == 1
    stack.push(InsertDelete(sid, "row", 5, -3))           # its anchor row deleted: first row after the gap
    assert wb.sheets[0].backgrounds[0].row == 5
    for _ in range(4):
        stack.undo()
    assert (wb.sheets[0].backgrounds[0].row, wb.sheets[0].backgrounds[0].col) == (4, 3)


def test_moving_cells_leaves_the_picture_alone():
    wb, stack, sid = setup()
    stack.push(SetBackgrounds(sid, [picture(row=0, col=0)]))
    stack.push(C.SetContents([((sid, 0, 0), parse_input("7"))]))
    stack.push(MoveCells(sid, (0, 0, 0, 0), sid, 5, 5))
    assert wb.sheets[0].cells[(5, 5)].value == 7
    assert (wb.sheets[0].backgrounds[0].row, wb.sheets[0].backgrounds[0].col) == (0, 0)


# ------------------------------------------------------------------- file
def test_round_trip_and_older_versions(tmp_path):
    wb, stack, sid = setup()
    stack.push(C.SetContents([((sid, 3, 1), parse_input("21.5"))]))
    stack.push(SetBackgrounds(sid, [picture(opacity=0.5), picture(row=10, name="")]))
    path = str(tmp_path / "bg.pysheet")
    save_workbook(wb, path)
    back = load_workbook(path)
    assert back.sheets[0].backgrounds == wb.sheets[0].backgrounds
    assert back.sheets[0].cells[(3, 1)].value == 21.5
    with zipfile.ZipFile(path) as zf:
        data = json.loads(zf.read("sheets/%s.json" % sid))
        manifest = json.loads(zf.read("manifest.json"))
    # The pictures are an optional key that older readers ignore, so they
    # need no new format version: PySheet 1.3 opens these files (without the pictures).
    assert manifest["format_version"] == FORMAT_VERSION
    assert data["backgrounds"][0]["anchor"] == [2, 1] and data["backgrounds"][0]["opacity"] == 0.5


def test_corrupt_records_are_refused(tmp_path):
    wb, stack, sid = setup()
    stack.push(SetBackgrounds(sid, [picture()]))
    path = str(tmp_path / "bg.pysheet")
    save_workbook(wb, path)
    with zipfile.ZipFile(path) as zf:
        members = {n: zf.read(n) for n in zf.namelist()}
    data = json.loads(members["sheets/%s.json" % sid])
    data["backgrounds"][0]["width"] = 1
    members["sheets/%s.json" % sid] = json.dumps(data).encode()
    with zipfile.ZipFile(path, "w") as zf:
        for name, raw in members.items():
            zf.writestr(name, raw)
    with pytest.raises(WorkbookFileError, match="background picture 1"):
        load_workbook(path)


def test_html_export_lists_the_pictures(tmp_path):
    wb, stack, sid = setup()
    stack.push(SetBackgrounds(sid, [picture(opacity=0.25)]))
    path = tmp_path / "out.html"
    export_html(wb, str(path), latex_renderer=None)
    text = path.read_text("utf-8")
    assert "Picture behind the cells from B3: plot.png" in text and "opacity:0.25" in text


# ------------------------------------------------------------- controller
@pytest.fixture
def ctl(tmp_path):
    c = WorkbookController(AppSettings(str(tmp_path / "s.json")), TrustStore(str(tmp_path / "t.json")))
    yield c
    c.shutdown()


def test_controller_insert_update_remove(ctl):
    sid = ctl.wb.sheets[0].id
    i = ctl.insert_background(sid, 1, 2, image(640, 480))
    pic = ctl.wb.sheet(sid).backgrounds[i]
    assert (pic.row, pic.col, pic.width, pic.height, pic.name) == (1, 2, 640, 480, "plot.png")
    ctl.update_background(sid, i, opacity=0.5, dx=3)
    assert ctl.wb.sheet(sid).backgrounds[i].opacity == 0.5
    with pytest.raises(EditError):
        ctl.update_background(sid, i, width=1)
    with pytest.raises(EditError):
        ctl.update_background(sid, i, colour="red")
    with pytest.raises(EditError):
        ctl.update_background(sid, 5, opacity=0.5)
    depth = len(ctl.stack._undo)
    ctl.update_background(sid, i, opacity=0.5)          # no change: no undo step
    assert len(ctl.stack._undo) == depth
    ctl.remove_background(sid, i)
    assert ctl.wb.sheet(sid).backgrounds == []
    ctl.stack.undo()
    assert len(ctl.wb.sheet(sid).backgrounds) == 1


def test_send_behind_and_bring_to_front(ctl):
    sid = ctl.wb.sheets[0].id
    key = (sid, 1, 1)
    ctl.insert_picture(key, image(300, 150), floating=True)
    ctl.set_chart_options(key, anchor=[4, 2])
    ctl.send_picture_behind_cells(key)
    assert ctl.wb.cell(key) is None or ctl.wb.cell(key).is_blank, "the cell is free again"
    pic = ctl.wb.sheet(sid).backgrounds[0]
    assert (pic.row, pic.col) == (4, 2) and pic.width == 300
    ctl.stack.undo()                                       # one step restores the floating picture
    assert ctl.wb.cell(key).flags["chart"]["anchor"] == [4, 2] and ctl.wb.sheet(sid).backgrounds == []
    ctl.stack.redo()
    ctl.set_contents([((sid, 4, 2), parse_input("occupied"))])
    with pytest.raises(EditError, match="C5 is not empty"):
        ctl.bring_background_to_front(sid, 0)
    ctl.set_contents([((sid, 4, 2), CellContent.blank())])
    front = ctl.bring_background_to_front(sid, 0)
    assert front == (sid, 4, 2) and ctl.wb.cell(front).kind is CellType.VALUE
    assert ctl.wb.cell(front).flags["chart"]["width"] == 300 and ctl.wb.sheet(sid).backgrounds == []


def test_picture_in_a_cell_goes_behind_at_its_own_size(ctl):
    sid = ctl.wb.sheets[0].id
    ctl.insert_picture((sid, 0, 0), image(120, 90), floating=False)
    ctl.send_picture_behind_cells((sid, 0, 0))
    pic = ctl.wb.sheet(sid).backgrounds[0]
    assert (pic.row, pic.col, pic.width, pic.height) == (0, 0, 120, 90)


# -------------------------------------------------------------------- GUI
pytest.importorskip("PySide6")

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtWidgets import QApplication, QDockWidget  # noqa: E402

from pysheet.gui.main_window import MainWindow  # noqa: E402


@pytest.fixture
def win(qtbot, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Yes)
    w = MainWindow(AppSettings(str(tmp_path / "s.json")), TrustStore(str(tmp_path / "t.json")), check_recovery=False)
    qtbot.addWidget(w)
    w.resize(1300, 900)
    w.show()
    for dock in w.findChildren(QDockWidget):
        dock.hide()
    QApplication.processEvents()
    yield w
    w.controller.stack.mark_clean()
    w.close()


def red_file(tmp_path, w=300, h=200):
    path = str(tmp_path / "red.png")
    img = QImage(w, h, QImage.Format_RGB32)
    img.fill(QColor("#ff0000"))
    img.save(path)
    return path


def pixel(win, point):
    return QColor(win.view.viewport().grab().toImage().pixel(point)).name()


def test_picture_shows_through_and_cells_stay_usable(qtbot, win, tmp_path):
    sid = win.current_sheet_id
    win.view.go_to(1, 1)
    assert win.insert_background_picture(red_file(tmp_path)) == 0
    QApplication.processEvents()
    rect = win.view.background_rect(win.view.backgrounds()[0])
    inside = rect.topLeft() + QPoint(150, 100)
    assert pixel(win, inside) == "#ff0000", "an empty cell is transparent"
    idx = win.view.indexAt(inside)
    assert rect.contains(win.view.visualRect(idx).center())
    # A click on a covered cell selects that cell, and typing goes into it.
    qtbot.mouseClick(win.view.viewport(), Qt.LeftButton, Qt.NoModifier, inside)
    assert (win.view.currentIndex().row(), win.view.currentIndex().column()) == (idx.row(), idx.column())
    win.view.setFocus()
    qtbot.keyClicks(win.view, "1")
    editor = QApplication.focusWidget()
    qtbot.keyClicks(editor, "2.5")
    qtbot.keyClick(editor, Qt.Key_Return)
    assert win.controller.wb.cell((sid, idx.row(), idx.column())).value == 12.5
    # A filled cell covers the picture; the picture's anchor cell is free too.
    win.controller.apply_style([(sid, 1, 1)], {"background": "#ffffcc"})
    QApplication.processEvents()
    assert pixel(win, win.view.visualRect(win.model.index(1, 1)).center()) == "#ffffcc"
    assert win.controller.wb.cell((sid, 1, 1)) is None or not win.controller.wb.cell((sid, 1, 1)).value


def test_opacity_and_zoom(win, tmp_path):
    win.view.go_to(0, 0)
    win.insert_background_picture(red_file(tmp_path))
    sid = win.current_sheet_id
    win.controller.update_background(sid, 0, opacity=0.5)
    QApplication.processEvents()
    pic = win.view.backgrounds()[0]
    point = win.view.background_rect(pic).topLeft() + QPoint(40, 40)
    faded = QColor(win.view.viewport().grab().toImage().pixel(point))
    assert faded.red() > 240 and 100 < faded.green() < 160, faded.name()
    before = win.view.background_rect(pic)
    win.view.set_zoom(1.5)
    QApplication.processEvents()
    after = win.view.background_rect(win.view.backgrounds()[0])
    assert abs(after.width() - before.width() * 1.5) <= 1 and abs(after.height() - before.height() * 1.5) <= 1


def test_move_resize_and_nudge_with_the_frame(qtbot, win, tmp_path):
    sid = win.current_sheet_id
    win.view.go_to(1, 1)
    win.insert_background_picture(red_file(tmp_path, 200, 100))
    frame = win.edit_background(0)
    QApplication.processEvents()
    assert frame.hasFocus() and win.view.editing_background == 0
    start = frame.rect().center()
    # Move: the frame follows the mouse, so the release is at the same local point.
    qtbot.mousePress(frame, Qt.LeftButton, Qt.NoModifier, start)
    qtbot.mouseMove(frame, start + QPoint(37, 25))
    qtbot.mouseRelease(frame, Qt.LeftButton, Qt.NoModifier, start)
    pic = win.controller.wb.sheet(sid).backgrounds[0]
    got = win.view.background_rect(pic).topLeft()
    assert got == frame.pos(), "stored position matches where it was dropped"
    # Resize from the corner keeps the proportions ...
    corner = QPoint(frame.width() - 4, frame.height() - 4)
    qtbot.mousePress(frame, Qt.LeftButton, Qt.NoModifier, corner)
    qtbot.mouseRelease(frame, Qt.LeftButton, Qt.NoModifier, corner + QPoint(100, 0))
    pic = win.controller.wb.sheet(sid).backgrounds[0]
    assert (pic.width, pic.height) == (300, 150)
    # ... unless Shift is held.
    corner = QPoint(frame.width() - 4, frame.height() - 4)
    qtbot.mousePress(frame, Qt.LeftButton, Qt.ShiftModifier, corner)
    qtbot.mouseRelease(frame, Qt.LeftButton, Qt.ShiftModifier, corner + QPoint(0, 50))
    pic = win.controller.wb.sheet(sid).backgrounds[0]
    assert (pic.width, pic.height) == (300, 200)
    dx = pic.dx
    qtbot.keyClick(frame, Qt.Key_Right)
    qtbot.keyClick(frame, Qt.Key_Down, Qt.ShiftModifier)
    pic = win.controller.wb.sheet(sid).backgrounds[0]
    assert pic.dx == dx + 1
    qtbot.keyClick(frame, Qt.Key_Escape)
    assert win.background_editor is None and win.view.editing_background is None
    for _ in range(5):                  # move, two resizes, two nudges: one undo step each
        win.controller.stack.undo()
    pic = win.controller.wb.sheet(sid).backgrounds[0]
    assert (pic.row, pic.col, pic.dx, pic.dy, pic.width) == (1, 1, 0, 0, 200)


def test_clicking_the_grid_ends_editing(qtbot, win, tmp_path):
    win.insert_background_picture(red_file(tmp_path))
    win.edit_background(0)
    QApplication.processEvents()
    win.view.setFocus()
    qtbot.wait(20)
    assert win.background_editor is None


def test_context_menus(qtbot, win, tmp_path, monkeypatch):
    menus = []
    monkeypatch.setattr(MainWindow, "_exec_menu", lambda self, menu, pos: menus.append(menu))
    sid = win.current_sheet_id
    win.view.go_to(1, 1)
    win.insert_background_picture(red_file(tmp_path))
    rect = win.view.background_rect(win.view.backgrounds()[0])
    win.view.go_to(3, 2)
    win._grid_menu(rect.topLeft() + QPoint(150, 80))
    sub = [a.menu() for a in menus[-1].actions() if a.menu() is not None and "behind the cells" in a.text()]
    assert sub, [a.text() for a in menus[-1].actions()]
    labels = [a.text() for a in sub[0].actions()]
    assert "Move or resize" in labels and "Bring in front of the cells" in labels and "Delete picture" in labels
    opacity = [a.menu() for a in sub[0].actions() if a.text() == "Opacity"][0]
    [a for a in opacity.actions() if a.text() == "25 %"][0].trigger()
    assert win.controller.wb.sheet(sid).backgrounds[0].opacity == 0.25
    # Outside the picture there is no such submenu.
    win._grid_menu(rect.bottomRight() + QPoint(200, 200))
    assert not [a for a in menus[-1].actions() if "behind the cells" in a.text() and a.menu() is not None]
    [a for a in sub[0].actions() if a.text() == "Delete picture"][0].trigger()
    assert win.controller.wb.sheet(sid).backgrounds == []


def test_send_a_floating_picture_behind(qtbot, win, tmp_path, monkeypatch):
    menus = []
    monkeypatch.setattr(MainWindow, "_exec_menu", lambda self, menu, pos: menus.append(menu))
    sid = win.current_sheet_id
    win.view.go_to(2, 2)
    win.insert_picture(True, red_file(tmp_path))
    QApplication.processEvents()
    assert (sid, 2, 2) in win.overlays.items
    win.chart_menu((sid, 2, 2), QPoint(0, 0))
    [a for a in menus[-1].actions() if a.text() == "Send behind the cells"][0].trigger()
    QApplication.processEvents()
    assert (sid, 2, 2) not in win.overlays.items, "no widget left to swallow clicks"
    assert win.controller.wb.sheet(sid).backgrounds[0].row == 2
    rect = win.view.background_rect(win.view.backgrounds()[0])
    assert pixel(win, rect.topLeft() + QPoint(30, 30)) == "#ff0000"


def test_switching_sheets(win, tmp_path):
    win.insert_background_picture(red_file(tmp_path))
    win.edit_background(0)
    win.controller.add_sheet()
    QApplication.processEvents()
    assert win.background_editor is None and win.view.backgrounds() == []
