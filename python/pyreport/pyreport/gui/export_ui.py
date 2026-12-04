"""Export from the window: the Export dialog, template profiles, the export log."""

from __future__ import annotations

import os
import shutil
import tempfile
import threading
from typing import List, Optional

from PySide6.QtCore import QObject, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QDesktopServices, QKeySequence
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QListWidget, QMessageBox, QPlainTextEdit, QPushButton, QTableWidget, QTableWidgetItem, QTabWidget,
    QVBoxLayout, QWidget,
)

from pyreport.app.logs import log as applog
from pyreport.export.docx_writer import ExportError, ExportLog, export_docx
from pyreport.export.profile import (
    KNOWN_FIELDS, Profile, ProfileError, inspect_template, list_profiles, profiles_dir, suggest_profile,
)
from pyreport.export.word_pdf import WordError, convert_in_helper, word_available

FIELD_NAMES = list(KNOWN_FIELDS)


# ----------------------------------------------------------------------- profile editor

class ProfileDialog(QDialog):
    """Edit a template profile: what goes where in the template."""

    def __init__(self, profile: Profile, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Template profile")
        self.resize(760, 620)
        self.profile = profile
        try:
            self.info = inspect_template(profile.template_path())
        except Exception as exc:
            self.info = None
            QMessageBox.warning(self, "Template profile", "The template could not be read:\n%s" % exc)
        controls = [""] + sorted({c["tag"] for c in (self.info.controls if self.info else []) if c["tag"]})
        styles = [""] + (self.info.paragraph_styles if self.info else [])
        tstyles = [""] + (self.info.table_styles if self.info else [])
        tabs = QTabWidget()

        # general
        g = QWidget()
        gf = QFormLayout(g)
        self.name = QLineEdit(profile.name)
        self.template = QLineEdit(profile.template)
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._browse)
        row = QHBoxLayout()
        row.addWidget(self.template, 1)
        row.addWidget(browse)
        self.body = QComboBox()
        self.body.setEditable(True)
        self.body.addItems(["(end of the document)"] + ["control: " + c for c in controls if c] +
                           ["bookmark: " + b for b in (self.info.bookmarks if self.info else [])])
        cur = profile.body.get("content_control_tag") or profile.body.get("bookmark")
        if cur:
            self.body.setCurrentText(("control: " if "content_control_tag" in profile.body else "bookmark: ") + cur)
        self.revtable = QComboBox()
        self.revtable.addItems(controls)
        if profile.revision_table and profile.revision_table.get("table_tag"):
            self.revtable.setCurrentText(profile.revision_table["table_tag"])
        self.code_default = QComboBox()
        self.code_default.addItems(["output", "code+output", "code", "none"])
        self.code_default.setCurrentText(profile.code_default)
        self.table_caption = QComboBox()
        self.table_caption.addItems(["above", "below"])
        self.table_caption.setCurrentText(profile.table_caption)
        self.bib_heading = QLineEdit(profile.bibliography_heading or "")
        self.csl = QLineEdit(profile.csl or "")
        gf.addRow("Name:", self.name)
        gf.addRow("Template:", row)
        gf.addRow("Report body goes at:", self.body)
        gf.addRow("Revision history table (control):", self.revtable)
        gf.addRow("Code blocks show (default):", self.code_default)
        gf.addRow("Table captions:", self.table_caption)
        gf.addRow("Bibliography heading:", self.bib_heading)
        gf.addRow("CSL style file (optional):", self.csl)
        tabs.addTab(g, "General")

        # fields
        f = QWidget()
        fl = QVBoxLayout(f)
        fl.addWidget(QLabel("Front matter (View ▸ Properties) → template content controls and document properties:"))
        self.fields = QTableWidget(len(FIELD_NAMES), 4)
        self.fields.setHorizontalHeaderLabels(["Property", "Content control", "Document property", "Required"])
        self.fields.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.fields.verticalHeader().hide()
        self._field_widgets = []
        for r, name in enumerate(FIELD_NAMES):
            spec = profile.fields.get(name, {})
            self.fields.setItem(r, 0, QTableWidgetItem(name))
            cc = QComboBox()
            cc.addItems(controls)
            cc.setCurrentText(spec.get("content_control_tag", ""))
            dp = QComboBox()
            dp.setEditable(True)
            dp.addItems(["", "title", "subject", "author", "keywords", "category", "comments"] +
                        (self.info.custom_properties if self.info else []))
            dp.setCurrentText(spec.get("document_property", ""))
            req = QCheckBox()
            req.setChecked(bool(spec.get("required")))
            self.fields.setCellWidget(r, 1, cc)
            self.fields.setCellWidget(r, 2, dp)
            self.fields.setCellWidget(r, 3, req)
            self._field_widgets.append((name, cc, dp, req))
        fl.addWidget(self.fields)
        tabs.addTab(f, "Properties")

        # styles and numbering
        s = QWidget()
        sf = QFormLayout(s)
        self.style_boxes = {}
        for role, label in (("body", "Body text"), ("caption", "Captions"), ("code", "Code"), ("quote", "Quotes"),
                            ("bibliography", "Bibliography"), ("list_paragraph", "List items")):
            box = QComboBox()
            box.setEditable(True)
            box.addItems(styles)
            box.setCurrentText(profile.styles.get(role, ""))
            self.style_boxes[role] = box
            sf.addRow(label + ":", box)
        self.heading_boxes = []
        for level in range(1, 4):
            box = QComboBox()
            box.setEditable(True)
            box.addItems(styles)
            names = profile.styles.get("heading") or []
            box.setCurrentText(names[level - 1] if level - 1 < len(names) else "Heading %d" % level)
            self.heading_boxes.append(box)
            sf.addRow("Heading %d:" % level, box)
        self.table_style = QComboBox()
        self.table_style.setEditable(True)
        self.table_style.addItems(tstyles)
        self.table_style.setCurrentText(profile.styles.get("table", ""))
        sf.addRow("Tables:", self.table_style)
        self.formats = {}
        for kind, label in (("fig", "Figure numbers"), ("tbl", "Table numbers"), ("eq", "Equation numbers"),
                            ("code", "Listing numbers")):
            e = QLineEdit(str(profile.numbering.get(kind, "")))
            e.setToolTip("{n} is the number, {chapter} the chapter number")
            self.formats[kind] = e
            sf.addRow(label + ":", e)
        self.chapters = QCheckBox("Number per chapter (Figure 2.3)")
        self.chapters.setChecked(bool(profile.numbering.get("chapters")))
        sf.addRow("", self.chapters)
        tabs.addTab(s, "Styles and numbering")

        # what the template contains
        i = QPlainTextEdit()
        i.setReadOnly(True)
        if self.info:
            lines = ["Content controls:"] + ["  %-16s %-20s %-8s %s" % (c["tag"] or "-", c["title"] or "-", c["where"], c["text"])
                                             for c in self.info.controls]
            lines += ["", "Bookmarks: " + (", ".join(self.info.bookmarks) or "none"),
                      "", "Paragraph styles: " + ", ".join(self.info.paragraph_styles),
                      "", "Table styles: " + ", ".join(self.info.table_styles),
                      "", "Custom document properties: " + (", ".join(self.info.custom_properties) or "none")]
            i.setPlainText("\n".join(lines))
        tabs.addTab(i, "Template contents")

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(tabs)
        lay.addWidget(buttons)

    def _browse(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Word template", self.template.text(),
                                              "Word templates (*.dotx *.docx *.dotm)")
        if path:
            self.template.setText(path)

    def _accept(self) -> None:
        p = self.profile
        p.name = self.name.text().strip() or p.name
        p.template = self.template.text().strip()
        body = self.body.currentText()
        p.body = ({"content_control_tag": body[9:]} if body.startswith("control: ")
                  else {"bookmark": body[10:]} if body.startswith("bookmark: ") else {})
        tag = self.revtable.currentText()
        p.revision_table = {"table_tag": tag, "columns": ["rev", "date", "text"]} if tag else None
        p.code_default = self.code_default.currentText()
        p.table_caption = self.table_caption.currentText()
        p.bibliography_heading = self.bib_heading.text().strip() or None
        p.csl = self.csl.text().strip() or None
        p.fields = {}
        for name, cc, dp, req in self._field_widgets:
            spec = {}
            if cc.currentText():
                spec["content_control_tag"] = cc.currentText()
            if dp.currentText().strip():
                spec["document_property"] = dp.currentText().strip()
            if spec and req.isChecked():
                spec["required"] = True
            if spec:
                p.fields[name] = spec
        for role, box in self.style_boxes.items():
            if box.currentText().strip():
                p.styles[role] = box.currentText().strip()
        p.styles["heading"] = [b.currentText().strip() or "Heading %d" % (k + 1) for k, b in enumerate(self.heading_boxes)]
        if self.table_style.currentText().strip():
            p.styles["table"] = self.table_style.currentText().strip()
        for kind, e in self.formats.items():
            if e.text().strip():
                p.numbering[kind] = e.text().strip()
        p.numbering["chapters"] = self.chapters.isChecked()
        self.accept()


