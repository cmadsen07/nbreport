"""Docks for document structure: problems, document properties (front matter), references."""

from __future__ import annotations

import copy
from typing import Any, Callable, Dict, List, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QPlainTextEdit, QPushButton, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget,
)

from pyreport.model.structure import short_reference

STANDARD_FIELDS = [("title", "Title"), ("subtitle", "Subtitle"), ("docno", "Document number"), ("revision", "Revision"),
                   ("author", "Author"), ("approver", "Approver"), ("date", "Date")]
REVISION_COLUMNS = [("rev", "Rev."), ("date", "Date"), ("text", "Description")]
CSL_TYPES = ["article-journal", "paper-conference", "book", "chapter", "report", "standard", "thesis", "webpage",
             "document", "manual", "patent", "dataset"]


class ProblemsDock(QWidget):
    activated = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.list = QListWidget()
        self.list.itemActivated.connect(self._go)
        self.list.itemClicked.connect(self._go)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.list)
        self._last: Optional[list] = None

    def _go(self, item: QListWidgetItem) -> None:
        index = item.data(Qt.ItemDataRole.UserRole)
        if index is not None:
            self.activated.emit(int(index))

    def set_problems(self, problems: List[Dict[str, Any]]) -> None:
        if problems == self._last:
            return
        self._last = list(problems)
        self.list.clear()
        for p in problems:
            item = QListWidgetItem("⚠  " + p["message"])
            item.setData(Qt.ItemDataRole.UserRole, p.get("index"))
            item.setToolTip(p["message"])
            self.list.addItem(item)
        if not problems:
            item = QListWidgetItem("No problems")
            item.setFlags(Qt.ItemFlag.NoItemFlags)
            self.list.addItem(item)

    def messages(self) -> List[str]:
        return [p["message"] for p in self._last or []]


class PropertiesDock(QWidget):
    """The front matter as a form. Unknown keys with simple values are listed under Other."""

    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.meta: Dict[str, Any] = {}
        self.edits: Dict[str, QLineEdit] = {}
        form = QFormLayout()
        for key, label in STANDARD_FIELDS:
            e = QLineEdit()
            e.editingFinished.connect(lambda k=key, w=e: self._set(k, w.text()))
            self.edits[key] = e
            form.addRow(label + ":", e)
        self.revisions = QTableWidget(0, len(REVISION_COLUMNS))
        self.revisions.setHorizontalHeaderLabels([c[1] for c in REVISION_COLUMNS])
        self.revisions.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.revisions.verticalHeader().hide()
        self.revisions.itemChanged.connect(self._revisions_changed)
        add_rev = QPushButton("Add revision")
        add_rev.clicked.connect(self._add_revision)
        del_rev = QPushButton("Remove")
        del_rev.clicked.connect(self._remove_revision)
        self.other = QTableWidget(0, 2)
        self.other.setHorizontalHeaderLabels(["Property", "Value"])
        self.other.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.other.verticalHeader().hide()
        self.other.itemChanged.connect(self._other_changed)
        add_other = QPushButton("Add property")
        add_other.clicked.connect(self._add_other)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.addLayout(form)
        lay.addWidget(QLabel("Revision history:"))
        lay.addWidget(self.revisions, 1)
        row = QHBoxLayout()
        row.addWidget(add_rev)
        row.addWidget(del_rev)
        row.addStretch(1)
        lay.addLayout(row)
        lay.addWidget(QLabel("Other properties:"))
        lay.addWidget(self.other, 1)
        lay.addWidget(add_other, 0, Qt.AlignmentFlag.AlignLeft)
        self._loading = False

    # ------------------------------------------------------------ show
    def load(self, meta: Dict[str, Any]) -> None:
        self._loading = True
        self.meta = meta
        for key, e in self.edits.items():
            v = meta.get(key)
            e.setText("" if v is None or isinstance(v, (dict, list)) else str(v))
            e.setEnabled(not isinstance(v, (dict, list)))
        revs = meta.get("revisions") if isinstance(meta.get("revisions"), list) else []
        self.revisions.setRowCount(0)
        for r in revs:
            self._append_row(self.revisions, [str((r or {}).get(c, "")) if isinstance(r, dict) else str(r)
                                              for c, _ in REVISION_COLUMNS])
        self.other.setRowCount(0)
        standard = {k for k, _ in STANDARD_FIELDS} | {"revisions"}
        for k, v in meta.items():
            if k not in standard and not isinstance(v, (dict, list)):
                self._append_row(self.other, [k, "" if v is None else str(v)])
        self._loading = False

    @staticmethod
    def _append_row(table: QTableWidget, values: List[str]) -> None:
        r = table.rowCount()
        table.insertRow(r)
        for c, v in enumerate(values):
            table.setItem(r, c, QTableWidgetItem(v))

    # ------------------------------------------------------------ edit
    def _set(self, key: str, value: str) -> None:
        if self._loading:
            return
        value = value.strip()
        old = self.meta.get(key)
        if value:
            if str(old) == value and old is not None:
                return
            self.meta[key] = value
        elif key in self.meta:
            del self.meta[key]
        else:
            return
        self.changed.emit()

    def _add_revision(self) -> None:
        self._loading = True
        self._append_row(self.revisions, ["", "", ""])
        self._loading = False
        self.revisions.editItem(self.revisions.item(self.revisions.rowCount() - 1, 0))

    def _remove_revision(self) -> None:
        r = self.revisions.currentRow()
        if r >= 0:
            self.revisions.removeRow(r)
            self._revisions_changed()

    def _revisions_changed(self, *_):
        if self._loading:
            return
        revs = []
        for r in range(self.revisions.rowCount()):
            entry = {}
            for c, (key, _) in enumerate(REVISION_COLUMNS):
                item = self.revisions.item(r, c)
                text = item.text().strip() if item else ""
                if text:
                    entry[key] = text
            if entry:
                revs.append(entry)
        if revs:
            self.meta["revisions"] = revs
        else:
            self.meta.pop("revisions", None)
        self.changed.emit()

    def _add_other(self) -> None:
        self._loading = True
        self._append_row(self.other, ["", ""])
        self._loading = False
        self.other.editItem(self.other.item(self.other.rowCount() - 1, 0))

    def _other_changed(self, *_):
        if self._loading:
            return
        standard = {k for k, _ in STANDARD_FIELDS} | {"revisions"}
        for k in [k for k, v in self.meta.items() if k not in standard and not isinstance(v, (dict, list))]:
            del self.meta[k]
        for r in range(self.other.rowCount()):
            k = (self.other.item(r, 0).text().strip() if self.other.item(r, 0) else "")
            v = (self.other.item(r, 1).text().strip() if self.other.item(r, 1) else "")
            if k and k not in standard:
                self.meta[k] = v
        self.changed.emit()


