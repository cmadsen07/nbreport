"""Dialogs: Python environment, keyboard shortcuts, find."""

from __future__ import annotations

import os
import sys
from typing import Dict, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QKeySequenceEdit,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from pysheet.runtime.environment import normalise_executable, probe

from .shortcuts import DEFAULT_SHORTCUTS, conflicts, effective_shortcuts


class EnvironmentDialog(QDialog):
    """Choose the Python interpreter for workbook code."""

    def __init__(self, global_path: Optional[str], workbook_path: Optional[str], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Python environment")
        self.resize(760, 560)
        layout = QVBoxLayout(self)
        intro = QLabel(
            "Workbook code runs in a separate Python process. Choose which interpreter it uses.\n"
            "The bundled Python provides the libraries shipped with PySheet; use an external "
            "environment (venv, conda or a system Python ≥ 3.9) for anything else."
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)

        grid = QGridLayout()
        self.global_edit = QLineEdit(global_path or "")
        self.global_edit.setPlaceholderText("(bundled Python)")
        self.wb_edit = QLineEdit(workbook_path or "")
        self.wb_edit.setPlaceholderText("(use the global default)")
        grid.addWidget(QLabel("Default for all workbooks:"), 0, 0)
        grid.addWidget(self.global_edit, 0, 1)
        grid.addWidget(self._browse(self.global_edit), 0, 2)
        grid.addWidget(QLabel("This workbook only:"), 1, 0)
        grid.addWidget(self.wb_edit, 1, 1)
        grid.addWidget(self._browse(self.wb_edit), 1, 2)
        layout.addLayout(grid)

        from PySide6.QtWidgets import QListWidget, QListWidgetItem

        from pysheet.runtime.environment import discover_interpreters

        layout.addWidget(QLabel("Python installations found on this computer (double-click to use for all workbooks):"))
        self.found = QListWidget()
        self.found.setMaximumHeight(150)
        bundled = QListWidgetItem("Built-in Python %d.%d (no setup needed)" % sys.version_info[:2])
        bundled.setData(Qt.UserRole, "")
        self.found.addItem(bundled)
        for entry in discover_interpreters():
            item = QListWidgetItem("%s   \u2013   %s" % (entry["path"], entry["label"]))
            item.setData(Qt.UserRole, entry["path"])
            self.found.addItem(item)
            if global_path and os.path.normcase(entry["path"]) == os.path.normcase(global_path):
                self.found.setCurrentItem(item)
        if not global_path:
            self.found.setCurrentRow(0)
        self.found.itemClicked.connect(self._pick)
        self.found.itemDoubleClicked.connect(lambda item: (self._pick(item), self.accept()))
        layout.addWidget(self.found)
        row = QHBoxLayout()
        test_global = QPushButton("Test default")
        test_global.clicked.connect(lambda: self._probe(self.global_edit.text()))
        test_wb = QPushButton("Test workbook override")
        test_wb.clicked.connect(lambda: self._probe(self.wb_edit.text()))
        row.addWidget(test_global)
        row.addWidget(test_wb)
        row.addStretch(1)
        layout.addLayout(row)
        self.report = QPlainTextEdit()
        self.report.setReadOnly(True)
        layout.addWidget(self.report, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _pick(self, item) -> None:
        path = item.data(Qt.UserRole)
        self.global_edit.setText(path)
        self._probe(path)

    def _browse(self, edit: QLineEdit) -> QPushButton:
        btn = QPushButton("Browse…")

        def pick():
            filt = "Python (python.exe pythonw.exe);;All files (*)" if sys.platform == "win32" else "All files (*)"
            path, _ = QFileDialog.getOpenFileName(self, "Select Python interpreter", "", filt)
            if path:
                edit.setText(path)

        btn.clicked.connect(pick)
        return btn

    def _probe(self, text: str) -> None:
        if not text.strip():
            self.report.setPlainText("Bundled Python %d.%d.%d (always available)." % sys.version_info[:3])
            return
        exe = normalise_executable(text)
        self.report.setPlainText("Checking %s …" % exe)
        self.report.repaint()
        res = probe(exe)
        if not res.ok:
            self.report.setPlainText("✖ %s\n\n%s" % (exe, res.error))
            return
        pkgs = "\n".join("  %-12s %s" % (k, v or "not installed") for k, v in res.packages.items())
        self.report.setPlainText("✔ %s\nPython %s\n\nPackages:\n%s" % (exe, res.version, pkgs))

    def values(self):
        g = self.global_edit.text().strip() or None
        w = self.wb_edit.text().strip() or None
        return (normalise_executable(g) if g else None, normalise_executable(w) if w else None)


class ShortcutsDialog(QDialog):
    def __init__(self, overrides: Dict[str, str], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Keyboard shortcuts")
        self.resize(560, 600)
        layout = QVBoxLayout(self)
        self.table = QTableWidget(len(DEFAULT_SHORTCUTS), 2)
        self.table.setHorizontalHeaderLabels(["Action", "Shortcut"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.verticalHeader().setVisible(False)
        current = effective_shortcuts(overrides)
        self.editors: Dict[str, QKeySequenceEdit] = {}
        for row, (aid, (label, _default)) in enumerate(DEFAULT_SHORTCUTS.items()):
            item = QTableWidgetItem(label)
            item.setFlags(item.flags() & ~Qt.ItemIsEditable)
            self.table.setItem(row, 0, item)
            edit = QKeySequenceEdit(QKeySequence(current[aid]))
            self.table.setCellWidget(row, 1, edit)
            self.editors[aid] = edit
        layout.addWidget(self.table)
        row = QHBoxLayout()
        reset = QPushButton("Reset to defaults")
        reset.clicked.connect(self._reset)
        row.addWidget(reset)
        row.addStretch(1)
        layout.addLayout(row)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _reset(self):
        for aid, (_, default) in DEFAULT_SHORTCUTS.items():
            self.editors[aid].setKeySequence(QKeySequence(default))

    def mapping(self) -> Dict[str, str]:
        return {aid: ed.keySequence().toString(QKeySequence.PortableText) for aid, ed in self.editors.items()}

    def overrides(self) -> Dict[str, str]:
        return {aid: seq for aid, seq in self.mapping().items() if seq != DEFAULT_SHORTCUTS[aid][1]}

    def _accept(self):
        clash = conflicts(self.mapping())
        if clash:
            seq, a, b = clash[0]
            QMessageBox.warning(self, "Shortcut conflict", "%s is assigned to both “%s” and “%s”."
                                % (seq, DEFAULT_SHORTCUTS[a][0], DEFAULT_SHORTCUTS[b][0]))
            return
        self.accept()


class FindDialog(QDialog):
    find_next = Signal(str, bool, bool)  # text, match_case, search_formulas

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Find")
        self.setModal(False)
        layout = QVBoxLayout(self)
        self.text = QLineEdit()
        self.case = QCheckBox("Match case")
        self.formulas = QCheckBox("Search formulas and code (not just values)")
        self.formulas.setChecked(True)
        self.status = QLabel("")
        btn = QPushButton("Find next")
        btn.setDefault(True)
        btn.clicked.connect(lambda: self.find_next.emit(self.text.text(), self.case.isChecked(), self.formulas.isChecked()))
        layout.addWidget(self.text)
        layout.addWidget(self.case)
        layout.addWidget(self.formulas)
        row = QHBoxLayout()
        row.addWidget(self.status, 1)
        row.addWidget(btn)
        layout.addLayout(row)


class ControlDialog(QDialog):
    """Insert / edit a cell control (button, checkbox, dropdown, slider)."""

    TYPES = [("button", "Button"), ("checkbox", "Checkbox"), ("dropdown", "Dropdown"), ("slider", "Slider")]

    def __init__(self, spec: Optional[dict], function_names, cell_label: str, parent=None, ctype: str = "button"):
        super().__init__(parent)
        from PySide6.QtWidgets import QComboBox, QDoubleSpinBox, QFormLayout, QGroupBox

        from .code_editor import CodeEditor

        spec = dict(spec or {"type": ctype})
        self.setWindowTitle(("Edit control in %s" if spec.get("label") is not None or len(spec) > 1 else "Insert control in %s") % cell_label)
        self.resize(560, 520)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.type_box = QComboBox()
        for t, label in self.TYPES:
            self.type_box.addItem(label, t)
        self.type_box.setCurrentIndex(max(0, self.type_box.findData(spec.get("type", ctype))))
        self.type_box.currentIndexChanged.connect(self._type_changed)
        self.label_edit = QLineEdit(spec.get("label") or "")
        self.link_edit = QLineEdit(spec.get("link") or "")
        self.link_edit.setPlaceholderText("(value stored in this cell)")
        self.link_label = QLabel("Value cell:")
        form.addRow("Type:", self.type_box)
        form.addRow("Label:", self.label_edit)
        form.addRow(self.link_label, self.link_edit)
        layout.addLayout(form)

        # type-specific settings
        self.dropdown_box = QGroupBox("Options")
        dl = QVBoxLayout(self.dropdown_box)
        self.opt_list_radio = QRadioButton("List (one option per line)")
        self.opt_range_radio = QRadioButton("Values from a range:")
        self.options_edit = QPlainTextEdit()
        self.options_edit.setMaximumHeight(90)
        self.options_range = QLineEdit(spec.get("options_ref") or "")
        self.options_range.setPlaceholderText("e.g. Lists!A1:A10")
        from pysheet.core.parsing import edit_text
        from pysheet.core.cell import CellContent, CellType

        self.options_edit.setPlainText("\n".join(edit_text(CellContent(CellType.VALUE, value=o)) for o in spec.get("options") or []))
        (self.opt_range_radio if spec.get("options_ref") else self.opt_list_radio).setChecked(True)
        dl.addWidget(self.opt_list_radio)
        dl.addWidget(self.options_edit)
        dl.addWidget(self.opt_range_radio)
        dl.addWidget(self.options_range)
        layout.addWidget(self.dropdown_box)

        self.slider_box = QGroupBox("Range")
        sl = QFormLayout(self.slider_box)
        self.min_spin, self.max_spin, self.step_spin = (QDoubleSpinBox() for _ in range(3))
        for sp in (self.min_spin, self.max_spin, self.step_spin):
            sp.setDecimals(6)
            sp.setRange(-1e12, 1e12)
        self.min_spin.setValue(float(spec.get("min", 0)))
        self.max_spin.setValue(float(spec.get("max", 100)))
        self.step_spin.setValue(float(spec.get("step", 1)))
        sl.addRow("Minimum:", self.min_spin)
        sl.addRow("Maximum:", self.max_spin)
        sl.addRow("Step:", self.step_spin)
        layout.addWidget(self.slider_box)

        cb = QGroupBox("When activated / changed")
        cl = QVBoxLayout(cb)
        self.cb_none = QRadioButton("Do nothing (value only)")
        self.cb_func = QRadioButton("Call function:")
        self.cb_code = QRadioButton("Run inline code (the variable event is available):")
        self.func_box = QComboBox()
        self.func_box.setEditable(True)
        self.func_box.addItems(list(function_names))
        self.func_box.setCurrentText(spec.get("callback") or "")
        self.code_edit = CodeEditor()
        self.code_edit.setPlainText(spec.get("code") or "")
        self.code_edit.setMinimumHeight(120)
        hint = QLabel("Callbacks may write to the workbook (like scripts); changes are undoable and rolled back on error. "
                      "A function is called as f(event) if it accepts an argument.")
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #5f6368;")
        cl.addWidget(self.cb_none)
        cl.addWidget(self.cb_func)
        cl.addWidget(self.func_box)
        cl.addWidget(self.cb_code)
        cl.addWidget(self.code_edit, 1)
        cl.addWidget(hint)
        (self.cb_func if spec.get("callback") else self.cb_code if spec.get("code") else self.cb_none).setChecked(True)
        layout.addWidget(cb, 1)

        self.error = QLabel("")
        self.error.setStyleSheet("color: #c62828;")
        layout.addWidget(self.error)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._type_changed()

    def _type_changed(self, *_):
        t = self.type_box.currentData()
        self.dropdown_box.setVisible(t == "dropdown")
        self.slider_box.setVisible(t == "slider")
        self.link_edit.setVisible(t != "button")
        self.link_label.setVisible(t != "button")
        if t == "button" and not self.label_edit.text():
            self.label_edit.setText("Button")

    def spec(self) -> dict:
        from pysheet.core.parsing import parse_literal

        t = self.type_box.currentData()
        spec = {"type": t, "label": self.label_edit.text()}
        if t != "button" and self.link_edit.text().strip():
            spec["link"] = self.link_edit.text().strip()
        if self.cb_func.isChecked() and self.func_box.currentText().strip():
            spec["callback"] = self.func_box.currentText().strip()
        elif self.cb_code.isChecked() and self.code_edit.toPlainText().strip():
            spec["code"] = self.code_edit.toPlainText()
        if t == "dropdown":
            if self.opt_range_radio.isChecked():
                spec["options_ref"] = self.options_range.text().strip()
            else:
                spec["options"] = [parse_literal(line) for line in self.options_edit.toPlainText().splitlines() if line.strip()]
        if t == "slider":
            spec.update({"min": self.min_spin.value(), "max": self.max_spin.value(), "step": self.step_spin.value()})
            for k in ("min", "max", "step"):
                if float(spec[k]).is_integer():
                    spec[k] = int(spec[k])
        return spec

    def _accept(self):
        from pysheet.core.controls import ControlError, normalize_control

        try:
            self.result_spec = normalize_control(self.spec())
        except ControlError as exc:
            self.error.setText(str(exc))
            return
        self.accept()
