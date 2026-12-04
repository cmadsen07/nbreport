"""Text boxes, comments, zoom, pasted pictures, formula bar growth, cell editor
menus, empty charts (release 1.2)."""

import os

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt
from PySide6.QtGui import QColor, QImage, QTextCursor, QWheelEvent
from PySide6.QtWidgets import QApplication

from pysheet.app.settings import AppSettings
from pysheet.core.charts import EMPTY_CHART_CODE, chart_of, comment_of, is_textbox
from pysheet.core.parsing import parse_input
from pysheet.core.worksheet import DEFAULT_COL_WIDTH, DEFAULT_ROW_HEIGHT
from pysheet.gui.main_window import MainWindow
from pysheet.persistence.workbook_file import load_workbook, save_workbook
from pysheet.security.trust import TrustStore

from test_gui import no_modal_dialogs, wait_engine  # noqa: F401 - autouse fixture re-export


@pytest.fixture
def win(qtbot, tmp_path):
    w = MainWindow(AppSettings(str(tmp_path / "settings.json")), TrustStore(str(tmp_path / "trust.json")))
    qtbot.addWidget(w)
    w.resize(1300, 850)
    w.show()
    QApplication.processEvents()
    yield w
    w.controller.stack.mark_clean()
    w.close()


def sid(win):
    return win.current_sheet_id


def K(win, r, c):
    return (sid(win), r, c)


def picture(w=120, h=50, color="#4285f4"):
    image = QImage(w, h, QImage.Format_RGB32)
    image.fill(QColor(color))
    return image


def menu_runner(win, pick=None):
    seen = {}

    def run(menu, pos):
        actions = {}

        def collect(m):
            for a in m.actions():
                if a.menu() is not None:
                    collect(a.menu())
                if a.text():
                    actions.setdefault(a.text(), a)

        collect(menu)
        seen["labels"] = list(actions)
        seen["menu"] = menu
        if pick is not None:
            assert pick in actions, list(actions)
            actions[pick].trigger()

    win._exec_menu = run
    return seen


# ---------------------------------------------------------------- markdown
def test_find_math_skips_code_and_prices():
    from pysheet.gui.textbox import find_math

    text = ("Inline $x^2$ and display $$\\int_0^1 f\\,dx$$.\n"
            "Prices: costs $5 and $10.\n"
            "`$not math$` and\n```\n$also not$\n```\n"
            "Escaped \\$ sign; spaced $ a $ stays.")
    assert find_math(text) == [("\\int_0^1 f\\,dx", True), ("x^2", False)]


def test_document_contains_formulas_and_pictures(qtbot):
    from PySide6.QtGui import QFont

    from pysheet.gui.textbox import build_document, encode_image

    name, data = encode_image(picture())
    doc, errors = build_document("# Title\n\nGain $G$ dB\n\n![picture](img:%s)\n" % name, {name: data}, 300, QFont())
    html = doc.toHtml()
    assert errors == [] and 'src="math:0"' in html and 'src="img:%s"' % name in html
    _, errors = build_document("bad $\\frac{$ formula", {}, 300, QFont())
    assert errors  # reported, the text still renders


def test_markdown_to_html_embeds_everything(qtbot):
    from pysheet.gui.textbox import encode_image, markdown_to_html

    name, data = encode_image(picture())
    html = markdown_to_html("**Bold** $x^2$\n\n![picture](img:%s)" % name, {name: data})
    assert "font-weight" in html and html.count("data:image/png;base64,") == 2
    assert "img:" not in html and "math:" not in html


# --------------------------------------------------------------- text box
def test_insert_and_edit_textbox_with_pasted_picture(qtbot, win, tmp_path):
    win.view.go_to(2, 3)
    win.insert_textbox()
    key = K(win, 2, 3)
    item = win.overlays.items[key]
    editor = item.editor
    assert editor is not None and editor.hasFocus()
    editor.insertPlainText("## Notes\nGain $G_T$ is flat.")
    mime = QMimeData()
    mime.setImageData(picture())
    editor.moveCursor(QTextCursor.End)
    editor.insertFromMimeData(mime)
    qtbot.keyClick(editor, Qt.Key_Return, Qt.ControlModifier)
    cell = win.controller.wb.cell(key)
    assert is_textbox(cell) and cell.value.startswith("## Notes\nGain $G_T$ is flat.\n\n![picture](img:")
    images = cell.flags["textbox"]["images"]
    assert len(images) == 1 and item.editor is None
    assert win.model.flags(win.model.index(2, 3)) & Qt.ItemIsEditable == Qt.NoItemFlags  # not typed into
    assert win.model.data(win.model.index(2, 3)) in ("", None)  # the box shows it, not the cell
    # the picture is dropped when its reference is deleted
    win.controller.set_textbox(key, "just text")
    assert "images" not in win.controller.wb.cell(key).flags["textbox"]
    win.controller.stack.undo()
    assert len(win.controller.wb.cell(key).flags["textbox"]["images"]) == 1
    # saved and loaded intact
    path = str(tmp_path / "box.pysheet")
    save_workbook(win.controller.wb, path)
    again = load_workbook(path).sheets[0].cells[(2, 3)]
    assert again.value == cell.value and again.flags["textbox"]["images"] == images


