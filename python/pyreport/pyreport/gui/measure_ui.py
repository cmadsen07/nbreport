"""Measurement tables and data files in the window."""

from __future__ import annotations

import base64
import mimetypes
import os
from typing import Any, Dict, List, Optional

from PySide6.QtCore import QObject
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout, QLabel,
    QLineEdit, QMessageBox, QPushButton, QSpinBox, QVBoxLayout,
)

from pyreport.app.datafiles import TOUCHSTONE, is_data_file
from pyreport.model import schema as S
from pyreport.model.measure import DEFAULT_ROLES, ROLE_NAMES, ROLES, SIGNOFF, new_table

DATA_FILTER = "Data files (*.csv *.txt *.tsv *.dat *.log *.xlsx *.xlsm *.s1p *.s2p *.s3p *.s4p);;All files (*)"
MAX_DATA = 200 * 1024 * 1024


class MeasurementDialog(QDialog):
    """New table: columns, rows, mode.  Existing table (*roles* given): column roles, mode, sign-off."""

    def __init__(self, roles: Optional[List[str]] = None, headers: Optional[List[str]] = None,
                 mode: str = "record", extra: Optional[Dict[str, str]] = None, parent=None):
        super().__init__(parent)
        self.new = roles is None
        self.setWindowTitle("New measurement table" if self.new else "Measurement table")
        lay = QVBoxLayout(self)
        self.role_boxes: List[QComboBox] = []
        self.checks: Dict[str, QCheckBox] = {}
        if self.new:
            box = QGroupBox("Columns")
            bl = QVBoxLayout(box)
            for role in ROLES:
                if role == "-":
                    continue
                c = QCheckBox(ROLE_NAMES[role])
                c.setChecked(role in DEFAULT_ROLES)
                self.checks[role] = c
                bl.addWidget(c)
            lay.addWidget(box)
            row = QHBoxLayout()
            row.addWidget(QLabel("Rows:"))
            self.rows = QSpinBox()
            self.rows.setRange(1, 500)
            self.rows.setValue(5)
            row.addWidget(self.rows)
            row.addStretch(1)
            lay.addLayout(row)
        else:
            box = QGroupBox("What each column holds")
            form = QFormLayout(box)
            for k, role in enumerate(roles):
                c = QComboBox()
                for r in ROLES:
                    c.addItem(ROLE_NAMES[r], r)
                c.setCurrentIndex(max(0, list(ROLES).index(role) if role in ROLES else len(ROLES) - 1))
                self.role_boxes.append(c)
                title = (headers[k] if headers and k < len(headers) and headers[k] else "Column %d" % (k + 1))
                form.addRow(title + ":", c)
            lay.addWidget(box)
        mrow = QHBoxLayout()
        mrow.addWidget(QLabel("Mode:"))
        self.mode = QComboBox()
        self.mode.addItem("Record (everything editable)", "record")
        self.mode.addItem("Protocol (only measured values and notes can be filled in)", "protocol")
        self.mode.setCurrentIndex(1 if mode == "protocol" else 0)
        mrow.addWidget(self.mode, 1)
        lay.addLayout(mrow)
        self.signoff: Dict[str, QLineEdit] = {}
        if not self.new:
            sbox = QGroupBox("Sign-off")
            sf = QFormLayout(sbox)
            for key, label in SIGNOFF:
                e = QLineEdit((extra or {}).get(key, ""))
                self.signoff[key] = e
                sf.addRow(label + ":", e)
            lay.addWidget(sbox)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)

    def chosen_roles(self) -> List[str]:
        if self.new:
            return [r for r in ROLES if r in self.checks and self.checks[r].isChecked()] or ["label", "measured"]
        return [c.currentData() for c in self.role_boxes]


