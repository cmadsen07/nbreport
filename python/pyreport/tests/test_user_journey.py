"""The user-journey suite: PyReport used the way a person uses it.

Each test drives the real main window with key presses, mouse clicks, menu
clicks and real modal dialogs (tests/ui.py), then checks what the user would
see on the page and what ends up in the document and files.

    python -m pytest tests/test_user_journey.py                 # headless (also in CI)
    set PYREPORT_TEST_SCREEN=1 & python -m pytest tests/test_user_journey.py   # in real windows
    (PYREPORT_TEST_SLOW=150 slows it down enough to watch)
"""

import os
import sys
import zipfile
from collections import deque

import pytest

pytest.importorskip("PySide6.QtWebEngineWidgets")

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtGui import QImage, QColor  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication, QCheckBox, QComboBox, QDialog, QFileDialog, QLineEdit, QListWidget, QMessageBox, QPlainTextEdit,
    QSpinBox, QTextBrowser,
)

from pyshared.security.trust import TrustStore  # noqa: E402

from pyreport.app.controller import recovery_manager  # noqa: E402
from pyreport.app.settings import AppSettings  # noqa: E402
from pyreport.gui.main_window import MainWindow  # noqa: E402

from test_gui import app  # noqa: E402
from ui import LEFT, Driver, Key, Mod  # noqa: E402

import sheetgen  # noqa: E402


class Files:
    """Answers the operating system's file pickers (QFileDialog's static functions)."""

    def __init__(self, monkeypatch):
        self.open: deque = deque()
        self.save: deque = deque()
        self.asked = []

        def get_open(parent=None, caption="", *a, **k):
            self.asked.append(("open", caption))
            return (self.open.popleft() if self.open else "", "")

        def get_open_many(parent=None, caption="", *a, **k):
            self.asked.append(("open many", caption))
            return ([self.open.popleft()] if self.open else [], "")

        def get_save(parent=None, caption="", *a, **k):
            self.asked.append(("save", caption))
            return (self.save.popleft() if self.save else "", "")

        monkeypatch.setattr(QFileDialog, "getOpenFileName", staticmethod(get_open))
        monkeypatch.setattr(QFileDialog, "getOpenFileNames", staticmethod(get_open_many))
        monkeypatch.setattr(QFileDialog, "getSaveFileName", staticmethod(get_save))


def new_window(tmp_path, check_recovery=False, rec=None):
    s = AppSettings(str(tmp_path / "settings.json"))
    s.set("python_executable", sys.executable)
    w = MainWindow(s, rec or recovery_manager(str(tmp_path / "recovery")), check_recovery=check_recovery,
                   trust=TrustStore(str(tmp_path / "trust.json"), id_key="document_id"),
                   profiles=str(tmp_path / "profiles"))
    w.resize(1280, 900)
    w.show()
    return w


@pytest.fixture
def ui(tmp_path, monkeypatch):
    app()
    w = new_window(tmp_path)
    d = Driver(w)
    d.files = Files(monkeypatch)
    d.tmp = tmp_path
    d.wait(lambda: w.editor.is_ready, 60, "the editor")
    yield d
    try:
        d.raise_errors()
    finally:
        # closing a changed document asks: the user discards
        if w.isVisible():
            if w.ctl.dirty or w.sheets.editing:
                for _ in range(2):
                    d.on_dialog(lambda dlg: d.press(dlg, "Discard") if isinstance(dlg, QMessageBox) and
                                d.button(dlg, "Discard") else d.press(dlg, "Yes"))
            w.close()
            d.pump(0.2)
        d.close()


def blocks(d):
    return [b["type"] for b in d.win.ctl.document.doc.get("content") or []]


def start_typing(d):
    """Click at the end of the document, where a new line is typed."""
    d.click(".ProseMirror > *:last-child", dx=0.98, dy=0.5)


def trust_when_asked(d):
    d.on_dialog(lambda dlg: d.press(dlg, "Yes"), "Run code")


