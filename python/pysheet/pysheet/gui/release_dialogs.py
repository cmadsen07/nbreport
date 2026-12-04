"""Dialogs for the release workflow: trust prompt, trusted workbooks,
crash recovery, preferences."""

from __future__ import annotations

import datetime as dt
import os
from typing import List

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from .code_editor import CodeEditor


class TrustPromptDialog(QDialog):
    """Shown when opening a workbook whose code has not been trusted."""

    def __init__(self, path: str, summary: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Untrusted workbook")
        self.resize(720, 560)
        layout = QVBoxLayout(self)
        title = QLabel("<b>%s contains Python code that has not been trusted on this computer.</b>" % os.path.basename(path or "This workbook"))
        title.setWordWrap(True)
        layout.addWidget(title)
        parts = []
        if summary["global_lines"]:
            parts.append("%d lines of global code" % summary["global_lines"])
        if summary["modules"]:
            parts.append("%d embedded module%s (%s)" % (len(summary["modules"]), "" if len(summary["modules"]) == 1 else "s",
                                                         ", ".join(summary["modules"][:6])))
        if summary["sheet_code"]:
            parts.append("code on sheet%s %s" % ("" if len(summary["sheet_code"]) == 1 else "s", ", ".join(summary["sheet_code"][:6])))
        for key, label in (("formulas", "formula"), ("scripts", "script cell"), ("callbacks", "control callback")):
            if summary[key]:
                parts.append("%d %s%s" % (summary[key], label, "" if summary[key] == 1 else "s"))
        text = QLabel("It contains: " + "; ".join(parts) + "." +
                      ("<br>Imports: <code>%s</code>" % ", ".join(summary["imports"][:30]) if summary["imports"] else ""))
        text.setWordWrap(True)
        text.setTextFormat(Qt.RichText)
        layout.addWidget(text)
        warn = QLabel("Trusted code runs with <b>your user permissions</b> (it can read and write files, start programs, "
                      "access the network). Trust is not a sandbox. Only enable Python for workbooks from sources you trust. "
                      "Cached results remain visible either way.")
        warn.setWordWrap(True)
        warn.setStyleSheet("color: #8a4b00; background: #fff4e5; padding: 6px;")
        layout.addWidget(warn)
        self.samples = QListWidget()
        self.preview = CodeEditor()
        self.preview.setReadOnly(True)
        for label, src in summary["samples"][:200]:
            item = QListWidgetItem(label)
            item.setData(Qt.UserRole, src)
            self.samples.addItem(item)
        self.samples.currentItemChanged.connect(lambda cur, _old: self.preview.setPlainText(cur.data(Qt.UserRole) if cur else ""))
        if self.samples.count():
            self.samples.setCurrentRow(0)
        row = QHBoxLayout()
        row.addWidget(self.samples, 1)
        row.addWidget(self.preview, 3)
        layout.addLayout(row, 1)
        buttons = QDialogButtonBox()
        self.enable_btn = buttons.addButton("Trust and enable Python", QDialogButtonBox.AcceptRole)
        keep = buttons.addButton("Keep Python disabled", QDialogButtonBox.RejectRole)
        self.enable_btn.setAutoDefault(False)
        keep.setDefault(True)  # Enter keeps Python disabled
        keep.setFocus()
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)