def test_textbox_menu_background_border_and_editor(qtbot, win):
    key = K(win, 1, 1)
    win.controller.insert_textbox(key, "Hello")
    win.overlays.rebuild()
    menu_runner(win, "Note yellow")
    win.chart_menu(key, QPoint(0, 0))
    assert win.controller.wb.cell(key).flags["textbox"]["background"] == "#fff8c5"
    menu_runner(win, "Border")
    win.chart_menu(key, QPoint(0, 0))
    assert win.controller.wb.cell(key).flags["textbox"]["border"] is False
    menu_runner(win, "Border")
    win.chart_menu(key, QPoint(0, 0))
    assert "border" not in win.controller.wb.cell(key).flags["textbox"]
    seen = menu_runner(win, "Open in cell editor")
    win.chart_menu(key, QPoint(0, 0))
    assert "Edit text" in seen["labels"] and "Delete text box" in seen["labels"]
    assert win.cell_editor.isVisible() and win.cell_editor.key == key
    assert win.cell_editor.pane.editor.toPlainText() == "Hello"
    win.cell_editor.pane.editor.setPlainText("42")   # stays text, not a number
    win.cell_editor.apply()
    assert win.controller.wb.cell(key).value == "42" and is_textbox(win.controller.wb.cell(key))
    # text boxes are not listed as charts
    assert win.charts_dock.widget().list.count() == 0


def test_textbox_resizes_without_keeping_ratio(qtbot, win):
    key = K(win, 0, 0)
    win.controller.insert_textbox(key, "x", width=300, height=100)
    win.controller.set_chart_options(key, width=400)
    assert chart_of(win.controller.wb.cell(key))["height"] == 100


# --------------------------------------------------------------- comments
def test_cell_comments(qtbot, win, tmp_path):
    key = K(win, 1, 0)
    win.controller.set_contents([(key, parse_input("5"))])
    win._ask_comment = lambda current, where: "Measured on VNA #2"
    seen = menu_runner(win, "Add comment…")
    win.view.go_to(1, 0)
    win._grid_menu(win.view.visualRect(win.model.index(1, 0)).center())
    assert comment_of(win.controller.wb.cell(key)) == "Measured on VNA #2"
    tip = win.model.data(win.model.index(1, 0), Qt.ToolTipRole)
    assert tip.startswith("Comment") and "Measured on VNA #2" in tip
    seen = menu_runner(win)
    win._grid_menu(QPoint(5, 5))
    assert "Edit comment…" in seen["labels"] and "Delete comment" in seen["labels"]
    # comments move with their cell
    win.controller.insert_lines(sid(win), "row", 0, 1)
    assert comment_of(win.controller.wb.cell(K(win, 2, 0))) == "Measured on VNA #2"
    path = str(tmp_path / "c.pysheet")
    save_workbook(win.controller.wb, path)
    assert load_workbook(path).sheets[0].cells[(2, 0)].flags["comment"]["text"] == "Measured on VNA #2"
    win.controller.set_comment(K(win, 2, 0), "")
    assert comment_of(win.controller.wb.cell(K(win, 2, 0))) is None
    win.controller.stack.undo()
    assert comment_of(win.controller.wb.cell(K(win, 2, 0)))
    # Shift+F2 action on the current cell
    win.view.go_to(5, 5)
    win._ask_comment = lambda current, where: "note"
    win.actions["insert.comment"].trigger()
    assert comment_of(win.controller.wb.cell(K(win, 5, 5))) == "note"
    assert win.actions["insert.comment"].shortcut().toString() == "Shift+F2"


