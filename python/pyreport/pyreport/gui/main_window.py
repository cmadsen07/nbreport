"""The PyReport main window."""

from __future__ import annotations

import mimetypes
import os
from typing import Optional

from PySide6.QtCore import QByteArray, Qt, QTimer
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (
    QApplication, QDockWidget, QFileDialog, QMainWindow, QMessageBox,
)

from pyreport import __version__
from pyreport.app.controller import BundleError, DocumentController, recovery_manager
from pyreport.app.logs import log
from pyreport.app.settings import AppSettings
from pyreport.model import schema as S
from pyreport.model.markdown_in import MarkdownError
from pyreport.model.markdown_out import SerializeError

from .docks import OutlineDock, SourceDock
from .editor_view import EditorView
from .kernel_ui import KernelUI
from .export_ui import ExportUI
from .measure_ui import MeasureUI
from .pictures_ui import PicturesUI
from .sheets_ui import SheetsUI
from .structure_ui import StructureUI

FILE_FILTER = "PyReport documents (*.pyreport)"
PICTURE_FILTER = "Pictures (*.png *.jpg *.jpeg *.gif *.bmp *.webp *.svg)"
MAX_PICTURE = 50 * 1024 * 1024


class MainWindow(QMainWindow):
    def __init__(self, settings: Optional[AppSettings] = None, recovery=None, check_recovery: bool = True,
                 trust=None, profiles: Optional[str] = None):
        super().__init__()
        self.settings = settings or AppSettings()
        self.recovery = recovery or recovery_manager()
        self.ctl = DocumentController()
        self._saving = False
        self._save_then = None  # callable to run after the running save (close, open, new)

        self.editor = EditorView(self._asset)
        self.setCentralWidget(self.editor)
        self.editor.changed.connect(self._on_editor_changed)
        self.editor.pasteImage.connect(self._on_paste_image)
        self.editor.requested.connect(self._on_editor_request)
        self.editor.jsError.connect(lambda e: self.statusBar().showMessage("Editor error (see the log)", 6000))

        self.outline = OutlineDock()
        self.outline.activated.connect(self.editor.scroll_to)
        self.outline_dock = self._dock("Outline", self.outline, Qt.DockWidgetArea.LeftDockWidgetArea, "outline")
        self.source = SourceDock()
        self.source.applyRequested.connect(self.apply_source)
        self.source_dock = self._dock("Source", self.source, Qt.DockWidgetArea.RightDockWidgetArea, "source")
        self.source_dock.hide()
        self.source_dock.visibilityChanged.connect(lambda v: v and self._refresh_source())

        self._build_menus()
        self.kernel = KernelUI(self, trust)
        self.structure = StructureUI(self)
        self.export = ExportUI(self, profiles)
        self.pictures = PicturesUI(self)
        self.measure = MeasureUI(self)
        self.sheets = SheetsUI(self)
        self.resize(1200, 800)
        geo = self.settings.get("window_geometry")
        if geo:
            self.restoreGeometry(QByteArray.fromBase64(geo.encode("ascii")))
        state = self.settings.get("window_state")
        if state:
            self.restoreState(QByteArray.fromBase64(state.encode("ascii")))
        self.source_dock.hide()

        self._autosave = QTimer(self)
        self._autosave.timeout.connect(self._write_recovery)
        minutes = self.settings.get("autosave_minutes") or 0
        if minutes:
            self._autosave.start(int(minutes * 60_000))
        self._save_poll = QTimer(self)
        self._save_poll.setInterval(50)
        self._save_poll.timeout.connect(self._poll_save)

        self._show_controller()
        if check_recovery:
            QTimer.singleShot(0, self._offer_recovery)

    # ------------------------------------------------------------ setup
    def _dock(self, title, widget, area, name) -> QDockWidget:
        dock = QDockWidget(title, self)
        dock.setObjectName(name)
        dock.setWidget(widget)
        self.addDockWidget(area, dock)
        return dock

    def _action(self, menu, text, slot, shortcut=None, tip=None) -> QAction:
        a = QAction(text, self)
        if shortcut:
            a.setShortcut(QKeySequence(shortcut))
        if tip:
            a.setStatusTip(tip)
        a.triggered.connect(slot)
        menu.addAction(a)
        return a

    def _build_menus(self) -> None:
        mb = self.menuBar()
        f = mb.addMenu("&File")
        self.file_menu = f
        self._action(f, "&New", self.new_document, QKeySequence.StandardKey.New)
        self._action(f, "&Open\u2026", self.open_dialog, QKeySequence.StandardKey.Open)
        self.recent_menu = f.addMenu("Open &recent")
        self.recent_menu.aboutToShow.connect(self._fill_recent)
        f.addSeparator()
        self._action(f, "&Save", self.save, QKeySequence.StandardKey.Save)
        self._action(f, "Save &as\u2026", self.save_as, QKeySequence.StandardKey.SaveAs)
        f.addSeparator()
        self._action(f, "E&xit", self.close, QKeySequence.StandardKey.Quit)

        e = mb.addMenu("&Edit")
        # Ctrl+Z / Ctrl+Y etc. are handled by the editor itself; these entries are for the mouse
        self._action(e, "&Undo\tCtrl+Z", lambda: self.editor.command("undo"))
        self._action(e, "&Redo\tCtrl+Y", lambda: self.editor.command("redo"))
        e.addSeparator()
        self._action(e, "Select &all\tCtrl+A", lambda: self.editor.command("selectAll"))

        ins = mb.addMenu("&Insert")
        self.insert_menu = ins
        self._action(ins, "&Picture\u2026", self.insert_picture_dialog)
        self._action(ins, "&Table", lambda: self.editor.command("table"))
        self._action(ins, "&Equation", lambda: self.editor.insert({"type": "mathBlock", "attrs": {"latex": "E = mc^2"}}))
        self._action(ins, "&Code block", lambda: self.editor.command("codeBlock"))
        self._action(ins, "&Field (Python value)…", lambda: self.editor.command("insertField"), "Ctrl+Shift+F")
        self._action(ins, "&Divider", lambda: self.editor.command("horizontalRule"))
        ins.addSeparator()
        self._action(ins, "Text line &below	Alt+Enter", lambda: self.editor.command("addLineBelow"))
        self._action(ins, "Text line &above	Alt+Shift+Enter", lambda: self.editor.command("addLineAbove"))
        ins.addSeparator()
        self._action(ins, "Page &break", lambda: self.editor.insert({"type": "pageBreak"}))
        self._action(ins, "Table of &contents", lambda: self.editor.insert({"type": "toc"}))
        self._action(ins, "&Bibliography", lambda: self.editor.insert({"type": "bibliography"}))

        fm = mb.addMenu("F&ormat")
        self.format_menu = fm
        self._action(fm, "&Bold\tCtrl+B", lambda: self.editor.command("bold"))
        self._action(fm, "&Italic\tCtrl+I", lambda: self.editor.command("italic"))
        self._action(fm, "&Underline\tCtrl+U", lambda: self.editor.command("underline"))
        self._action(fm, "&Strikethrough", lambda: self.editor.command("strike"))
        self._action(fm, "Inline &code\tCtrl+E", lambda: self.editor.command("code"))
        fm.addSeparator()
        self._action(fm, "&Text", lambda: self.editor.command("paragraph"))
        for level in (1, 2, 3):
            self._action(fm, "Heading &%d" % level, lambda checked=False, l=level: self.editor.command("heading", level=l))
        fm.addSeparator()
        self._action(fm, "Bullet &list", lambda: self.editor.command("bulletList"))
        self._action(fm, "&Numbered list", lambda: self.editor.command("orderedList"))
        self._action(fm, "Tas&k list", lambda: self.editor.command("taskList"))
        self._action(fm, "&Quote", lambda: self.editor.command("blockquote"))
        tm = fm.addMenu("T&able")
        self._action(tm, "Add row below", lambda: self.editor.command("addRowAfter"))
        self._action(tm, "Add column right", lambda: self.editor.command("addColumnAfter"))
        self._action(tm, "Delete row", lambda: self.editor.command("deleteRow"))
        self._action(tm, "Delete column", lambda: self.editor.command("deleteColumn"))
        self._action(tm, "Delete table", lambda: self.editor.command("deleteTable"))

        v = mb.addMenu("&View")
        self.view_menu = v
        v.addAction(self.outline_dock.toggleViewAction())
        src = self.source_dock.toggleViewAction()
        src.setText("&Source (Markdown)")
        src.setShortcut(QKeySequence("Ctrl+Shift+M"))
        v.addAction(src)

        h = mb.addMenu("&Help")
        self._action(h, "&User guide", lambda: self.user_guide(), QKeySequence.StandardKey.HelpContents)
        self._action(h, "Run &self-test", lambda: self.self_test(),
                     tip="Check that this installation works: editor, Python, export, sheets")
        h.addSeparator()
        self._action(h, "&About PyReport", self.about)
        self.help_menu = h

    # ------------------------------------------------------------ document <-> view
    def _asset(self, aid: str):
        """Pictures for the editor: annotated ones as they are shown."""
        if hasattr(self, "pictures"):
            return self.pictures.picture(aid)
        return self.ctl.asset(aid)

    def _show_controller(self) -> None:
        self.editor.set_document(self.ctl.editor_doc())
        self.outline.update_from(self.ctl.document.doc)
        if self.source_dock.isVisible():
            self._refresh_source(force=True)
        self._update_title()
        for w in self.ctl.warnings:
            self.statusBar().showMessage(w, 8000)

    def _update_title(self) -> None:
        state = " (saving\u2026)" if self._saving else ""
        self.setWindowTitle("%s%s%s \u2013 PyReport" % (self.ctl.title, "*" if self.ctl.dirty else "", state))
        self.setWindowModified(self.ctl.dirty)

    def _on_editor_changed(self, editor_json: dict) -> None:
        try:
            warnings = self.ctl.update_from_editor(editor_json)
        except S.SchemaError as exc:
            log.error("the editor produced an invalid document: %s", exc)
            self.statusBar().showMessage("Could not take the last edit: %s" % exc, 8000)
            return
        for w in warnings:
            log.info("document: %s", w)
        self.outline.update_from(self.ctl.document.doc)
        if self.source_dock.isVisible():
            self._refresh_source()
        if hasattr(self, "kernel"):
            self.kernel.document_changed()
        if hasattr(self, "structure"):
            self.structure.refresh()
        if hasattr(self, "sheets"):
            self.sheets.refresh()
        self._update_title()

    def _document_meta_changed(self) -> None:
        """The Properties dock changed the front matter."""
        if self.source_dock.isVisible():
            self._refresh_source()
        self._update_title()

    def sync(self, then) -> None:
        """Run *then()* once the controller has the editor's latest content."""
        if not self.editor.is_ready:
            then()
            return

        def got(j):
            self._on_editor_changed(j)
            then()

        self.editor.fetch(got)

    def _refresh_source(self, force: bool = False) -> None:
        try:
            self.source.show_source(self.ctl.markdown(), force=force)
        except (S.SchemaError, SerializeError) as exc:
            self.source.show_error(str(exc))

    def apply_source(self, text: str) -> None:
        try:
            warnings = self.ctl.set_markdown(text)
        except (MarkdownError, S.SchemaError) as exc:
            self.source.show_error(str(exc))
            return
        self.editor.replace_document(self.ctl.editor_doc())
        self.outline.update_from(self.ctl.document.doc)
        self.kernel.document_changed()
        self.structure.reload_properties()
        self.structure.refresh()
        self.sheets.refresh()
        self.source.show_source(self.ctl.markdown(), force=True)
        if warnings:
            self.source.show_error("applied with warnings: " + "; ".join(warnings))
        self._update_title()

    # ------------------------------------------------------------ pictures
    def _on_paste_image(self, mime: str, name: str, data: bytes) -> None:
        self.insert_picture(data, name, mime)

    def _on_editor_request(self, what: str) -> None:
        if self.sheets.request(what):
            return
        if what == "picture":
            self.insert_picture_dialog()
        elif what == "grid":
            self.pictures.insert_grid()
        elif what == "sketch":
            self.pictures.insert_sketch()
        elif what == "label":
            self.structure.label_dialog()
        elif what.startswith("goto:") and what[5:].isdigit():
            self.editor.scroll_to(int(what[5:]))

    def insert_picture_dialog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Insert picture", "", PICTURE_FILTER)
        if not path:
            return
        try:
            if os.path.getsize(path) > MAX_PICTURE:
                raise OSError("the file is larger than %d MB" % (MAX_PICTURE // 2 ** 20))
            with open(path, "rb") as fh:
                data = fh.read()
        except OSError as exc:
            QMessageBox.warning(self, "Insert picture", "Could not read %s:\n%s" % (path, exc))
            return
        self.insert_picture(data, os.path.basename(path), mimetypes.guess_type(path)[0] or "image/png")

    def insert_picture(self, data: bytes, name: str, mime: str) -> None:
        if len(data) > MAX_PICTURE:
            self.statusBar().showMessage("Picture too large", 6000)
            return
        node = self.ctl.add_picture(data, name, mime)
        self.editor.insert(node)
        self._update_title()

    # ------------------------------------------------------------ files
    def _confirm_discard(self) -> bool:
        if hasattr(self, "sheets") and not self.sheets.confirm_close():
            return False
        if not self.ctl.dirty:
            return True
        r = QMessageBox.question(self, "PyReport", "Save changes to %s?" % self.ctl.title,
                                 QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard
                                 | QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Save)
        if r == QMessageBox.StandardButton.Cancel:
            return False
        if r == QMessageBox.StandardButton.Save:
            return self.save(wait=True)
        return True

    def _replace_controller(self, ctl: DocumentController) -> None:
        self.ctl.wait_for_save()
        self.recovery.discard(self.ctl.document.id)
        self.ctl = ctl
        self.kernel.document_replaced()
        self.structure.document_replaced()
        self.sheets.document_replaced()
        self._show_controller()

    def new_document(self) -> None:
        self.sync(lambda: self._confirm_discard() and self._replace_controller(DocumentController()))

    def open_dialog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Open report", "", FILE_FILTER)
        if path:
            self.open_path(path)

    def open_path(self, path: str) -> bool:
        def go():
            if not self._confirm_discard():
                return
            try:
                ctl = DocumentController.open(path)
            except (BundleError, OSError) as exc:
                QMessageBox.critical(self, "Open report", "Could not open %s:\n%s" % (path, exc))
                return
            self._replace_controller(ctl)
            self.settings.add_recent(path)
            if ctl.warnings:
                QMessageBox.warning(self, "Open report", "Opened with warnings:\n\n" + "\n".join(ctl.warnings))

        self.sync(go)
        return True

    def _fill_recent(self) -> None:
        self.recent_menu.clear()
        for p in self.settings.get("recent_files") or []:
            a = self.recent_menu.addAction(p)
            a.triggered.connect(lambda checked=False, path=p: self.open_path(path))
        if not self.recent_menu.actions():
            self.recent_menu.addAction("(none)").setEnabled(False)

    def save(self, wait: bool = False) -> bool:
        if not self.ctl.path:
            return self.save_as(wait=wait)
        return self._save_to(self.ctl.path, wait)

    def save_as(self, wait: bool = False) -> bool:
        start = self.ctl.path or os.path.join(os.path.expanduser("~"), "Report.pyreport")
        path, _ = QFileDialog.getSaveFileName(self, "Save report", start, FILE_FILTER)
        if not path:
            return False
        if not path.lower().endswith(".pyreport"):
            path += ".pyreport"
        return self._save_to(path, wait)

    def _save_to(self, path: str, wait: bool) -> bool:
        """Snapshot and write in the background; with *wait*, block until written and return success."""
        result = {"ok": False}

        def go():
            if self._saving:
                self.ctl.wait_for_save()
                self._poll_save()
            try:
                self.ctl.start_save(path, bool(self.settings.get("keep_backup_on_save")))
            except (BundleError, S.SchemaError, SerializeError) as exc:
                QMessageBox.critical(self, "Save report", "The document cannot be saved:\n%s" % exc)
                return
            self._saving = True
            self._update_title()
            if wait:
                self.ctl.wait_for_save()
                result["ok"] = self._poll_save()
            else:
                self._save_poll.start()

        if wait:
            # wait for the editor's content synchronously
            from PySide6.QtCore import QEventLoop

            loop = QEventLoop()
            done = {"v": False}

            def then():
                go()
                done["v"] = True
                loop.quit()

            self.sync(then)
            if not done["v"]:
                QTimer.singleShot(10_000, loop.quit)
                loop.exec()
            return result["ok"]
        self.sync(go)
        return True

    def _poll_save(self) -> bool:
        job = self.ctl.save_job
        if job is None:
            self._save_poll.stop()
            return True
        if not job.done.is_set():
            return False
        self._save_poll.stop()
        self._saving = False
        try:
            self.ctl.finish_save(job)
        except BaseException as exc:  # write errors: disk full, permissions, network share
            log.error("save failed: %s", exc)
            QMessageBox.critical(self, "Save report", "Could not save %s:\n%s" % (job.path, exc))
            self._update_title()
            return False
        self.settings.add_recent(job.path)
        self.kernel.after_save()
        self.recovery.discard(self.ctl.document.id)
        self.statusBar().showMessage("Saved %s" % job.path, 4000)
        self._update_title()
        return True

    # ------------------------------------------------------------ recovery
    def _write_recovery(self) -> None:
        if not self.ctl.dirty or self._saving:
            return
        try:
            self.recovery.write_snapshot(self.ctl.recovery_job(self.recovery))
        except Exception as exc:  # recovery must never interrupt work
            log.warning("recovery snapshot failed: %s", exc)

    def _offer_recovery(self) -> None:
        try:
            entries = self.recovery.orphans()
        except OSError:
            return
        for entry in entries:
            r = QMessageBox.question(
                self, "Recover unsaved work",
                "PyReport found unsaved work from a session that ended unexpectedly:\n\n%s\n\nRestore it?" % entry.title,
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No | QMessageBox.StandardButton.Discard)
            if r == QMessageBox.StandardButton.Yes:
                try:
                    ctl = DocumentController.from_recovery(entry)
                except BundleError as exc:
                    QMessageBox.warning(self, "Recover", "The snapshot could not be read:\n%s" % exc)
                    continue
                self.recovery.delete(entry)
                self._replace_controller(ctl)
                return
            if r == QMessageBox.StandardButton.Discard:
                self.recovery.delete(entry)

    # ------------------------------------------------------------ misc
    def _exec_dialog(self, dlg) -> int:
        return dlg.exec()

    def user_guide(self, page: str = "index.md") -> None:
        from .help_ui import GuideDialog

        dlg = getattr(self, "_guide", None)
        if dlg is None:
            dlg = self._guide = GuideDialog(self)
        dlg.open_page(page)
        dlg.show()
        dlg.raise_()

    def self_test(self) -> None:
        from .help_ui import run_self_test_dialog

        run_self_test_dialog(self)

    def about(self) -> None:
        QMessageBox.about(self, "About PyReport",
                          "PyReport %s\n\nFormatted text, Python code, measurements and spreadsheets in one "
                          "document. Works offline." % __version__)

    def closeEvent(self, event) -> None:  # noqa: N802
        ok = {"v": None}

        def decide():
            ok["v"] = self._confirm_discard()

        if self.editor.is_ready:
            from PySide6.QtCore import QEventLoop

            loop = QEventLoop()
            self.editor.fetch(lambda j: (self._on_editor_changed(j), decide(), loop.quit()))
            QTimer.singleShot(5000, loop.quit)
            if ok["v"] is None:
                loop.exec()
        if ok["v"] is None:
            decide()
        if not ok["v"]:
            event.ignore()
            return
        self.ctl.wait_for_save()
        self._poll_save()
        self.sheets.stop_editing()
        self.kernel.client.shutdown()
        self.recovery.discard_all_own()
        self.settings.data["window_geometry"] = bytes(self.saveGeometry().toBase64()).decode("ascii")
        self.settings.data["window_state"] = bytes(self.saveState().toBase64()).decode("ascii")
        try:
            self.settings.save()
        except OSError:
            pass
        event.accept()
