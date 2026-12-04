"""Milestone 7 GUI: chart overlays, chart window, LaTeX cells, previews."""

import time

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("matplotlib")

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from pysheet.app.settings import AppSettings
from pysheet.core.cell import CellContent, CellType
from pysheet.core.charts import chart_code, chart_of, detect_header
from pysheet.gui.main_window import MainWindow
from pysheet.gui.spreadsheet_model import LatexRole
from pyshared.kernel.values import ImageValue
from pysheet.security.trust import TrustStore

from test_gui import no_modal_dialogs, wait_engine  # noqa: F401 - autouse fixture re-export


@pytest.fixture
def win(qtbot, tmp_path):
    w = MainWindow(AppSettings(str(tmp_path / "settings.json")), TrustStore(str(tmp_path / "trust.json")))
    qtbot.addWidget(w)
    w.resize(1300, 850)
    w.show()
    yield w
    for cw in list(w.chart_windows.values()):
        cw.close()
    w.controller.stack.mark_clean()
    w.close()


def move(widget, x, y, buttons):
    from PySide6.QtCore import QEvent, QPointF
    from PySide6.QtGui import QMouseEvent

    local = QPointF(x, y)
    ev = QMouseEvent(QEvent.MouseMove, local, widget.mapToGlobal(local), Qt.NoButton, buttons, Qt.NoModifier)
    QApplication.sendEvent(widget, ev)


def key(win, ref):
    return win.controller.wb.key(ref, win.current_sheet_id)


def pump(win, seconds=0.5):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        QApplication.processEvents()
        win.controller.engine.process_messages(0.01)


def fill(win):
    c = win.controller
    c.edit_cell(key(win, "A1"), "Frequency (GHz)")
    c.edit_cell(key(win, "B1"), "Gain (dB)")
    for i in range(6):
        c.edit_cell(key(win, "A%d" % (i + 2)), str(1 + i))
        c.edit_cell(key(win, "B%d" % (i + 2)), str(20 - i))


def test_chart_code_generation(win):
    fill(win)
    region = (0, 0, 6, 1)
    assert detect_header(win.controller.wb, win.current_sheet_id, region)
    code = chart_code(win.controller.wb, win.current_sheet_id, region, "line", title="S21")
    assert 'x = cells("A2:A7")' in code and "ax.plot(x, cells(\"B2:B7\"), label='Gain (dB)')" in code
    assert code.rstrip().endswith("fig") and "set_title('S21')" in code
    compile(code, "<chart>", "exec")
    for kind in ("scatter", "bar", "semilogx", "semilogy"):
        compile(chart_code(win.controller.wb, win.current_sheet_id, region, kind), "<chart>", "exec")


def test_m7_acceptance_gui(qtbot, win):
    """Plot spreadsheet data, change inputs, refresh plot, display a LaTeX cell."""
    fill(win)
    win.view.select_region((0, 0, 6, 1))
    from pysheet.gui import main_window as mw

    # drive the insert dialog without showing it
    orig = mw.InsertChartDialog.exec
    mw.InsertChartDialog.exec = lambda self: (self.title.setText("Gain"), mw.InsertChartDialog.Accepted)[1]
    try:
        win.insert_chart()
    finally:
        mw.InsertChartDialog.exec = orig
    ck = key(win, "D1")
    assert chart_of(win.controller.wb.cell(ck))["title"] == "Gain"
    win.run_all()
    wait_engine(qtbot, win)
    img = win.controller.wb.cell(ck).value
    assert isinstance(img, ImageValue)
    item = win.overlays.items[ck]
    assert item.isVisible() and item.width() == 480 and item.height() == 320
    assert item.geometry().topLeft() == win.view.visualRect(win.model.index(0, 3)).topLeft()
    y_before = img.meta["axes"][0]["series"][0]["y"]
    win.controller.edit_cell(key(win, "B4"), "99")
    wait_engine(qtbot, win)
    img2 = win.controller.wb.cell(ck).value
    assert img2 is not img and img2.meta["axes"][0]["series"][0]["y"][2] == 99 and y_before[2] == 18
    # LaTeX cell renders locally and the row grows to fit
    win.controller.set_contents([(key(win, "A10"), CellContent(CellType.LATEX, r"\frac{V_{out}}{V_{in}} = \frac{1}{1 + j\omega RC}"))])
    image, error = win.model.data(win.model.index(9, 0), LatexRole)
    assert error is None and image is not None and not image.isNull()
    assert win.model.data(win.model.index(9, 0)) == ""  # painted, not shown as source text
    assert win.controller.wb.sheets[0].row_heights.get(9, 24) > 24


COLW = 50