def test_chart_and_textbox_comments_and_exports(qtbot, win, tmp_path):
    from pysheet.persistence.export import export_html, export_xlsx

    key = K(win, 0, 2)
    win.controller.insert_textbox(key, "**Box**")
    win.overlays.rebuild()
    win._ask_comment = lambda current, where: "check this"
    menu_runner(win, "Add comment…")
    win.chart_menu(key, QPoint(0, 0))
    assert comment_of(win.controller.wb.cell(key)) == "check this"
    from pysheet.gui.textbox import markdown_to_html

    html_path = str(tmp_path / "x.html")
    export_html(win.controller.wb, html_path, textbox_renderer=markdown_to_html)
    page = open(html_path, encoding="utf-8").read()
    assert "class='textbox'" in page and "Comment: check this" in page and "Box" in page
    xlsx = str(tmp_path / "x.xlsx")
    export_xlsx(win.controller.wb, xlsx)
    openpyxl = pytest.importorskip("openpyxl")
    rows = [[c.value for c in row] for row in openpyxl.load_workbook(xlsx)["PySheet code"].iter_rows()]
    assert ["Sheet1", "C1", "Text box (Markdown)", "**Box**"] in rows and ["Sheet1", "C1", "Comment", "check this"] in rows


# ------------------------------------------------------------------- zoom
def test_ctrl_wheel_zoom_scales_grid_and_overlays(qtbot, win):
    sheet = win.controller.wb.sheet(sid(win))
    win.controller.resize(sid(win), "col", {1: 200})
    key = K(win, 3, 3)
    win.controller.insert_textbox(key, "zoom me", width=300, height=120)
    win.overlays.rebuild()
    vp = win.view.viewport()
    pos = QPointF(50, 50)
    wheel = QWheelEvent(pos, vp.mapToGlobal(pos), QPoint(0, 0), QPoint(0, 120), Qt.NoButton, Qt.ControlModifier,
                        Qt.NoScrollPhase, False)
    QApplication.sendEvent(vp, wheel)
    QApplication.processEvents()
    assert win.view.zoom == 1.1 and win.zoom_label.text() == "110%"
    win.view.set_zoom(1.5)
    QApplication.processEvents()
    assert win.view.columnWidth(1) == 300 and win.view.columnWidth(0) == round(DEFAULT_COL_WIDTH * 1.5)
    assert win.view.rowHeight(0) == round(DEFAULT_ROW_HEIGHT * 1.5)
    win.overlays.reposition()
    assert win.overlays.items[key].width() == 450
    font = win.model.data(win.model.index(0, 0), Qt.FontRole)
    assert font is None or font.pointSizeF() > 10
    # resizing a column while zoomed stores the unscaled width
    win.view.horizontalHeader().resizeSection(2, 240)
    win.view._commit_sizes()
    assert sheet.col_widths[2] == 160
    win.actions["view.zoom_reset"].trigger()
    assert win.view.zoom == 1.0 and win.view.columnWidth(2) == 160 and win.view.columnWidth(1) == 200


# --------------------------------------------------------- pasted pictures
def test_pasted_picture_floats_by_default(qtbot, win):
    QApplication.clipboard().setImage(picture(300, 100))
    win.view.go_to(1, 1)
    win.view.setFocus()
    win.paste()
    cell = win.controller.wb.cell(K(win, 1, 1))
    assert chart_of(cell) is not None and chart_of(cell)["width"] == 300
    win.settings.set("paste_images_floating", False)
    QApplication.clipboard().setImage(picture(300, 100))
    win.view.go_to(4, 1)
    win.paste()
    cell = win.controller.wb.cell(K(win, 4, 1))
    assert cell.value.width == 300 and chart_of(cell) is None


# ------------------------------------------------------- formula bar growth
def test_formula_bar_growth_modes(qtbot, win):
    win.controller.set_contents([(K(win, 0, 0), parse_input("=1 +\\\n2 +\\\n3"))])
    win.controller.set_contents([(K(win, 0, 0), parse_input("=x = 1\nx + 1"))])
    bar = win.formula_bar.editor
    win.view.go_to(1, 0)
    win.view.go_to(0, 0)
    QApplication.processEvents()
    one = bar.height()
    assert bar.document().blockCount() == 2
    bar.setFocus()
    QApplication.processEvents()
    assert bar.height() > one          # grows while editing
    win.view.setFocus()
    QApplication.processEvents()
    assert bar.height() == one         # back to one line
    bar.set_expand_mode("always")
    assert bar.height() > one
    bar.set_expand_mode("never")
    bar.setFocus()
    QApplication.processEvents()
    assert bar.height() == one
    win.view.setFocus()


# --------------------------------------------------------------- menus
def test_open_in_cell_editor_from_cell_menu(qtbot, win):
    key = K(win, 2, 2)
    win.controller.set_contents([(key, parse_input("=1 + 1"))])
    win.view.go_to(2, 2)
    seen = menu_runner(win, "Open in cell editor")
    win._grid_menu(win.view.visualRect(win.model.index(2, 2)).center())
    assert seen["labels"][0] == "Open in cell editor"
    assert win.cell_editor.isVisible() and win.cell_editor.key == key
    assert win.cell_editor.pane.editor.toPlainText() == "1 + 1"