class ReferenceDialog(QDialog):
    """Add or edit one reference (CSL-JSON item)."""

    def __init__(self, item: Optional[Dict[str, Any]], taken: List[str], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Reference")
        self.item = copy.deepcopy(item or {"type": "document"})
        self.taken = set(taken) - {self.item.get("id")}
        self.key = QLineEdit(str(self.item.get("id") or ""))
        self.type = QComboBox()
        self.type.addItems(CSL_TYPES)
        if self.item.get("type") in CSL_TYPES:
            self.type.setCurrentText(self.item["type"])
        self.authors = QPlainTextEdit("\n".join(
            (p.get("literal") or ", ".join(x for x in (p.get("family"), p.get("given")) if x))
            for p in self.item.get("author") or [] if isinstance(p, dict)))
        self.authors.setFixedHeight(70)
        self.fields = {}
        form = QFormLayout(self)
        form.addRow("Key (cite as @key):", self.key)
        form.addRow("Type:", self.type)
        form.addRow("Authors (one per line, “Family, Given”):", self.authors)
        for key, label in (("title", "Title"), ("container-title", "Journal / book / proceedings"),
                           ("publisher", "Publisher / organisation"), ("number", "Number (standards, reports)"),
                           ("volume", "Volume"), ("page", "Pages"), ("URL", "URL"), ("note", "Note")):
            e = QLineEdit(str(self.item.get(key) or ""))
            self.fields[key] = e
            form.addRow(label + ":", e)
        years = ((self.item.get("issued") or {}).get("date-parts") or [[None]])[0]
        self.year = QLineEdit(str(years[0]) if years and years[0] else "")
        form.addRow("Year:", self.year)
        self.error = QLabel()
        self.error.setStyleSheet("color: #b42318")
        form.addRow(self.error)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def _accept(self) -> None:
        import re

        key = self.key.text().strip()
        if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_:.\-]*[A-Za-z0-9_]|[A-Za-z0-9_]", key) or ":" in key and \
                key.split(":", 1)[0] in ("sec", "fig", "tbl", "eq", "code"):
            self.error.setText("Use letters, digits and _ . - (not a label prefix such as fig:)")
            return
        if key in self.taken:
            self.error.setText("Another reference already has the key %s" % key)
            return
        item = {k: v for k, v in self.item.items() if k not in ("id", "type", "author", "issued")}
        item["id"] = key
        item["type"] = self.type.currentText()
        people = []
        for line in self.authors.toPlainText().splitlines():
            line = line.strip()
            if not line:
                continue
            if "," in line:
                family, _, given = line.partition(",")
                people.append({"family": family.strip(), "given": given.strip()})
            else:
                people.append({"literal": line})
        if people:
            item["author"] = people
        for k, e in self.fields.items():
            if e.text().strip():
                item[k] = e.text().strip()
            else:
                item.pop(k, None)
        if self.year.text().strip().isdigit():
            item["issued"] = {"date-parts": [[int(self.year.text().strip())]]}
        self.item = {"id": item.pop("id"), "type": item.pop("type"), **item}
        self.accept()


class ReferencesDock(QWidget):
    """The document's reference list; citations use the keys."""

    addRequested = Signal()
    editRequested = Signal(int)
    removeRequested = Signal(int)
    importRequested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels(["Key", "Reference"])
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.doubleClicked.connect(lambda idx: self.editRequested.emit(idx.row()))
        buttons = QHBoxLayout()
        for text, sig in (("Add…", lambda: self.addRequested.emit()),
                          ("Edit…", lambda: self.table.currentRow() >= 0 and self.editRequested.emit(self.table.currentRow())),
                          ("Remove", lambda: self.table.currentRow() >= 0 and self.removeRequested.emit(self.table.currentRow())),
                          ("Import BibTeX…", lambda: self.importRequested.emit())):
            b = QPushButton(text)
            b.clicked.connect(sig)
            buttons.addWidget(b)
        buttons.addStretch(1)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.addWidget(self.table, 1)
        lay.addLayout(buttons)

    def load(self, library: List[Dict[str, Any]]) -> None:
        self.table.setRowCount(0)
        for it in library:
            r = self.table.rowCount()
            self.table.insertRow(r)
            self.table.setItem(r, 0, QTableWidgetItem(str(it.get("id"))))
            self.table.setItem(r, 1, QTableWidgetItem(short_reference(it)))
