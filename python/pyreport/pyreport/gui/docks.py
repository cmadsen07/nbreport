"""Docks beside the document: the outline and the Markdown source view."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import (
    QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from pyreport.model import schema as S
from pyreport.model.attrs import is_label

Node = Dict[str, Any]

_KIND = {"codeBlock": "Code", "figure": "Figure", "gridFigure": "Figure", "sheetFigure": "Sheet",
         "tableFigure": "Table", "measurementTable": "Measurements", "mathBlock": "Equation", "table": "Table"}


def _plain(content: List[Node]) -> str:
    out = []
    for n in content or []:
        if n["type"] == "text":
            out.append(n["text"])
        elif n["type"] == "mathInline":
            out.append("$" + S.attrs_of(n)["latex"] + "$")
        elif n["type"] == "field":
            out.append("{=" + S.attrs_of(n)["expr"] + "}")
        elif n["type"] == "crossRef":
            out.append("@" + S.attrs_of(n)["target"])
        elif n["type"] == "citation":
            out.append("[" + "; ".join(i["key"] for i in S.attrs_of(n)["items"]) + "]")
        elif n["type"] == "hardBreak":
            out.append(" ")
    return "".join(out).strip()


def outline_entries(doc: Node) -> List[dict]:
    """[{index, level, text, kind}] for the outline: headings and labelled or captioned blocks."""
    entries = []
    for i, b in enumerate(doc.get("content") or []):
        t = b["type"]
        a = S.attrs_of(b)
        if t == "heading":
            entries.append({"index": i, "level": a["level"], "text": _plain(b.get("content")) or "(empty heading)",
                            "kind": "heading"})
        elif t in _KIND:
            cap = next((c for c in b.get("content") or [] if c.get("type") == "caption"), None)
            text = _plain(cap.get("content")) if cap else ""
            if t == "codeBlock":
                text = a.get("caption") or ""
            label = a.get("id") if is_label(a.get("id")) else None
            if not (text or label):
                continue
            entries.append({"index": i, "level": 7, "kind": t,
                            "text": "%s: %s" % (_KIND[t], text or label) if text else "%s %s" % (_KIND[t], label)})
    return entries


class OutlineDock(QWidget):
    activated = Signal(int)  # top-level block index

    def __init__(self, parent=None):
        super().__init__(parent)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(14)
        self.tree.itemActivated.connect(self._go)
        self.tree.itemClicked.connect(self._go)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.tree)
        self._last: Optional[list] = None

    def _go(self, item: QTreeWidgetItem, _col: int = 0) -> None:
        self.activated.emit(int(item.data(0, Qt.ItemDataRole.UserRole)))

    def update_from(self, doc: Node) -> None:
        entries = outline_entries(doc)
        if entries == self._last:
            return
        self._last = entries
        self.tree.clear()
        stack: List[tuple] = []  # (level, item)
        for e in entries:
            item = QTreeWidgetItem([e["text"]])
            item.setData(0, Qt.ItemDataRole.UserRole, e["index"])
            item.setToolTip(0, e["text"])
            if e["kind"] == "heading" and e["level"] <= 2:
                f = item.font(0)
                f.setBold(e["level"] == 1)
                item.setFont(0, f)
            elif e["kind"] != "heading":
                item.setForeground(0, Qt.GlobalColor.darkGray)
            while stack and stack[-1][0] >= e["level"]:
                stack.pop()
            if stack:
                stack[-1][1].addChild(item)
            else:
                self.tree.addTopLevelItem(item)
            if e["kind"] == "heading":
                stack.append((e["level"], item))
        self.tree.expandAll()

    def entries(self) -> List[dict]:
        return list(self._last or [])


class SourceDock(QWidget):
    """The document as PyReport Markdown; Apply replaces the document (one undo step in the editor)."""

    applyRequested = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.text = QPlainTextEdit()
        self.text.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        mono = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        mono.setPointSize(max(9, mono.pointSize()))
        self.text.setFont(mono)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.apply_button = QPushButton("Apply")
        self.apply_button.setToolTip("Replace the document with this text (Ctrl+Enter); undo in the editor reverts it")
        self.revert_button = QPushButton("Revert")
        self.apply_button.clicked.connect(lambda: self.applyRequested.emit(self.text.toPlainText()))
        self.revert_button.clicked.connect(self.revert)
        self.text.modificationChanged.connect(self._modified)
        buttons = QHBoxLayout()
        buttons.addWidget(self.status, 1)
        buttons.addWidget(self.revert_button)
        buttons.addWidget(self.apply_button)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.addWidget(self.text, 1)
        lay.addLayout(buttons)
        self._source = ""
        self._modified(False)

    def keyPressEvent(self, event):  # noqa: N802
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.applyRequested.emit(self.text.toPlainText())
            return
        super().keyPressEvent(event)

    def _modified(self, flag: bool) -> None:
        self.apply_button.setEnabled(flag)
        self.revert_button.setEnabled(flag)
        if flag:
            self.status.setText("Edited: Apply to use this text.")
        elif not self.status.text().startswith("Error"):
            self.status.setText("")

    @property
    def edited(self) -> bool:
        return self.text.document().isModified()

    def show_source(self, markdown: str, force: bool = False) -> None:
        """Show the document's Markdown, unless the user has unapplied edits here."""
        if self.edited and not force:
            return
        self._source = markdown
        if self.text.toPlainText() != markdown:
            bar = self.text.verticalScrollBar().value()
            self.text.setPlainText(markdown)
            self.text.verticalScrollBar().setValue(bar)
        self.text.document().setModified(False)
        self.status.setText("")

    def revert(self) -> None:
        self.show_source(self._source, force=True)

    def show_error(self, message: str) -> None:
        self.status.setText("Error: " + message)