class MeasureUI(QObject):
    def __init__(self, win):
        super().__init__(win)
        self.win = win
        win.editor.blockEdit.connect(self.edit_block)
        win.editor.fileDropped.connect(self.import_bytes)
        win.editor.outputAction.connect(self.output_action)
        menu = win.insert_menu
        before = next((a for a in menu.actions() if a.text().startswith("&Table")), None)
        for text, slot in (("&Measurement table\u2026", self.insert_table), ("&Data file\u2026", self.import_dialog)):
            a = QAction(text, win)
            a.triggered.connect(slot)
            menu.insertAction(before, a)

    # ------------------------------------------------------------ measurement tables
    def insert_table(self) -> None:
        dlg = MeasurementDialog(parent=self.win)
        if self.win._exec_dialog(dlg) != QDialog.DialogCode.Accepted:
            return
        node = new_table(dlg.chosen_roles(), dlg.rows.value())
        node["attrs"]["mode"] = dlg.mode.currentData()
        self.win.editor.insert(node)

    def edit_block(self, msg: Dict[str, Any]) -> None:
        if msg.get("kind") != "measurementTable":
            return
        attrs = msg.get("attrs") or {}
        block = self._block(attrs.get("id"))
        if block is None:
            return
        from pyreport.model.measure import header_texts, roles_of

        table = (block.get("content") or [{}])[0]
        headers = header_texts(table)
        dlg = MeasurementDialog(roles_of(block, len(headers)), headers, S.attrs_of(block)["mode"],
                                dict(S.attrs_of(block)["extra"]), self.win)
        if self.win._exec_dialog(dlg) != QDialog.DialogCode.Accepted:
            return
        extra = dict(S.attrs_of(block)["extra"])
        extra["roles"] = " ".join(dlg.chosen_roles())
        for key, e in dlg.signoff.items():
            if e.text().strip():
                extra[key] = e.text().strip()
            else:
                extra.pop(key, None)
        self.win.editor.command("setAttrsAt", pos=int(msg["pos"]), type="measurementTable",
                                attrs={"mode": dlg.mode.currentData(), "extra": extra})

    def output_action(self, msg: Dict[str, Any]) -> None:
        if msg.get("action") != "measurement":
            return
        stored = self.win.ctl.bundle.outputs.get(str(msg.get("block")))
        items = stored.data.get("items") if stored else None
        k = msg.get("index")
        if not items or not isinstance(k, int) or not 0 <= k < len(items) or items[k].get("type") != "table":
            return
        self.win.editor.command("insertAfterBlock", id=msg["block"], node=self.measurement_from_output(items[k]))

    @staticmethod
    def measurement_from_output(item: Dict[str, Any]) -> S.Node:
        """Freeze a table output into a measurement table (roles guessed from the column names)."""
        from pyreport.model.measure import guess_roles

        columns = [str(c) for c in item.get("columns") or []]
        rows = [[str(v) for v in r] for r in item.get("rows") or []]
        roles = guess_roles(columns)
        if "label" not in roles:  # the DataFrame index names the rows
            columns = ["Parameter"] + columns
            roles = ["label"] + roles
            rows = [[str(i)] + r for i, r in zip(item.get("index") or [], rows)]
        if "result" not in roles:
            columns.append("Result")
            roles.append("result")
            rows = [r + [""] for r in rows]

        def cell(kind, text):
            para = {"type": "paragraph"}
            if text:
                para["content"] = [S.text(text)]
            return {"type": kind, "attrs": {"align": None}, "content": [para]}

        table = {"type": "table", "content": [{"type": "tableRow", "content": [cell("tableHeader", c) for c in columns]}] +
                 [{"type": "tableRow", "content": [cell("tableCell", v) for v in r]} for r in rows]}
        return {"type": "measurementTable", "attrs": {"id": None, "mode": "record", "extra": {"roles": " ".join(roles)}},
                "content": [table, {"type": "caption"}]}

    def _block(self, bid: Optional[str]) -> Optional[S.Node]:
        for n in self.win.ctl.document.nodes():
            if n["type"] == "measurementTable" and S.attrs_of(n).get("id") == bid:
                return n
        return None

    # ------------------------------------------------------------ data files
    def import_dialog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self.win, "Insert data file", "", DATA_FILTER)
        if path:
            self.import_path(path)

    def import_path(self, path: str) -> None:
        try:
            if os.path.getsize(path) > MAX_DATA:
                raise OSError("the file is larger than %d MB" % (MAX_DATA // 2 ** 20))
            with open(path, "rb") as fh:
                data = fh.read()
        except OSError as exc:
            QMessageBox.warning(self.win, "Insert data file", "Could not read %s:\n%s" % (path, exc))
            return
        self.import_bytes(os.path.basename(path), data, path)

    def import_bytes(self, name: str, data: bytes, path: Optional[str] = None) -> None:
        """Store a data file and offer code (or a table) that uses it."""
        if not is_data_file(name):
            QMessageBox.information(self.win, "Insert data file",
                                    "%s is not a data file PyReport reads (CSV, text, Excel, Touchstone)." % name)
            return
        ext = name.rsplit(".", 1)[-1].lower()
        meta: Dict[str, Any] = {}
        rows = None
        if ext in ("csv", "txt", "tsv", "dat", "log"):
            got = self.ask_import(name, data, path)
            if got is None:
                return
            meta["import"], rows = got
        aid = self.win.ctl.bundle.assets.add(data, name, mimetypes.guess_type(name)[0] or "application/octet-stream",
                                             "data", meta)
        self.win.ctl.dirty_extra = True
        self.win._update_title()
        choice = self.ask_use(name, rows is not None, ext in ("xlsx", "xlsm"))
        if choice == "sheet":
            self.win.sheets.insert_bytes(name, data)
        elif choice == "code":
            self.win.editor.insert(self.code_for(name, ext))
        elif choice == "table" and rows is not None:
            self.win.editor.insert(self.table_for(rows, meta["import"]))
        self.win.statusBar().showMessage("Stored %s in the document: data(%r) reads it" % (name, name), 8000)

    def ask_import(self, name: str, data: bytes, path: Optional[str]):
        """The import wizard (PySheet's); returns (options, typed rows) or None."""
        import tempfile

        from pyshared.kernel.csvio import load_table

        from .import_dialog import CsvImportDialog

        tmp = None
        if path is None or not os.path.isfile(path):
            fd, tmp = tempfile.mkstemp(suffix="-" + name)
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
            path = tmp
        try:
            dlg = CsvImportDialog(path, self.win)
            if self.win._exec_dialog(dlg) != QDialog.DialogCode.Accepted:
                return None
            options = dlg.effective_options()
            rows, eff = load_table(path, options)
            return eff, rows
        finally:
            if tmp:
                try:
                    os.remove(tmp)
                except OSError:
                    pass

    def ask_use(self, name: str, can_table: bool, can_sheet: bool = False) -> str:
        box = QMessageBox(self.win)
        box.setWindowTitle("Data file stored")
        box.setText("%s is stored in the document. What should be inserted?" % name)
        code = box.addButton("Code that reads it", QMessageBox.ButtonRole.AcceptRole)
        table = box.addButton("A table of its values", QMessageBox.ButtonRole.ActionRole) if can_table else None
        sheet = box.addButton("A sheet figure", QMessageBox.ButtonRole.ActionRole) if can_sheet else None
        box.addButton("Nothing", QMessageBox.ButtonRole.RejectRole)
        self.win._exec_dialog(box)
        clicked = box.clickedButton()
        if sheet is not None and clicked is sheet:
            return "sheet"
        return "code" if clicked is code else "table" if table is not None and clicked is table else "none"

    @staticmethod
    def code_for(name: str, ext: str) -> S.Node:
        var = "".join(c if c.isalnum() else "_" for c in os.path.splitext(name)[0]).strip("_").lower() or "data"
        if var[0].isdigit():
            var = "d_" + var
        if TOUCHSTONE.match(ext):
            n = int(ext[1:-1])
            code = ('import numpy as np\nimport matplotlib\nmatplotlib.use("Agg")\nimport matplotlib.pyplot as plt\n\n'
                    '%s = touchstone(%r)\nfig, ax = plt.subplots(figsize=(6, 3))\n' % (var, name))
            pairs = [(0, 0)] if n == 1 else [(1, 0), (0, 0)]
            for i, j in pairs:
                code += 'ax.plot(%s.f / 1e9, 20 * np.log10(abs(%s.s[:, %d, %d])), label="S%d%d")\n' % (var, var, i, j, i + 1, j + 1)
            code += 'ax.set_xlabel("Frequency (GHz)"); ax.set_ylabel("dB"); ax.grid(True); ax.legend()'
        else:
            code = "%s = data(%r)\n%s.head()" % (var, name, var)
        return {"type": "codeBlock", "attrs": {**S.attrs_of({"type": "codeBlock"}), "language": "python"},
                "content": [{"type": "text", "text": code}]}

    @staticmethod
    def table_for(rows: List[List[Any]], options: Dict[str, Any], limit: int = 60) -> S.Node:
        def cell(kind, v):
            text = "" if v is None else str(v)
            para = {"type": "paragraph"}
            if text:
                para["content"] = [S.text(text)]
            return {"type": kind, "attrs": {"align": None}, "content": [para]}

        if options.get("header") and rows:
            header, body = rows[0], rows[1:limit + 1]
        else:
            header = ["Column %d" % (k + 1) for k in range(max(len(r) for r in rows) if rows else 1)]
            body = rows[:limit]
        width = len(header)
        trs = [{"type": "tableRow", "content": [cell("tableHeader", h) for h in header]}]
        for r in body:
            r = list(r) + [None] * (width - len(r))
            trs.append({"type": "tableRow", "content": [cell("tableCell", v) for v in r[:width]]})
        return {"type": "table", "content": trs}
