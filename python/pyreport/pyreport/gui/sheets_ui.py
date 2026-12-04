"""Sheet figures in the window (SPEC §9): insert, choose the range, edit the workbook outside.

* The editor shows each figure from a render made here (``app/workbooks.py``),
  sent again whenever a figure's attributes or a workbook change.
* Excel charts are drawn by Excel in a helper process, in the background; the
  pictures are kept with the bundle's renders.
* *Edit workbook* writes the embedded copy to a work folder and opens it in
  PySheet or Excel.  A file watcher copies every save back into the document.
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import threading
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple

from PySide6.QtCore import QFileSystemWatcher, QObject, QTimer, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
    QPushButton, QRadioButton, QTextBrowser, QVBoxLayout,
)

from pyreport import sheets as SH
from pyreport.app import workbooks as W
from pyreport.app.logs import log
from pyreport.model import schema as S
from pyreport.model.attrs import is_label

WORKBOOK_FILTER = "Workbooks (*.pysheet *.xlsx);;PySheet workbooks (*.pysheet);;Excel workbooks (*.xlsx)"
MAX_WORKBOOK = 200 * 1024 * 1024
PREVIEW_CSS = """
table.pr-sheet-grid { border-collapse: collapse; font-family: Calibri, 'Segoe UI', Arial; font-size: 9pt; }
table.pr-sheet-grid td { border: 1px solid #e3e3e3; padding: 1px 4px; white-space: nowrap; }
table.pr-sheet-grid th { background: #f3f3f3; color: #777; font-weight: normal; padding: 1px 4px; }
.pr-placeholder { color: #777; }
"""


class SheetFigureDialog(QDialog):
    """Choose a figure's sheet and range (or chart), table or picture; caption and label when inserting."""

    def __init__(self, ui: "SheetsUI", wid: str, attrs: Optional[Dict[str, Any]] = None, parent=None):
        super().__init__(parent)
        self.ui = ui
        self.wid = wid
        self.new = attrs is None
        attrs = dict(attrs or {})
        self.setWindowTitle("Insert sheet figure" if self.new else "Sheet figure")
        self.resize(720, 560)
        lay = QVBoxLayout(self)

        top = QHBoxLayout()
        self.book_label = QLabel()
        top.addWidget(self.book_label, 1)
        self.replace_btn = QPushButton("Replace workbook…")
        self.replace_btn.clicked.connect(self._replace)
        top.addWidget(self.replace_btn)
        self.edit_btn = QPushButton("Edit workbook")
        self.edit_btn.setToolTip("Open it in PySheet or Excel; saving there updates the document")
        self.edit_btn.clicked.connect(lambda: self.ui.edit_workbook(self.wid))
        top.addWidget(self.edit_btn)
        lay.addLayout(top)

        form = QFormLayout()
        self.sheet = QComboBox()
        form.addRow("Sheet:", self.sheet)
        what = QHBoxLayout()
        self.cells_btn = QRadioButton("Cells")
        self.chart_btn = QRadioButton("Chart")
        self.cells_btn.setChecked(True)
        what.addWidget(self.cells_btn)
        what.addWidget(self.chart_btn)
        what.addStretch(1)
        form.addRow("Show:", what)
        rng = QHBoxLayout()
        self.range = QLineEdit()
        self.range.setPlaceholderText("A1:F30 (empty: the print area, else everything used)")
        rng.addWidget(self.range, 1)
        self.whole = QPushButton("Whole sheet")
        self.whole.clicked.connect(self._whole_sheet)
        rng.addWidget(self.whole)
        form.addRow("Range:", rng)
        self.chart = QComboBox()
        form.addRow("Chart:", self.chart)
        self.as_ = QComboBox()
        self.as_.addItem("Table (a Word table in the export)", "table")
        self.as_.addItem("Picture", "image")
        form.addRow("Export as:", self.as_)
        self.caption = QLineEdit()
        self.label = QLineEdit()
        self.label.setPlaceholderText("tbl:name or fig:name (optional)")
        if self.new:
            form.addRow("Caption:", self.caption)
            form.addRow("Label:", self.label)
        lay.addLayout(form)
        self.preview = QTextBrowser()
        self.preview.document().setDefaultStyleSheet(PREVIEW_CSS)
        lay.addWidget(self.preview, 1)
        self.warn = QLabel()
        self.warn.setWordWrap(True)
        self.warn.setStyleSheet("color: #b45309")
        lay.addWidget(self.warn)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        self.ok_button = buttons.button(QDialogButtonBox.StandardButton.Ok)

        self.book: Optional[SH.Book] = None
        sheet_name, address = SH.split_sheet(attrs.get("range") or "") if attrs.get("range") else (None, "")
        self._load(sheet_name, address, (attrs.get("extra") or {}).get("chart"))
        self.as_.setCurrentIndex(1 if attrs.get("as") == "image" else 0)
        self.sheet.currentIndexChanged.connect(self._sheet_changed)
        self.cells_btn.toggled.connect(self._update)
        self.range.textChanged.connect(self._update)
        self.chart.currentIndexChanged.connect(self._update)
        self.as_.currentIndexChanged.connect(self._update)
        ui.workbookChanged.connect(self._workbook_changed)
        self._update()

    # ------------------------------------------------------------ state
    def _load(self, sheet_name: Optional[str], address: str, chart: Optional[str]) -> None:
        w = self.ui.bundle.workbooks.get(self.wid)
        self.book_label.setText("<b>%s</b>" % (w.name if w else "(missing workbook)"))
        try:
            self.book = self.ui.cache.get(self.ui.bundle, self.wid)
        except SH.SheetError as exc:
            self.book = None
            self.warn.setText(str(exc))
            self.ok_button.setEnabled(False)
            return
        self.sheet.blockSignals(True)
        self.sheet.clear()
        for s in self.book.sheets:
            self.sheet.addItem(s.name)
        if sheet_name:
            k = self.sheet.findText(sheet_name)
            if k >= 0:
                self.sheet.setCurrentIndex(k)
        self.sheet.blockSignals(False)
        self.range.setText(address or "")
        self._fill_charts(chart)
        if chart:
            self.chart_btn.setChecked(True)

    def _current_sheet(self) -> Optional[SH.Sheet]:
        if self.book is None or self.sheet.currentIndex() < 0:
            return None
        return self.book.sheets[self.sheet.currentIndex()]

    def _fill_charts(self, select: Optional[str] = None) -> None:
        self.chart.blockSignals(True)
        self.chart.clear()
        s = self._current_sheet()
        for ch in (s.charts if s else []):
            self.chart.addItem("%s (at %s)" % (ch.title or "Chart " + ch.key, SH.cell_name(*ch.anchor)), ch.key)
            if select and ch.key.upper() == str(select).upper():
                self.chart.setCurrentIndex(self.chart.count() - 1)
        self.chart.blockSignals(False)
        self.chart_btn.setEnabled(self.chart.count() > 0)
        if not self.chart.count():
            self.cells_btn.setChecked(True)

    def _sheet_changed(self) -> None:
        self.range.blockSignals(True)
        self.range.clear()
        self.range.blockSignals(False)
        self._fill_charts()
        self._update()

    def _whole_sheet(self) -> None:
        s = self._current_sheet()
        reg = s.used_region() if s else None
        self.range.setText(SH.region_name(reg) if reg else "")

    def _workbook_changed(self, wid: str) -> None:
        if wid == self.wid:
            s = self._current_sheet()
            self._load(s.name if s else None, self.range.text(), self.chart_choice())
            self._update()

    def _replace(self) -> None:
        got = self.ui.choose_workbook(self)
        if got is None:
            return
        name, data = got
        self.wid = self.ui.bundle.add_workbook(data, name)
        self.ui.win.ctl.dirty_extra = True
        s = self._current_sheet()
        self._load(s.name if s else None, self.range.text(), None)
        self._update()

    def chart_choice(self) -> Optional[str]:
        if self.chart_btn.isChecked() and self.chart.currentIndex() >= 0:
            return self.chart.currentData()
        return None

    def address(self) -> Optional[str]:
        s = self._current_sheet()
        if s is None:
            return None
        rng = self.range.text().strip().replace("$", "").upper()
        if self.chart_choice() is None and rng:
            return "%s!%s" % (SH.quote_sheet(s.name), rng)
        if self.book is not None and len(self.book.sheets) > 1 or self.chart_choice():
            return SH.quote_sheet(s.name)
        return None

    def _update(self) -> None:
        cells = not self.chart_btn.isChecked()
        self.range.setEnabled(cells)
        self.whole.setEnabled(cells)
        self.chart.setEnabled(not cells)
        self.as_.setEnabled(cells)
        if not cells:
            self.as_.setCurrentIndex(1)
        if self.book is None:
            return
        problems: List[str] = []
        try:
            r = SH.render_html(self.book, self.address(), self.chart_choice())
            body = r["html"]
            problems.extend(r["warnings"])
            if cells:
                _, region = SH.resolve(self.book, self.address())
                if region is not None and self.as_.currentData() == "table":
                    n = (region[2] - region[0] + 1) * (region[3] - region[1] + 1)
                    if n > SH.TABLE_CELL_LIMIT:
                        problems.append("%d cells: too many for a Word table, the export uses a picture" % n)
            self.ok_button.setEnabled(True)
        except SH.SheetError as exc:
            body = "<p class='pr-placeholder'>%s</p>" % str(exc).replace("<", "&lt;")
            self.ok_button.setEnabled(False)
        self.preview.setHtml(body)
        label = self.label.text().strip()
        if self.new and label and not is_label(label):
            problems.append("%r is not a label (like tbl:budget or fig:costs)" % label)
        self.warn.setText("\n".join(problems))

    def _accept(self) -> None:
        label = self.label.text().strip()
        if self.new and label and not is_label(label):
            QMessageBox.warning(self, "Sheet figure", "%r is not a label (like tbl:budget or fig:costs)." % label)
            return
        self.accept()

    def result_attrs(self) -> Dict[str, Any]:
        """The figure's attributes (``id`` only when inserting)."""
        chart = self.chart_choice()
        extra = {"chart": chart} if chart else {}
        attrs: Dict[str, Any] = {"src": "workbook:" + self.wid, "range": self.address(),
                                 "as": "image" if chart else self.as_.currentData(), "extra": extra}
        if self.new:
            attrs["id"] = self.label.text().strip() or None
        return attrs


@dataclass
class EditSession:
    wid: str
    path: str
    folder: str
    last: bytes


class SheetsUI(QObject):
    chartsReady = Signal(str, bytes, object, str)   # workbook id, content, {key: png}, error
    workbookChanged = Signal(str)                   # a workbook's content changed (edited outside)

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.cache = W.BookCache()
        self._signature = None
        self._charts_pending: set = set()
        self.editing: Dict[str, EditSession] = {}
        self.watcher = QFileSystemWatcher(self)
        self.watcher.fileChanged.connect(self._file_changed)
        self.watcher.directoryChanged.connect(self._dir_changed)
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(700)
        self._debounce.timeout.connect(self._pull_all)
        self.launcher: Callable[[str, str], None] = self._launch
        self.excel_charts = None  # tests replace: (bytes) -> {key: png}
        self.chartsReady.connect(self._charts_done)
        win.editor.blockEdit.connect(self.edit_block)
        win.editor.loaded.connect(lambda: self.refresh(force=True))
        menu = win.insert_menu
        before = next((a for a in menu.actions() if a.text().startswith("&Table")), None)
        a = QAction("S&heet figure…", win)
        a.setToolTip("A range or chart of a PySheet or Excel workbook")
        a.triggered.connect(self.insert_dialog)
        menu.insertAction(before, a)
        self.insert_action = a

    @property
    def bundle(self):
        return self.win.ctl.bundle

    # ------------------------------------------------------------ renders
    def refresh(self, force: bool = False) -> None:
        sig = W.signature(self.bundle)
        if sig == self._signature and not force:
            return
        self._signature = sig
        renders = W.renders(self.bundle, self.cache)
        self.win.editor.set_sheet_renders(renders, replace=True)
        for n in W.sheet_figures(self.bundle.document):
            wid, _, _ = SH.figure_spec(S.attrs_of(n))
            self.ensure_charts(wid)

    def document_replaced(self) -> None:
        self.stop_editing()
        self.cache.clear()
        self._signature = None

    def kernel_workbooks(self) -> Dict[str, Dict[str, Any]]:
        return W.kernel_workbooks(self.bundle, self.cache)

    # ------------------------------------------------------------ Excel charts
    def ensure_charts(self, wid: str) -> None:
        w = self.bundle.workbooks.get(wid)
        if w is None or w.ext != "xlsx" or W.has_chart_images(self.bundle, wid):
            return
        key = wid + ":" + W.content_hash(w.data)
        if key in self._charts_pending or not SH.xlsx_has_charts(w.data):
            return
        export = self.excel_charts
        if export is None:
            from pyreport.export import excel_charts

            if not excel_charts.excel_available():
                return
            export = excel_charts.export_in_helper
        self._charts_pending.add(key)
        data = w.data

        def work():
            try:
                pictures, error = export(data), ""
            except Exception as exc:  # ExcelError, COM errors: shown as a placeholder
                pictures, error = {}, str(exc)
            self.chartsReady.emit(wid, data, pictures, error)

        threading.Thread(target=work, name="excel-charts", daemon=True).start()

    def _charts_done(self, wid: str, data: bytes, pictures: Dict[str, bytes], error: str) -> None:
        self._charts_pending.discard(wid + ":" + W.content_hash(data))
        if error:
            log.warning("Excel could not draw the charts of %s: %s", wid, error)
            self.win.statusBar().showMessage("Excel could not draw the charts: %s" % error, 8000)
        if W.store_chart_images(self.bundle, wid, data, pictures):
            self.refresh(force=True)
            self.workbookChanged.emit(wid)

    # ------------------------------------------------------------ inserting
    def choose_workbook(self, parent=None) -> Optional[Tuple[str, bytes]]:
        path, _ = QFileDialog.getOpenFileName(parent or self.win, "Insert sheet figure", "", WORKBOOK_FILTER)
        if not path:
            return None
        try:
            if os.path.getsize(path) > MAX_WORKBOOK:
                raise OSError("the file is larger than %d MB" % (MAX_WORKBOOK // 2 ** 20))
            with open(path, "rb") as fh:
                return os.path.basename(path), fh.read()
        except OSError as exc:
            QMessageBox.warning(self.win, "Insert sheet figure", "Could not read %s:\n%s" % (path, exc))
            return None

    def insert_dialog(self) -> None:
        got = self.choose_workbook()
        if got is not None:
            self.insert_bytes(*got)

    def insert_bytes(self, name: str, data: bytes) -> None:
        try:
            wid = self.bundle.add_workbook(data, name)
        except Exception as exc:  # BundleError: not a workbook PyReport embeds
            QMessageBox.warning(self.win, "Insert sheet figure", str(exc))
            return
        self.win.ctl.dirty_extra = True
        self.win._update_title()
        self.ensure_charts(wid)
        dlg = SheetFigureDialog(self, wid, None, self.win)
        if self.win._exec_dialog(dlg) != QDialog.DialogCode.Accepted:
            return
        attrs = {**S.attrs_of({"type": "sheetFigure"}), **dlg.result_attrs()}
        caption = {"type": "caption"}
        if dlg.caption.text().strip():
            caption["content"] = [S.text(dlg.caption.text().strip())]
        self.win.editor.insert({"type": "sheetFigure", "attrs": attrs, "content": [caption]})

    def edit_block(self, msg: Dict[str, Any]) -> None:
        if msg.get("kind") != "sheetFigure":
            return
        attrs = msg.get("attrs") or {}
        wid, _, _ = SH.figure_spec(attrs)
        if wid not in self.bundle.workbooks:
            QMessageBox.information(self.win, "Sheet figure", "The workbook of this figure is not stored in the document.")
            return
        dlg = SheetFigureDialog(self, wid, attrs, self.win)
        if self.win._exec_dialog(dlg) != QDialog.DialogCode.Accepted:
            return
        self.win.editor.command("setAttrsAt", pos=int(msg["pos"]), type="sheetFigure", attrs=dlg.result_attrs())

    def request(self, what: str) -> bool:
        """Editor requests for sheet figures; False if *what* is not one."""
        if what == "sheet":
            self.insert_dialog()
            return True
        if what.startswith("sheet_edit:"):
            bid = what[len("sheet_edit:"):]
            for n in W.sheet_figures(self.bundle.document):
                if S.attrs_of(n).get("id") == bid:
                    self.edit_workbook(SH.figure_spec(S.attrs_of(n))[0])
                    break
            return True
        return False

    # ------------------------------------------------------------ editing outside
    def edit_workbook(self, wid: str) -> None:
        w = self.bundle.workbooks.get(wid)
        if w is None:
            return
        session = self.editing.get(wid)
        if session is None or not os.path.isfile(session.path):
            folder = tempfile.mkdtemp(prefix="pyreport-edit-")
            name = w.name if w.name.lower().endswith("." + w.ext) else (w.name or "workbook") + "." + w.ext
            name = "".join(c if c not in '<>:"/\\|?*' else "_" for c in name)
            path = os.path.join(folder, name)
            with open(path, "wb") as fh:
                fh.write(w.data)
            session = EditSession(wid, path, folder, w.data)
            self.editing[wid] = session
            self.watcher.addPath(path)
            self.watcher.addPath(folder)  # Excel saves by replacing the file
        try:
            self.launcher(session.path, w.ext)
        except OSError as exc:
            QMessageBox.warning(self.win, "Edit workbook", "Could not open %s:\n%s" % (os.path.basename(session.path), exc))
            return
        app = "PySheet" if w.ext == "pysheet" else "Excel"
        self.win.statusBar().showMessage(
            "Editing %s in %s: each save there updates the document" % (w.name, app), 10000)

    def _launch(self, path: str, ext: str) -> None:
        from PySide6.QtCore import QProcess

        if ext == "pysheet":
            exe = self.win.settings.get("pysheet_executable")
            if not exe:
                here = os.path.dirname(sys.executable)
                for cand in (os.path.join(here, "PySheet.exe"), os.path.join(here, "..", "PySheet", "PySheet.exe")):
                    if os.path.isfile(cand):
                        exe = cand
                        break
            if exe:
                ok = QProcess.startDetached(exe, [path])
            elif getattr(sys, "frozen", False):  # the portable build has no Python to run PySheet with
                raise OSError("PySheet.exe was not found: set its path in the settings (pysheet_executable)")
            else:
                ok = QProcess.startDetached(sys.executable, ["-m", "pysheet", path])
            ok = ok[0] if isinstance(ok, tuple) else ok
            if not ok:
                raise OSError("PySheet could not be started (set its path in the settings: pysheet_executable)")
            return
        if sys.platform == "win32":
            os.startfile(path)  # Excel, or whatever opens .xlsx
        else:
            ok = QProcess.startDetached("xdg-open", [path])
            if not (ok[0] if isinstance(ok, tuple) else ok):
                raise OSError("no program opens .xlsx files")

    def _file_changed(self, path: str) -> None:
        if os.path.exists(path) and path not in self.watcher.files():
            self.watcher.addPath(path)  # replaced files drop out of the watch list
        self._debounce.start()

    def _dir_changed(self, folder: str) -> None:
        for s in self.editing.values():
            if s.folder == folder and os.path.exists(s.path) and s.path not in self.watcher.files():
                self.watcher.addPath(s.path)
        self._debounce.start()

    def _pull_all(self) -> None:
        for wid in list(self.editing):
            self.pull(wid)

    def pull(self, wid: str) -> bool:
        """Copy a save made outside back into the document (True if it changed)."""
        s = self.editing.get(wid)
        w = self.bundle.workbooks.get(wid)
        if s is None or w is None:
            return False
        try:
            with open(s.path, "rb") as fh:
                data = fh.read()
        except OSError:
            return False  # being written; the next change event retries
        if not data or data == s.last:
            return False
        try:
            SH.load_book(data, w.ext)
        except SH.SheetError as exc:
            log.info("workbook %s not taken yet: %s", wid, exc)  # half-written: wait for the next event
            self._debounce.start(1500)
            return False
        s.last = data
        if data == w.data:
            return False
        w.data = data
        W.drop_renders(self.bundle, wid)
        self.win.ctl.dirty_extra = True
        self.win._update_title()
        self.refresh(force=True)
        self.workbookChanged.emit(wid)
        self.win.statusBar().showMessage("Updated %s from the saved workbook" % w.name, 6000)
        return True

    def stop_editing(self) -> None:
        for s in self.editing.values():
            for p in (s.path, s.folder):
                if p in self.watcher.files() or p in self.watcher.directories():
                    self.watcher.removePath(p)
            shutil.rmtree(s.folder, ignore_errors=True)
        self.editing.clear()

    def confirm_close(self) -> bool:
        """Closing the report while workbooks are open outside: ask first."""
        if not self.editing:
            return True
        self._pull_all()
        names = ", ".join(self.bundle.workbooks[w].name for w in self.editing if w in self.bundle.workbooks)
        r = QMessageBox.question(
            self.win, "PyReport",
            "%s may still be open in PySheet or Excel. Changes saved there after closing the report are not "
            "copied into it.\n\nClose the report anyway?" % names,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Cancel)
        return r == QMessageBox.StandardButton.Yes