# ----------------------------------------------------------------- writing

def test_write_format_save_and_reopen(ui):
    d = ui
    start_typing(d)
    d.type("# Amplifier test")                      # Markdown shortcut: a heading
    d.key(Key.Key_Return)
    d.type("The amplifier was tested at ")
    d.shortcut("Ctrl+B")
    d.type("room temperature")
    d.shortcut("Ctrl+B")
    d.type(" with *nominal* supply.")               # *...* becomes italic as typed
    d.key(Key.Key_Return)
    d.type("- first point\nsecond point\n")         # a bullet list, Enter twice leaves it
    d.key(Key.Key_Return)
    d.type("1. step one\nstep two\n")
    d.key(Key.Key_Return)
    d.type("Some `inline code` and a typo")
    d.wait(lambda: "a typo" in d.win.ctl.markdown(), what="the edits to reach the document")
    md = d.win.ctl.markdown()
    assert "# Amplifier test" in md and "**room temperature**" in md and "*nominal*" in md
    assert "- first point\n- second point" in md and "1. step one\n2. step two" in md and "`inline code`" in md
    assert d.win.windowTitle().startswith("Untitled report*")

    # undo and redo with the keyboard
    d.pump(0.6)
    d.type(" oops")
    d.wait(lambda: "oops" in d.text())
    d.shortcut("Ctrl+Z")
    d.wait(lambda: "oops" not in d.text(), what="undo")
    d.shortcut("Ctrl+Y")
    d.wait(lambda: "oops" in d.text(), what="redo")

    # the Markdown source view
    d.shortcut("Ctrl+Shift+M")
    d.wait(lambda: d.win.source_dock.isVisible())
    d.wait(lambda: "**room temperature**" in d.win.source.text.toPlainText(), what="the source view")
    d.menu("View", "Source (Markdown)")
    d.wait(lambda: not d.win.source_dock.isVisible())

    # save, start a new document, open the saved one again
    path = str(d.tmp / "amp.pyreport")
    d.files.save.append(path)
    d.click(".ProseMirror h1")
    d.shortcut("Ctrl+S")
    d.wait(lambda: os.path.isfile(path) and not d.win.ctl.dirty, what="the save")
    assert d.win.windowTitle().startswith("amp")
    d.shortcut("Ctrl+N")
    d.wait(lambda: "Amplifier" not in d.text(), what="a new document")
    d.files.open.append(path)
    d.menu("File", "Open")
    d.wait(lambda: "Amplifier test" in d.text(), what="the saved document to open")
    assert "**room temperature**" in d.win.ctl.markdown()
    assert d.win.settings.get("recent_files")[0] == path


# ----------------------------------------------------------------- code

def test_code_fields_outputs_and_stale_marks(ui):
    d = ui
    start_typing(d)
    d.type("Results")
    d.key(Key.Key_Return)
    d.type("/code")                                # the slash menu
    d.wait(lambda: d.js("!!document.querySelector('.pr-menu')"), what="the slash menu")
    d.key(Key.Key_Return)
    d.wait(lambda: "codeBlock" in blocks(d), what="a code block")
    d.type("gain = 19.634\nprint('measured', gain)\ngain * 2")
    trust_when_asked(d)
    d.shortcut("Ctrl+Return")                      # run the block
    d.wait(lambda: "39.268" in d.js("document.querySelector('.pr-output').innerText"), 60, "the output")
    assert "measured 19.634" in d.js("document.querySelector('.pr-output').innerText")
    assert "[1]" in d.js("document.querySelector('.pr-count').innerText")

    # a text line below the code, with a field showing a Python value
    d.shortcut("Alt+Return")
    d.type("The gain is ")
    d.shortcut("Ctrl+Shift+F")
    d.wait(lambda: d.js("document.activeElement && document.activeElement.classList.contains('pr-edit')"),
           what="the field box")
    d.type("gain:.1f")
    d.key(Key.Key_Return)
    d.type(" dB.")
    d.wait(lambda: "{=gain:.1f}" in d.win.ctl.markdown(), what="the field in the document")
    d.shortcut("F9")                               # update fields
    d.wait(lambda: "The gain is 19.6 dB." in d.text(), 30, "the field value")

    # editing the code marks its output stale; Run all (F5) runs it again
    d.click(".cm-line", index=0, dx=0.99)
    d.key(Key.Key_End)
    d.type("*10")
    d.wait(lambda: d.js("!!document.querySelector('.pr-stale')"), what="the stale mark")
    d.shortcut("F5")
    d.wait(lambda: "392.68" in d.js("document.querySelector('.pr-output').innerText"), 60, "the new output")
    d.wait(lambda: not d.js("!!document.querySelector('.pr-stale')"), what="fresh output")
    d.shortcut("F9")
    d.wait(lambda: "The gain is 196.3 dB." in d.text(), 30, "the updated field")