class TrustedWorkbooksDialog(QDialog):
    def __init__(self, store, parent=None):
        super().__init__(parent)
        self.store = store
        self.setWindowTitle("Trusted workbooks")
        self.resize(760, 420)
        layout = QVBoxLayout(self)
        info = QLabel("Workbook versions whose code you trusted on this computer. Removing an entry disables Python "
                      "for that version the next time it is opened. Editing code in PySheet and saving re-trusts your own changes.")
        info.setWordWrap(True)
        layout.addWidget(info)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["File", "Trusted", "Fingerprint"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        layout.addWidget(self.table, 1)
        row = QHBoxLayout()
        remove = QPushButton("Remove selected")
        remove.clicked.connect(self.remove_selected)
        clear = QPushButton("Remove all")
        clear.clicked.connect(self.remove_all)
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        row.addWidget(remove)
        row.addWidget(clear)
        row.addStretch(1)
        row.addWidget(close)
        layout.addLayout(row)
        self.reload()

    def reload(self) -> None:
        entries = self.store.entries()
        self.table.setRowCount(len(entries))
        for i, (fp, meta) in enumerate(entries):
            when = dt.datetime.fromtimestamp(int(meta.get("trusted_at", 0))).strftime("%Y-%m-%d %H:%M")
            path = meta.get("path") or "(unsaved, id %s)" % meta.get("workbook_id")
            for c, text in enumerate((path, when, fp[:16] + "…")):
                item = QTableWidgetItem(text)
                item.setData(Qt.UserRole, fp)
                self.table.setItem(i, c, item)

    def remove_selected(self) -> None:
        fps = {self.table.item(i.row(), 0).data(Qt.UserRole) for i in self.table.selectedIndexes()}
        for fp in fps:
            self.store.revoke_fingerprint(fp)
        self.reload()

    def remove_all(self) -> None:
        self.store.clear()
        self.reload()


class RecoveryDialog(QDialog):
    """Lists recovery snapshots left by a previous session that ended unexpectedly."""

    def __init__(self, entries: List, parent=None):
        super().__init__(parent)
        self.entries = entries
        self.choice = None  # ("restore" | "delete", entry)
        self.setWindowTitle("Recover unsaved work")
        self.resize(620, 340)
        layout = QVBoxLayout(self)
        label = QLabel("PySheet did not shut down normally. These workbooks had unsaved changes:")
        label.setWordWrap(True)
        layout.addWidget(label)
        self.list = QListWidget()
        for e in entries:
            when = dt.datetime.fromtimestamp(e.saved_at).strftime("%Y-%m-%d %H:%M:%S")
            item = QListWidgetItem("%s   – autosaved %s%s" % (e.title, when,
                                                                    ("\n    " + e.original_path) if e.original_path else ""))
            self.list.addItem(item)
        self.list.setCurrentRow(0)
        layout.addWidget(self.list, 1)
        row = QHBoxLayout()
        restore = QPushButton("Restore selected")
        restore.setDefault(True)
        restore.clicked.connect(lambda: self._done("restore"))
        delete = QPushButton("Delete selected")
        delete.clicked.connect(lambda: self._done("delete"))
        later = QPushButton("Decide later")
        later.clicked.connect(self.reject)
        row.addWidget(restore)
        row.addWidget(delete)
        row.addStretch(1)
        row.addWidget(later)
        layout.addLayout(row)

    def _done(self, action: str) -> None:
        row = self.list.currentRow()
        if row < 0:
            return
        self.choice = (action, self.entries[row])
        self.accept()


class PreferencesDialog(QDialog):
    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.setWindowTitle("Preferences")
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.autosave = QSpinBox()
        self.autosave.setRange(0, 120)
        self.autosave.setSuffix(" min")
        self.autosave.setSpecialValueText("off")
        self.autosave.setValue(int(settings.get("autosave_minutes") or 0))
        self.backup = QCheckBox("Keep the previous version as <file>.pysheet.bak when saving")
        self.backup.setChecked(bool(settings.get("keep_backup_on_save")))
        self.trust_prompt = QCheckBox("Ask whether to enable Python when opening untrusted workbooks")
        self.trust_prompt.setChecked(bool(settings.get("prompt_trust_on_open")))
        self.grace = QDoubleSpinBox()
        self.grace.setRange(1, 120)
        self.grace.setSuffix(" s")
        self.grace.setValue(float(settings.get("cancel_grace_seconds") or 5.0))
        form.addRow("Recovery autosave every:", self.autosave)
        form.addRow("", self.backup)
        form.addRow("", self.trust_prompt)
        form.addRow("Offer to restart Python if Cancel does not stop code within:", self.grace)
        self.adjust = QComboBox()
        for value, text in (("ask", "Ask each time"), ("always", "Always adjust"), ("never", "Never adjust (copy as is)")):
            self.adjust.addItem(text, value)
        idx = self.adjust.findData(settings.get("adjust_references_on_copy") or "ask")
        self.adjust.setCurrentIndex(max(0, idx))
        self.adjust.setToolTip('When formulas are copied, pasted or filled, shift relative references such as\n'
                               'cell("A1") by the same offset. Parts marked with $ (cell("$A$1")) never move.')
        form.addRow("Adjust cell references when copying formulas:", self.adjust)
        self.bar_expand = QComboBox()
        for value, text in (("editing", "Only while editing in it"), ("always", "Always (also when selecting a cell)"),
                            ("never", "Never (one line, scroll inside)")):
            self.bar_expand.addItem(text, value)
        self.bar_expand.setCurrentIndex(max(0, self.bar_expand.findData(settings.get("formula_bar_expand") or "editing")))
        self.bar_expand.setToolTip("How the formula bar shows multi-line code, e.g. of charts and scripts.")
        form.addRow("Formula bar grows for multi-line code:", self.bar_expand)
        self.paste_float = QCheckBox("Pasted pictures float over the sheet (off: put them in the cell)")
        self.paste_float.setChecked(bool(settings.get("paste_images_floating")))
        form.addRow("", self.paste_float)
        layout.addLayout(form)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def apply(self) -> None:
        s = self.settings
        s.data["autosave_minutes"] = self.autosave.value()
        s.data["keep_backup_on_save"] = self.backup.isChecked()
        s.data["prompt_trust_on_open"] = self.trust_prompt.isChecked()
        s.data["cancel_grace_seconds"] = self.grace.value()
        s.data["adjust_references_on_copy"] = self.adjust.currentData()
        s.data["formula_bar_expand"] = self.bar_expand.currentData()
        s.data["paste_images_floating"] = self.paste_float.isChecked()
        s.save()
