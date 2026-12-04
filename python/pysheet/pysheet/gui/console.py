"""Console dock: output, interactive Python input and execution history."""

from __future__ import annotations

import codeop
import datetime as dt
from typing import Dict, List

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFontMetrics, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPlainTextEdit,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .code_analysis import find_location
from .code_editor import CodeEditor, mono_font


def is_complete(source: str) -> bool:
    """Would the interactive interpreter execute *source* now?"""
    if not source.strip():
        return False
    lines = source.split("\n")
    # A compound statement needs a trailing blank line, like the Python REPL.
    if len(lines) > 1 and lines[-1].strip() != "" and any(l[:1] in (" ", "\t") for l in lines[1:]):
        return False
    try:
        return codeop.compile_command(source, "<console>", "exec") is not None
    except (SyntaxError, ValueError, OverflowError):
        return True  # let the session report the error


class OutputView(QPlainTextEdit):
    locationActivated = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setReadOnly(True)
        self.setFont(mono_font())
        self.setMaximumBlockCount(20000)
        self.setToolTip("Double-click a traceback line to jump to the code")

    def mouseDoubleClickEvent(self, event):
        cursor = self.cursorForPosition(event.position().toPoint())
        loc = find_location(cursor.block().text())
        if loc is not None:
            self.locationActivated.emit(loc)
            return
        super().mouseDoubleClickEvent(event)


class ConsoleInput(CodeEditor):
    submitted = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.history: List[str] = []
        self._hist_pos = 0
        self._draft = ""
        self.textChanged.connect(self._fit)
        self.gutter.hide()
        self.setPlaceholderText("Python – Enter runs, Shift+Enter adds a line, ↑/↓ history")
        self._fit()

    def gutter_width(self) -> int:
        return 0

    def _fit(self):
        lines = max(1, min(10, self.document().blockCount()))
        self.setFixedHeight(QFontMetrics(self.font()).lineSpacing() * lines + 12)

    def keyPressEvent(self, event):
        key = event.key()
        mods = event.modifiers()
        popup_visible = self.completer.popup().isVisible()
        if not popup_visible and key in (Qt.Key_Return, Qt.Key_Enter):
            source = self.toPlainText()
            if mods & Qt.ControlModifier or (not mods & Qt.ShiftModifier and is_complete(source)):
                self.submit()
                return
            if mods & Qt.ShiftModifier:
                self.insertPlainText("\n")
                return
        if not popup_visible and key == Qt.Key_Up and self.textCursor().blockNumber() == 0:
            self._history_step(-1)
            return
        if not popup_visible and key == Qt.Key_Down and self.textCursor().blockNumber() == self.blockCount() - 1:
            self._history_step(1)
            return
        super().keyPressEvent(event)

    def submit(self) -> None:
        source = self.toPlainText().rstrip()
        if not source.strip():
            return
        if not self.history or self.history[-1] != source:
            self.history.append(source)
        self._hist_pos = len(self.history)
        self._draft = ""
        self.clear()
        self.submitted.emit(source)

    def _history_step(self, step: int) -> None:
        if not self.history:
            return
        if self._hist_pos == len(self.history):
            self._draft = self.toPlainText()
        self._hist_pos = max(0, min(len(self.history), self._hist_pos + step))
        text = self._draft if self._hist_pos == len(self.history) else self.history[self._hist_pos]
        self.setPlainText(text)
        self.moveCursor(QTextCursor.End)


class HistoryTable(QTableWidget):
    COLUMNS = ["Started", "Kind", "What", "Duration", "Status", "Message"]

    def __init__(self, parent=None):
        super().__init__(0, len(self.COLUMNS), parent)
        self.setHorizontalHeaderLabels(self.COLUMNS)
        self.verticalHeader().setVisible(False)
        self.verticalHeader().setDefaultSectionSize(22)
        self.setEditTriggers(QTableWidget.NoEditTriggers)
        self.setSelectionBehavior(QTableWidget.SelectRows)
        hh = self.horizontalHeader()
        hh.setSectionResizeMode(2, QHeaderView.Stretch)
        hh.setSectionResizeMode(5, QHeaderView.Stretch)
        self._rows: Dict[str, int] = {}

    def update_record(self, rec) -> None:
        row = self._rows.get(rec.exec_id)
        if row is None:
            if self.rowCount() >= 2000:
                self.removeRow(0)
                self._rows = {k: v - 1 for k, v in self._rows.items() if v > 0}
            row = self.rowCount()
            self.insertRow(row)
            self._rows[rec.exec_id] = row
        duration = "" if rec.duration is None else ("%.0f ms" % (rec.duration * 1000) if rec.duration < 10 else "%.1f s" % rec.duration)
        values = [dt.datetime.fromtimestamp(rec.started).strftime("%H:%M:%S"), rec.kind, rec.label, duration, rec.status, rec.message]
        colors = {"ok": "#2e7d32", "error": "#c62828", "cancelled": "#b26a00", "running": "#1565c0"}
        for col, value in enumerate(values):
            item = QTableWidgetItem(value)
            if col == 4:
                item.setForeground(QColor(colors.get(rec.status, "#202124")))
            self.setItem(row, col, item)
        self.scrollToBottom()

    def clear_history(self) -> None:
        self.setRowCount(0)
        self._rows.clear()


class ConsolePanel(QWidget):
    """Output + interactive input (tab 1) and execution history (tab 2)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        layout.addWidget(self.tabs)

        out_page = QWidget()
        out_layout = QVBoxLayout(out_page)
        out_layout.setContentsMargins(0, 0, 0, 0)
        out_layout.setSpacing(2)
        self.text = OutputView()
        out_layout.addWidget(self.text, 1)
        row = QHBoxLayout()
        row.setContentsMargins(4, 0, 4, 2)
        prompt = QLabel(">>>")
        prompt.setFont(mono_font())
        prompt.setAlignment(Qt.AlignTop)
        self.input = ConsoleInput()
        clear = QToolButton()
        clear.setText("Clear")
        clear.clicked.connect(lambda: self.text.clear())
        row.addWidget(prompt)
        row.addWidget(self.input, 1)
        row.addWidget(clear, 0, Qt.AlignTop)
        out_layout.addLayout(row)
        self.tabs.addTab(out_page, "Output")

        self.history = HistoryTable()
        self.tabs.addTab(self.history, "History")

        self._formats = {}
        for name, color in (("stdout", "#202124"), ("stderr", "#c62828"), ("error", "#c62828"),
                            ("info", "#1565c0"), ("echo", "#5f6368")):
            f = QTextCharFormat()
            f.setForeground(QColor(color))
            self._formats[name] = f

    def append(self, stream: str, text: str, source: str = "") -> None:
        cursor = self.text.textCursor()
        cursor.movePosition(QTextCursor.End)
        if source and source not in ("session", "engine", "console"):
            text = "[%s] %s" % (source, text)
        cursor.insertText(text, self._formats.get(stream, self._formats["stdout"]))
        self.text.setTextCursor(cursor)
        self.text.ensureCursorVisible()

    def echo(self, source: str) -> None:
        lines = source.split("\n")
        text = "\n".join((">>> " if i == 0 else "... ") + l for i, l in enumerate(lines)) + "\n"
        self.append("echo", text)