class ProfilesDialog(QDialog):
    """Manage template profiles."""

    def __init__(self, win, parent=None):
        super().__init__(parent or win)
        self.win = win
        self.setWindowTitle("Template profiles")
        self.resize(560, 360)
        self.list = QListWidget()
        new = QPushButton("New from a template…")
        new.clicked.connect(self.new)
        sample = QPushButton("Create the sample template")
        sample.clicked.connect(self.sample)
        edit = QPushButton("Edit…")
        edit.clicked.connect(self.edit)
        delete = QPushButton("Delete")
        delete.clicked.connect(self.delete)
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        side = QVBoxLayout()
        for b in (new, sample, edit, delete):
            side.addWidget(b)
        side.addStretch(1)
        side.addWidget(close)
        row = QHBoxLayout(self)
        row.addWidget(self.list, 1)
        row.addLayout(side)
        self.refresh()

    def profiles(self) -> List[Profile]:
        return list_profiles(self.win.export.profiles_dir)

    def refresh(self) -> None:
        self.list.clear()
        for p in self.profiles():
            self.list.addItem("%s   (%s)" % (p.name, p.template))

    def _current(self) -> Optional[Profile]:
        r = self.list.currentRow()
        ps = self.profiles()
        return ps[r] if 0 <= r < len(ps) else None

    def new(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Word template", "", "Word templates (*.dotx *.docx *.dotm)")
        if not path:
            return
        name = os.path.splitext(os.path.basename(path))[0]
        try:
            p = suggest_profile(path, name)
        except Exception as exc:
            QMessageBox.warning(self, "Template profiles", "The template could not be read:\n%s" % exc)
            return
        p.path = os.path.join(self.win.export.profiles_dir, _safe(name) + ".json")
        dlg = ProfileDialog(p, self)
        if self.win._exec_dialog(dlg) == QDialog.DialogCode.Accepted:
            p.save()
            self.refresh()

    def sample(self) -> None:
        from pyreport.export.sample_template import build_sample_template

        d = self.win.export.profiles_dir
        p = build_sample_template(os.path.join(d, "Sample report.dotx"))
        p.template = "Sample report.dotx"
        p.save(os.path.join(d, "sample-report.json"))
        self.refresh()

    def edit(self) -> None:
        p = self._current()
        if p is None:
            return
        dlg = ProfileDialog(p, self)
        if self.win._exec_dialog(dlg) == QDialog.DialogCode.Accepted:
            p.save()
            self.refresh()

    def delete(self) -> None:
        p = self._current()
        if p is not None and p.path and QMessageBox.question(self, "Template profiles", "Delete the profile %s?" % p.name) \
                == QMessageBox.StandardButton.Yes:
            os.remove(p.path)
            self.refresh()


def _safe(name: str) -> str:
    return "".join(c if c.isalnum() or c in "-_." else "-" for c in name).strip("-") or "profile"


# ----------------------------------------------------------------------- export dialog and log

class ExportDialog(QDialog):
    def __init__(self, win, profiles: List[Profile], current: Optional[str], base: str, word: bool):
        super().__init__(win)
        self.setWindowTitle("Export")
        self.profile = QComboBox()
        for p in profiles:
            self.profile.addItem(p.name)
        if current:
            self.profile.setCurrentText(current)
        manage = QPushButton("Profiles…")
        manage.clicked.connect(lambda: (win.export.manage_profiles(), self._reload(win)))
        self.docx = QCheckBox("Word document (.docx)")
        self.docx.setChecked(True)
        self.pdf = QCheckBox("PDF (made by Word)")
        self.pdf.setChecked(word)
        self.pdf.setEnabled(word)
        if not word:
            self.pdf.setToolTip("Word is not installed")
        self.path = QLineEdit(base)
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._browse)
        self.run_first = QCheckBox("Run all code from a fresh session first")
        self.open_after = QCheckBox("Open when done")
        self.open_after.setChecked(True)
        f = QFormLayout(self)
        row = QHBoxLayout()
        row.addWidget(self.profile, 1)
        row.addWidget(manage)
        f.addRow("Template profile:", row)
        f.addRow("", self.docx)
        f.addRow("", self.pdf)
        prow = QHBoxLayout()
        prow.addWidget(self.path, 1)
        prow.addWidget(browse)
        f.addRow("File (without extension):", prow)
        f.addRow("", self.run_first)
        f.addRow("", self.open_after)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Export")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        f.addRow(buttons)

    def _reload(self, win) -> None:
        cur = self.profile.currentText()
        self.profile.clear()
        for p in list_profiles(win.export.profiles_dir):
            self.profile.addItem(p.name)
        self.profile.setCurrentText(cur)

    def _browse(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Export to", self.path.text(), "Word document (*.docx)")
        if path:
            self.path.setText(os.path.splitext(path)[0])


class LogDialog(QDialog):
    def __init__(self, log: ExportLog, title: str, question: Optional[str] = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(640, 360)
        text = QPlainTextEdit()
        text.setReadOnly(True)
        icons = {"error": "✖", "warning": "⚠", "info": "ℹ"}
        text.setPlainText("\n".join("%s  %s" % (icons[lv], m) for lv, m in log.entries) or "No problems.")
        lay = QVBoxLayout(self)
        if question:
            lay.addWidget(QLabel(question))
        lay.addWidget(text)
        if question:
            buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Yes | QDialogButtonBox.StandardButton.No)
            buttons.button(QDialogButtonBox.StandardButton.Yes).setText("Export anyway")
            buttons.button(QDialogButtonBox.StandardButton.No).setText("Cancel")
        else:
            buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
            buttons.rejected.connect(self.accept)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)


