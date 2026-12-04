"""The console dock and the "Choose Python" dialog."""

from __future__ import annotations

import os
from typing import List, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFontDatabase, QTextCursor
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton,
    QRadioButton, QVBoxLayout, QWidget,
)

from pyshared.runtime.environment import discover_interpreters, normalise_executable, probe

from pyreport.kernel.client import KERNEL_SPEC

MAX_LOG = 400_000


def _mono():
    f = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
    f.setPointSize(max(9, f.pointSize()))
    return f


class _Input(QPlainTextEdit):
    submitted = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.history: List[str] = []
        self.pos = 0

    def keyPressEvent(self, e):  # noqa: N802
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not e.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            text = self.toPlainText()
            if text.strip():
                self.history.append(text)
                self.pos = len(self.history)
                self.clear()
                self.submitted.emit(text)
            return
        if e.key() == Qt.Key.Key_Up and self.history and "\n" not in self.toPlainText():
            self.pos = max(0, self.pos - 1)
            self.setPlainText(self.history[self.pos])
            self.moveCursor(QTextCursor.MoveOperation.End)
            return
        if e.key() == Qt.Key.Key_Down and self.history and "\n" not in self.toPlainText():
            self.pos = min(len(self.history), self.pos + 1)
            self.setPlainText(self.history[self.pos] if self.pos < len(self.history) else "")
            self.moveCursor(QTextCursor.MoveOperation.End)
            return
        super().keyPressEvent(e)


class ConsoleDock(QWidget):
    """Printed output of all runs, and a prompt that runs code in the document's session."""

    submitted = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setFont(_mono())
        self.log.setMaximumBlockCount(20_000)
        self.input = _Input()
        self.input.setFont(_mono())
        self.input.setPlaceholderText("Python: Enter runs it in the document's session (Shift+Enter: new line, ↑: history)")
        self.input.setFixedHeight(self.input.fontMetrics().lineSpacing() * 3 + 10)
        self.input.submitted.connect(self._submit)
        clear = QPushButton("Clear")
        clear.clicked.connect(self.log.clear)
        row = QHBoxLayout()
        row.addWidget(self.input, 1)
        row.addWidget(clear, 0, Qt.AlignmentFlag.AlignTop)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.addWidget(self.log, 1)
        lay.addLayout(row)

    def _submit(self, text: str) -> None:
        self.write(">>> " + text.replace("\n", "\n... ") + "\n")
        self.submitted.emit(text)

    def write(self, text: str) -> None:
        if not text:
            return
        cur = self.log.textCursor()
        cur.movePosition(QTextCursor.MoveOperation.End)
        cur.insertText(text[-MAX_LOG:])
        self.log.setTextCursor(cur)
        self.log.ensureCursorVisible()

    def text(self) -> str:
        return self.log.toPlainText()


class PythonDialog(QDialog):
    """Choose the Python that runs the document's code (the user's own environment)."""

    def __init__(self, current: Optional[str], document_setting: bool, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Choose Python")
        self.combo = QComboBox()
        self.combo.setEditable(True)
        self.combo.setMinimumWidth(520)
        seen = set()
        for entry in discover_interpreters("PyReport"):
            self.combo.addItem("%s   (%s)" % (entry["path"], entry["label"]), entry["path"])
            seen.add(os.path.normcase(entry["path"]))
        if current and os.path.normcase(current) not in seen:
            self.combo.insertItem(0, current, current)
        if current:
            idx = self.combo.findData(current)
            self.combo.setCurrentIndex(max(0, idx))
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._browse)
        test = QPushButton("Test")
        test.clicked.connect(self._test)
        self.result_label = QLabel("A virtual environment, conda environment or installed Python 3.9 or newer. "
                                   "Nothing needs to be installed into it.")
        self.result_label.setWordWrap(True)
        self.for_all = QRadioButton("Use for all documents")
        self.for_this = QRadioButton("Use for this document only")
        (self.for_this if document_setting else self.for_all).setChecked(True)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        row = QHBoxLayout()
        row.addWidget(self.combo, 1)
        row.addWidget(browse)
        row.addWidget(test)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Python interpreter:"))
        lay.addLayout(row)
        lay.addWidget(self.result_label)
        lay.addWidget(self.for_all)
        lay.addWidget(self.for_this)
        lay.addWidget(buttons)
        self.chosen: Optional[str] = None

    def path(self) -> str:
        data = self.combo.currentData()
        text = self.combo.currentText()
        if data and text.startswith(str(data)):
            return str(data)
        return normalise_executable(text.split("   (")[0])

    def _browse(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Python interpreter", "", "Python (python.exe python3 python);;All files (*)")
        if path:
            self.combo.insertItem(0, path, path)
            self.combo.setCurrentIndex(0)

    def _test(self) -> bool:
        res = probe(self.path(), spec=KERNEL_SPEC)
        if res.ok:
            pk = ", ".join("%s %s" % (k, v) for k, v in res.packages.items() if v)
            self.result_label.setText("Python %s works.%s" % (res.version, (" Packages: " + pk) if pk else ""))
        else:
            self.result_label.setText("This interpreter cannot be used: %s" % (res.error or "unknown error"))
        return res.ok

    def _accept(self) -> None:
        if self._test():
            self.chosen = self.path()
            self.accept()