# ----------------------------------------------------------------- structure

def test_headings_equation_label_cross_reference_toc_and_problems(ui):
    d = ui
    start_typing(d)
    d.type("# Theory")
    d.key(Key.Key_Return)
    d.type("/equation")
    d.wait(lambda: d.js("!!document.querySelector('.pr-menu')"))
    d.key(Key.Key_Return)
    d.wait(lambda: "mathBlock" in blocks(d), what="an equation")
    # give the equation a label (Ctrl+L asks for it)
    d.click(".pr-math")
    d.on_dialog(lambda dlg: (d.fill(d.find(dlg, QLineEdit), "eq:energy"), d.press(dlg, "OK")), "Label")
    d.shortcut("Ctrl+L")
    d.wait(lambda: "{#eq:energy}" in d.win.ctl.markdown(), what="the label")
    # a cross-reference from the @ menu
    d.shortcut("Alt+Return")
    d.type("Energy follows from @energ")
    d.wait(lambda: d.js("!!document.querySelector('.pr-menu')"), what="the @ menu")
    d.key(Key.Key_Return)
    d.type(".")
    d.wait(lambda: "@eq:energy" in d.win.ctl.markdown(), what="the cross-reference")
    d.wait(lambda: "(1)" in d.text(), what="the equation number in the text")
    # a second chapter and a table of contents from the slash menu
    d.key(Key.Key_Return)
    d.type("# Results")
    d.key(Key.Key_Return)
    d.type("/contents")                           # the menu filters until a space
    d.wait(lambda: d.js("!!document.querySelector('.pr-menu')"))
    d.key(Key.Key_Return)
    d.wait(lambda: "toc" in blocks(d), what="the table of contents")
    d.wait(lambda: "Theory" in d.js("Array.from(document.querySelectorAll('.pr-toc-entry')).map(e => e.innerText).join(' ')"), what="the contents")
    assert "[TOC]" in d.win.ctl.markdown()
    # removing the equation's label breaks the reference: it turns red and Problems lists it
    d.click(".pr-math")
    d.on_dialog(lambda dlg: (d.fill(d.find(dlg, QLineEdit), ""), d.press(dlg, "OK")), "Label")
    d.shortcut("Ctrl+L")
    d.wait(lambda: "{#eq:energy}" not in d.win.ctl.markdown(), what="the label to go")
    d.show_dock(d.win.structure.problems_dock, "View", "Problems")
    problems = d.win.structure.problems.list
    d.wait(lambda: any("eq:energy" in problems.item(k).text() for k in range(problems.count())),
           what="the broken reference in Problems")


# ----------------------------------------------------------------- pictures