@pytest.mark.skipif(not __import__("importlib").util.find_spec("matplotlib"), reason="matplotlib not installed")
def test_insert_empty_chart_and_open_from_chart_menu(qtbot, win):
    win.view.go_to(1, 4)
    win.insert_empty_chart()
    key = K(win, 1, 4)
    cell = win.controller.wb.cell(key)
    assert cell.source == EMPTY_CHART_CODE and chart_of(cell) is not None
    assert win.cell_editor.isVisible() and win.cell_editor.key == key
    win.run_all()
    wait_engine(qtbot, win)
    from pyshared.kernel.values import ImageValue

    assert isinstance(win.controller.wb.cell(key).value, ImageValue)
    win.cell_editor.hide()
    win.view.go_to(0, 0)
    seen = menu_runner(win, "Open in cell editor")
    win.chart_menu(key, QPoint(0, 0))
    assert "Add comment…" in seen["labels"]
    assert win.cell_editor.isVisible() and win.cell_editor.key == key
    assert win.actions["insert.empty_chart"].text() == "&Empty chart"


def test_ctrl_v_pastes_picture_into_textbox_being_edited(qtbot, win):
    win.view.go_to(0, 0)
    win.insert_textbox()
    editor = win.overlays.items[K(win, 0, 0)].editor
    editor.insertPlainText("Before")
    QApplication.clipboard().setImage(picture(80, 40, "#34a853"))
    win.actions["edit.paste"].trigger()
    assert "![picture](img:" in editor.toPlainText() and len(editor.images) == 1
    win.overlays.items[K(win, 0, 0)].finish_edit()
    cell = win.controller.wb.cell(K(win, 0, 0))
    assert cell.value.startswith("Before\n\n![picture](img:") and len(cell.flags["textbox"]["images"]) == 1
    assert chart_of(win.controller.wb.cell(K(win, 0, 1))) is None  # nothing pasted into the grid


# ------------------------------------------------------- background saving
def test_save_does_not_block_and_keeps_later_edits_unsaved(qtbot, win, tmp_path, monkeypatch):
    import threading
    import time

    from pysheet.app.controller import WorkbookController

    gate = threading.Event()
    real_write = WorkbookController.write_save

    def slow_write(job):          # a slow network share
        gate.wait(10)
        real_write(job)

    monkeypatch.setattr(WorkbookController, "write_save", staticmethod(slow_write))
    path = str(tmp_path / "bg.pysheet")
    win.controller.set_contents([(K(win, 0, 0), parse_input("first"))])
    win.controller.path = path
    t0 = time.monotonic()
    assert win.save()
    assert time.monotonic() - t0 < 1.0                   # returned at once
    assert "(saving" in win.windowTitle()
    # keep working while it saves
    win.controller.set_contents([(K(win, 1, 0), parse_input("typed while saving"))])
    QApplication.processEvents()
    win.save()                                           # second Ctrl+S: queued
    gate.set()
    assert win.wait_for_writes(20)
    assert "(saving" not in win.windowTitle()
    saved = load_workbook(path).sheets[0].cells
    assert saved[(0, 0)].value == "first" and saved[(1, 0)].value == "typed while saving"
    assert not win.controller.dirty                      # the queued save covered the later edit


def test_edits_during_save_stay_unsaved(qtbot, win, tmp_path, monkeypatch):
    import threading

    from pysheet.app.controller import WorkbookController

    gate = threading.Event()
    real_write = WorkbookController.write_save
    monkeypatch.setattr(WorkbookController, "write_save", staticmethod(lambda job: (gate.wait(10), real_write(job))))
    path = str(tmp_path / "bg2.pysheet")
    win.controller.path = path
    win.controller.set_contents([(K(win, 0, 0), parse_input("a"))])
    win.save()
    win.controller.set_contents([(K(win, 0, 1), parse_input("b"))])
    win._save_again = None                               # (no queued save in this test)
    gate.set()
    assert win.wait_for_writes(20)
    assert win.controller.dirty and (0, 1) not in load_workbook(path).sheets[0].cells


def test_failed_background_save_reports_and_stays_dirty(qtbot, win, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    from pysheet.app.controller import WorkbookController

    shown = []
    monkeypatch.setattr(QMessageBox, "critical", lambda *a, **k: shown.append(a[2]))

    def fail(job):
        raise PermissionError(13, "Access is denied")

    monkeypatch.setattr(WorkbookController, "write_save", staticmethod(fail))
    win.controller.path = str(tmp_path / "x.pysheet")
    win.controller.set_contents([(K(win, 0, 0), parse_input("a"))])
    assert win.save()
    assert win.wait_for_writes(10)
    assert shown and "Access is denied" in shown[0] and win.controller.dirty
    assert not win.save(wait=True)                       # blocking save reports failure too