class ExportUI(QObject):
    finished = Signal(object)   # {"log", "outputs", "error"}

    def __init__(self, win, directory: Optional[str] = None):
        super().__init__(win)
        self.win = win
        self.profiles_dir = directory or profiles_dir()
        os.makedirs(self.profiles_dir, exist_ok=True)
        self.busy = False
        self.last_result = None
        self.confirm = lambda log: win._exec_dialog(LogDialog(log, "Export", "The export found problems:", win)) \
            == QDialog.DialogCode.Accepted
        self.show_log = lambda log, title: win._exec_dialog(LogDialog(log, title, None, win))
        self.finished.connect(self._done)
        a = QAction("&Export…", win)
        a.setShortcut(QKeySequence("Ctrl+Shift+E"))
        a.triggered.connect(lambda: win.sync(self.export_dialog))
        b = QAction("&Template profiles…", win)
        b.triggered.connect(self.manage_profiles)
        before = win.file_menu.actions()[-2]  # the separator above Exit
        win.file_menu.insertAction(before, a)
        win.file_menu.insertAction(before, b)
        win.file_menu.insertSeparator(a)

    def manage_profiles(self) -> None:
        self.win._exec_dialog(ProfilesDialog(self.win))

    def default_base(self) -> str:
        ctl = self.win.ctl
        if ctl.path:
            return os.path.splitext(ctl.path)[0]
        return os.path.join(os.path.expanduser("~"), "Documents", ctl.document.meta.get("title") or "Report")

    def export_dialog(self) -> None:
        profiles = list_profiles(self.profiles_dir)
        if not profiles:
            r = QMessageBox.question(self.win, "Export", "There are no template profiles yet. Create one from your "
                                                         "Word template now?")
            if r == QMessageBox.StandardButton.Yes:
                self.manage_profiles()
            profiles = list_profiles(self.profiles_dir)
            if not profiles:
                return
        dlg = ExportDialog(self.win, profiles, self.win.ctl.bundle.settings.get("template_profile"), self.default_base(),
                           word_available())
        if self.win._exec_dialog(dlg) != QDialog.DialogCode.Accepted:
            return
        name = dlg.profile.currentText()
        profile = next((p for p in list_profiles(self.profiles_dir) if p.name == name), None)
        if profile is None:
            return
        if self.win.ctl.bundle.settings.get("template_profile") != name:
            self.win.ctl.bundle.settings["template_profile"] = name
            self.win.ctl.dirty_extra = True
            self.win._update_title()
        options = {"docx": dlg.docx.isChecked(), "pdf": dlg.pdf.isChecked() and dlg.pdf.isEnabled(),
                   "base": dlg.path.text().strip(), "open": dlg.open_after.isChecked()}
        if dlg.run_first.isChecked():
            self.run_then_export(profile, options)
        else:
            self.export(profile, options)

    def run_then_export(self, profile: Profile, options: dict) -> None:
        k = self.win.kernel
        k.restart() if k.client.running else None
        k.run_all()
        if not k.runner.runs:
            return  # trust declined or no Python chosen
        timer = QTimer(self)

        def check():
            if not k.runner.busy() and k.runner.field_exec is None:
                timer.stop()
                timer.deleteLater()
                self.win.sync(lambda: self.export(profile, options))

        timer.timeout.connect(check)
        timer.start(200)

    def export(self, profile: Profile, options: dict) -> None:
        """Build the DOCX (GUI thread: it reads the document), confirm problems, write in the background."""
        if not (options.get("docx") or options.get("pdf")):
            return
        tmpdir = tempfile.mkdtemp(prefix="pyreport-export-")
        tmp = os.path.join(tmpdir, "report.docx")
        try:
            log = export_docx(self.win.ctl.bundle, profile, tmp)
        except (ExportError, ProfileError) as exc:
            shutil.rmtree(tmpdir, ignore_errors=True)
            QMessageBox.critical(self.win, "Export", str(exc))
            return
        if log.errors and not self.confirm(log):
            shutil.rmtree(tmpdir, ignore_errors=True)
            return
        self.busy = True
        self.win.statusBar().showMessage("Exporting…")

        def work():
            result = {"log": log, "outputs": [], "error": None, "open": options.get("open")}
            base = options["base"]
            try:
                os.makedirs(os.path.dirname(os.path.abspath(base)) or ".", exist_ok=True)
                if options.get("pdf"):
                    convert_in_helper(tmp, base + ".pdf", save_docx=True)
                    result["outputs"].append(base + ".pdf")
                    log.info("Word updated the fields and wrote %s" % (base + ".pdf"))
                if options.get("docx"):
                    shutil.copyfile(tmp, base + ".docx")
                    result["outputs"].insert(0, base + ".docx")
            except (WordError, OSError) as exc:
                result["error"] = str(exc)
            finally:
                shutil.rmtree(tmpdir, ignore_errors=True)
            self.finished.emit(result)

        threading.Thread(target=work, name="pyreport-export", daemon=True).start()

    def _done(self, result: dict) -> None:
        self.busy = False
        self.last_result = result
        log: ExportLog = result["log"]
        if result["error"]:
            log.error(result["error"])
        applog.info("export: %s", log.text().replace("\n", " | "))
        self.win.statusBar().showMessage("Exported %s" % ", ".join(result["outputs"]) if result["outputs"]
                                         else "Export failed", 8000)
        if log.entries:
            self.show_log(log, "Export finished" if not result["error"] else "Export failed")
        if result["outputs"] and result.get("open"):
            QDesktopServices.openUrl(QUrl.fromLocalFile(result["outputs"][-1]))