def test_paste_annotate_caption_and_sketch(ui):
    d = ui
    start_typing(d)
    d.type("Setup:")
    img = QImage(320, 200, QImage.Format.Format_RGB32)
    img.fill(QColor("#88aadd"))
    QApplication.clipboard().setImage(img)
    d.shortcut("Ctrl+V")                           # paste a screenshot
    d.wait(lambda: "figure" in blocks(d), what="the pasted picture")
    d.wait(lambda: d.js("(document.querySelector('.pr-figure img') || {}).naturalWidth") == 320, what="the picture")

    def annotate(dlg):
        canvas = dlg.canvas
        a, b = QPoint(40, 40), QPoint(200, 120)    # draw an arrow with the mouse
        QTest.mousePress(canvas, LEFT, Mod.NoModifier, a)
        for k in range(1, 9):
            QTest.mouseMove(canvas, QPoint(a.x() + (b.x() - a.x()) * k // 8, a.y() + (b.y() - a.y()) * k // 8))
        QTest.mouseRelease(canvas, LEFT, Mod.NoModifier, b)
        assert len(canvas.layer["shapes"]) == 1
        d.press(dlg, "OK")

    d.on_dialog(annotate, "Annotate")
    d.click(".pr-figure img", double=True)
    d.wait(lambda: d.win.ctl.bundle.annotations, what="the annotation to be stored")
    aid = next(iter(d.win.ctl.bundle.annotations))
    assert d.win.ctl.bundle.annotations[aid]["shapes"][0]["type"] == "arrow"
    # a caption typed under the picture numbers it
    d.click(".pr-figure .pr-figure-content")
    d.type("The test setup.")
    d.wait(lambda: "Figure 1" in d.js("getComputedStyle(document.querySelector('.pr-figure'))"
                                      ".getPropertyValue('--pr-prefix')"), what="the figure number")

    def sketch(dlg):
        canvas = dlg.canvas
        QTest.mousePress(canvas, LEFT, Mod.NoModifier, QPoint(50, 50))
        for k in range(1, 12):
            QTest.mouseMove(canvas, QPoint(50 + 15 * k, 50 + (k % 3) * 10))
        QTest.mouseRelease(canvas, LEFT, Mod.NoModifier, QPoint(215, 60))
        d.press(dlg, "OK")

    d.on_dialog(sketch, "Sketch")
    d.menu("Insert", "Sketch")
    d.wait(lambda: blocks(d).count("figure") == 2, what="the sketch")
    assert any(a.kind == "sketch" for a in (d.win.ctl.bundle.assets.get(i) for i in d.win.ctl.bundle.assets.ids()))


# ----------------------------------------------------------------- measurement tables

def verdicts(d):
    return d.js("Array.from(document.querySelectorAll('td.pr-verdict')).map(t => t.dataset.verdict || '').join(',')")


def test_measurement_table_verdicts_and_protocol_mode(ui):
    d = ui
    start_typing(d)

    def new_table(dlg):
        d.tick(dlg.checks["nom"], False)
        d.spin(dlg.rows, 2)
        d.press(dlg, "OK")

    d.on_dialog(new_table, "measurement table")
    d.menu("Insert", "Measurement table")
    d.wait(lambda: "measurementTable" in blocks(d), what="the measurement table")
    # fill the body rows with the keyboard: Tab moves to the next cell
    d.click(".pr-measurementTable tr:nth-child(2) td", 0)
    for text in ("Gain", "dB", "18", "22", "19.6"):
        d.type(text)
        d.key(Key.Key_Tab)
    d.key(Key.Key_Tab)                             # the computed Result column
    for text in ("Noise figure", "dB", "", "3", "3.4"):
        d.type(text)
        d.key(Key.Key_Tab)
    d.wait(lambda: verdicts(d) == "PASS,FAIL", what="PASS and FAIL")
    d.wait(lambda: "1 of 2 pass, 1 fail" in d.js("document.querySelector('.pr-measure-head').innerText"))

    def settings(dlg):
        d.choose(dlg.mode, "Protocol")
        d.fill(dlg.signoff["tested_by"], "A. Tester")
        d.press(dlg, "OK")

    d.on_dialog(settings, "Measurement table")
    d.click(".pr-measure-head", double=True)
    d.wait(lambda: "mode=protocol" in d.win.ctl.markdown(), what="protocol mode")
    d.wait(lambda: "Tested by: A. Tester" in d.js("document.querySelector('.pr-signoff').innerText"))
    # in protocol mode the limits cannot be changed, measured values can
    before = d.win.ctl.markdown()
    d.click(".pr-measurementTable tr:nth-child(2) td", 2)   # Min of the first row
    d.type("99")
    d.pump(0.6)
    assert d.win.ctl.markdown() == before
    d.click(".pr-measurementTable tr:nth-child(3) td", 4, dx=0.9)   # Measured of the second row
    d.key(Key.Key_End)
    d.key(Key.Key_Backspace, times=3)
    d.type("2.9")
    d.wait(lambda: "2 of 2 pass" in d.js("document.querySelector('.pr-measure-head').innerText"), what="all pass")


# ----------------------------------------------------------------- data files and sheet figures

def test_data_file_code_and_sheet_figure(ui):
    d = ui
    csv = d.tmp / "sweep.csv"
    csv.write_text("f;gain\n1;19,5\n2;20,25\n", encoding="utf-8")
    start_typing(d)
    d.files.open.append(str(csv))
    d.on_dialog(lambda dlg: d.press(dlg, "Store in the document"), "Import")
    d.on_dialog(lambda dlg: d.press(dlg, "Code that reads it"), "Data file stored")
    d.menu("Insert", "Data file")
    d.wait(lambda: "codeBlock" in blocks(d), what="the code that reads the file")
    assert "sweep = data('sweep.csv')" in d.win.ctl.markdown()
    trust_when_asked(d)
    d.click(".pr-run")                             # the code block's run button
    d.wait(lambda: "20.25" in d.js("(document.querySelector('.pr-output') || {}).innerText || ''"), 60, "the table")

    xlsx = d.tmp / "lab.xlsx"
    xlsx.write_bytes(sheetgen.xlsx_bytes(chart=False))
    d.files.open.append(str(xlsx))

    def figure(dlg):
        d.choose(dlg.sheet, "Raw data")
        d.fill(dlg.range, "A1:B30")
        d.fill(dlg.caption, "Raw sweep data")
        d.fill(dlg.label, "tbl:raw")
        d.wait(lambda: "0.1" in dlg.preview.toPlainText(), what="the preview")
        d.press(dlg, "OK")

    d.on_dialog(figure, "sheet figure")
    d.menu("Insert", "Sheet figure")
    d.wait(lambda: "sheetFigure" in blocks(d), what="the sheet figure")
    assert "range=\"'Raw data'!A1:B30\"" in d.win.ctl.markdown()
    d.wait(lambda: d.js("document.querySelectorAll('.pr-sheet-frame td').length") > 30, what="the sheet")
    # drag inside the frame to pan
    top = d.js("document.querySelector('.pr-sheet-frame').scrollTop")
    d.drag(".pr-sheet-frame", 0, -150)
    d.wait(lambda: d.js("document.querySelector('.pr-sheet-frame').scrollTop") > top, what="panning")
    # Edit workbook opens it outside (PySheet/Excel); here the launch is recorded instead
    launched = []
    d.win.sheets.launcher = lambda path, ext: launched.append(path)
    d.click(".pr-sheet-edit")
    d.wait(lambda: launched, what="the workbook to open")
    assert launched[0].endswith("lab.xlsx") and os.path.isfile(launched[0])


# ----------------------------------------------------------------- export

def test_export_with_the_sample_template(ui):
    d = ui
    start_typing(d)
    d.type("# Summary")
    d.key(Key.Key_Return)
    d.type("All requirements are met.")
    d.wait(lambda: "requirements" in d.win.ctl.markdown())
    # the template needs a title and a document number: the Properties dock
    d.show_dock(d.win.structure.properties_dock, "View", "Properties")
    props = d.win.structure.properties
    for key, value in (("title", "Amplifier summary"), ("docno", "TR-0042")):
        d.fill(props.edits[key], value)
        QTest.keyClick(props.edits[key], Key.Key_Tab)
    d.wait(lambda: d.win.ctl.document.meta.get("docno") == "TR-0042", what="the properties")
    d.click(".ProseMirror h1")
    base = str(d.tmp / "out" / "summary")
    d.on_dialog(lambda dlg: d.press(dlg, "Yes"), "Export")                 # no profiles yet: create one
    d.on_dialog(lambda dlg: (d.press(dlg, "Create the sample template"), d.press(dlg, "Close")), "Template profiles")

    def export(dlg):
        d.tick(dlg.docx, True)
        if dlg.pdf.isEnabled():
            d.tick(dlg.pdf, False)
        d.fill(dlg.path, base)
        d.press(dlg, "Export")

    d.on_dialog(export, "Export")
    d.on_dialog(lambda dlg: d.press(dlg, "Close"), "Export finished")     # the export log
    d.shortcut("Ctrl+Shift+E")
    d.wait(lambda: os.path.isfile(base + ".docx"), 60, "the DOCX")
    xml = zipfile.ZipFile(base + ".docx").read("word/document.xml").decode("utf-8")
    assert "All requirements are met." in xml and "Summary" in xml and "Amplifier summary" in xml
    d.wait(lambda: not d.win.export.busy)


# ----------------------------------------------------------------- help

def test_user_guide_and_self_test(ui):
    d = ui
    d.shortcut("F1")
    guide = d.wait(lambda: getattr(d.win, "_guide", None) is not None and d.win._guide.isVisible() and d.win._guide,
                   what="the user guide")
    pages = guide.pages
    assert pages.count() >= 5
    first = guide.view.toPlainText()
    item = pages.item(2)
    QTest.mouseClick(pages.viewport(), LEFT, Mod.NoModifier, pages.visualItemRect(item).center())
    d.wait(lambda: guide.view.toPlainText() != first and guide.view.toPlainText().strip(), what="another page")
    guide.close()

    report = []

    def results(dlg):
        report.append(dlg.report.toPlainText())
        d.press(dlg, "Close")

    d.on_dialog(results, "Self-test")
    d.menu("Help", "Run self-test")
    d.wait(lambda: report, 120, "the self-test")
    assert "RESULT: OK" in report[0], report[0]


# ----------------------------------------------------------------- closing and recovery

def test_close_asks_and_recovery_restores(ui, tmp_path):
    d = ui
    start_typing(d)
    d.type("# Unsaved notes")
    d.wait(lambda: d.win.ctl.dirty and "Unsaved notes" in d.win.ctl.markdown())
    d.on_dialog(lambda dlg: d.press(dlg, "Cancel"), "PyReport")       # "Save changes?" -> Cancel keeps it open
    d.win.close()
    d.pump(0.3)
    assert d.win.isVisible()
    # a snapshot from a session that ended unexpectedly is offered in the next window
    rec = d.win.recovery
    job = d.win.ctl.recovery_job(rec)
    job["info"]["pid"] = 999_999_999
    job["info"]["session"] = "crashed"
    rec.write_snapshot(job)
    other = new_window(tmp_path, check_recovery=True, rec=recovery_manager(str(tmp_path / "recovery")))
    d2 = Driver(other)
    try:
        d2.on_dialog(lambda dlg: d2.press(dlg, "Yes"), "Recover")
        d2.wait(lambda: "Unsaved notes" in other.ctl.markdown(), 30, "the restored work")
        assert other.ctl.dirty
        d2.on_dialog(lambda dlg: d2.press(dlg, "Discard"), "PyReport")
        other.close()
        d2.pump(0.2)
        d2.raise_errors()
    finally:
        d2.close()