def test_overlay_move_resize_and_undo(qtbot, win):
    # Narrow columns and the window at the screen's corner: with the default columns the drag target lies beyond
    # the offscreen screen (smaller in logical pixels on Windows), where Qt clamps the pointer and the chart
    # lands short.
    win.move(0, 0)
    for c in range(10):
        win.view.setColumnWidth(c, COLW)
    fill(win)
    win.controller.insert_chart(key(win, "D1"), chart_code(win.controller.wb, win.current_sheet_id, (0, 0, 6, 1)))
    win.run_all()
    wait_engine(qtbot, win)
    ck = key(win, "D1")
    item = win.overlays.items[ck]
    vp = win.view.viewport()
    start = item.geometry().center()
    target_rect = win.view.visualRect(win.model.index(3, 6))
    delta = target_rect.topLeft() + QPoint(5, 5) - item.geometry().topLeft()
    # Grab near the top-left corner so the pointer stays on the (small)
    # offscreen screen; Qt clamps positions beyond its edge.
    grab = QPoint(10, 10)
    QTest.mousePress(item, Qt.LeftButton, Qt.NoModifier, grab)
    QTest.mouseMove(item, grab + delta)
    # The chart has already moved with the pointer, so in its own coordinates
    # the pointer is back at the grab point.
    QTest.mouseRelease(item, Qt.LeftButton, Qt.NoModifier, grab)
    pump(win, 0.2)
    from PySide6.QtGui import QGuiApplication

    screen = QGuiApplication.primaryScreen()
    assert chart_of(win.controller.wb.cell(ck))["anchor"] == [3, 6], (
        screen.geometry(), screen.devicePixelRatio(), vp.mapToGlobal(target_rect.topLeft()))
    assert win.controller.wb.cell(ck).state.value in ("fresh",)  # moving does not recalculate
    # resize via the handle
    br = QPoint(item.width() - 4, item.height() - 4)
    QTest.mousePress(item, Qt.LeftButton, Qt.NoModifier, br)
    QTest.mouseMove(item, br + QPoint(100, 40))
    QTest.mouseRelease(item, Qt.LeftButton, Qt.NoModifier, br + QPoint(100, 40))
    wait_engine(qtbot, win)
    ch = chart_of(win.controller.wb.cell(ck))
    assert (ch["width"], ch["height"]) == (580, 360)
    assert win.controller.wb.cell(ck).value.width == 580  # re-rendered at the new size
    win.view.setFocus()
    win.undo()
    win.undo()
    assert chart_of(win.controller.wb.cell(ck))["anchor"] == [0, 3]
    del start, vp


def test_chart_window_readout_tooltip_and_zoom(qtbot, win):
    fill(win)
    win.controller.insert_chart(key(win, "D1"), chart_code(win.controller.wb, win.current_sheet_id, (0, 0, 6, 1)))
    win.run_all()
    wait_engine(qtbot, win)
    ck = key(win, "D1")
    win.open_chart_window(ck)
    cw = win.chart_windows[ck]
    pump(win, 1.0)
    canvas = cw.canvas
    assert canvas.value is not None and abs(canvas.value.width - canvas.width()) <= 1  # rendered at window size
    ax = canvas.axes()[0]
    sx, sy = canvas._scale()
    from pysheet.gui.charts import _to_data, _to_pixel

    px, py = _to_pixel(ax, 3, 18, sx, sy)
    x, y = _to_data(ax, px, py, sx, sy)
    assert abs(x - 3) < 1e-6 and abs(y - 18) < 1e-6
    assert canvas.nearest_point(ax, px + 3, py - 2) == ("Gain (dB)", 3.0, 18.0)
    readouts = []
    canvas.readout.connect(readouts.append)
    move(canvas, px, py, Qt.NoButton)
    assert readouts and readouts[-1].startswith("x = 3")
    # box zoom -> re-render with new limits (store=False keeps the sheet chart unchanged)
    p0, p1 = _to_pixel(ax, 2, 15, sx, sy), _to_pixel(ax, 4, 19, sx, sy)
    QTest.mousePress(canvas, Qt.LeftButton, Qt.NoModifier, QPoint(int(p0[0]), int(p1[1])))
    move(canvas, p1[0], p0[1], Qt.LeftButton)
    QTest.mouseRelease(canvas, Qt.LeftButton, Qt.NoModifier, QPoint(int(p1[0]), int(p0[1])))
    pump(win, 1.0)
    xl = canvas.axes()[0]["xlim"]
    assert abs(xl[0] - 2) < 0.1 and abs(xl[1] - 4) < 0.1
    assert win.controller.wb.cell(ck).value.meta["axes"][0]["xlim"] != xl


def test_details_preview_and_value_viewer(qtbot, win):
    win.controller.edit_cell(key(win, "A1"), "=import pandas as pd\npd.DataFrame({'f': [1.0, 2.0, 3.0], 'name': ['a', 'b', 'c']})")
    win.run_all()
    wait_engine(qtbot, win)
    win.details_dock.show()
    win.details_dock.raise_()
    win.view.go_to(0, 0)
    win._refresh_details()
    assert win.details.preview.currentIndex() == 2
    model = win.details.table.table.model()
    assert model.rowCount() == 3 and model.columnCount() == 2 and model.headerData(1, Qt.Horizontal) == "name"
    assert model.data(model.index(2, 1)) == "c"
    win.open_value_viewer(key(win, "A1"))
    viewers = [w for w in QApplication.topLevelWidgets() if w.windowTitle().endswith("!A1") and w.isVisible()]
    assert viewers
    for v in viewers:
        v.close()
    # expanded display mode shows multi-line text in the cell
    win.controller.set_display_mode([key(win, "A1")], "expanded")
    assert "\n" in win.model.data(win.model.index(0, 0))
