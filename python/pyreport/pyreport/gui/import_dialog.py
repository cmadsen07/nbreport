"""The CSV import wizard: encoding, delimiter, separators, header, skipped lines, dates and column types,
with a live preview of how the file will be read (``pyshared.kernel.csvio`` does the reading)."""

from __future__ import annotations

import datetime as dt
import os
from typing import Any, Dict

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from pyshared.kernel.csvio import COLUMN_TYPES, CsvError, convert_rows, decode_bytes, read_rows, sniff


def _col_letters(col: int) -> str:
    """0 -> 'A', 25 -> 'Z', 26 -> 'AA' (the preview's column headers)."""
    letters = []
    n = col + 1
    while n:
        n, rem = divmod(n - 1, 26)
        letters.append(chr(65 + rem))
    return "".join(reversed(letters))


def _preview_text(value: Any) -> str:
    """One line of text for a value in the preview table."""
    if isinstance(value, bool):
        return "True" if value else "False"
    if isinstance(value, float):
        return format(value, ".1f") if value.is_integer() and abs(value) < 1e15 else format(value, ".10g")
    if isinstance(value, dt.datetime):
        return value.isoformat(sep=" ", timespec="seconds" if value.microsecond == 0 else "auto")
    if isinstance(value, dt.date):
        return value.isoformat()
    text = str(value)
    return text.splitlines()[0] if text else text


PREVIEW_ROWS = 200
ENCODINGS = [("Detect automatically", None), ("UTF-8", "utf-8"), ("UTF-8 with BOM", "utf-8-sig"),
             ("Windows-1252 (Western)", "cp1252"), ("ISO-8859-1 (Latin-1)", "latin-1"), ("UTF-16", "utf-16")]
DELIMS = [("Detect", None), ("Comma  ,", ","), ("Semicolon  ;", ";"), ("Tab", "\t"), ("Pipe  |", "|"), ("Space", " "),
          ("Other…", "other")]
DECIMALS = [("Detect", None), ("Point  1.5", "."), ("Comma  1,5", ",")]
THOUSANDS = [("None", ""), ("Point  1.000", "."), ("Comma  1,000", ","), ("Space  1 000", " "), ("Apostrophe  1'000", "'")]
HEADERS = [("Detect", None), ("Yes – first row has column names", True), ("No", False)]
DATE_FORMATS = [("ISO 8601 (2026-11-12)", None), ("31.12.2026", "%d.%m.%Y"), ("31/12/2026", "%d/%m/%Y"),
                ("12/31/2026", "%m/%d/%Y"), ("31.12.2026 23:59", "%d.%m.%Y %H:%M"), ("31-12-2026", "%d-%m-%Y")]


class CsvImportDialog(QDialog):
    """Encoding, delimiter, decimal and thousands separators, header, skipped lines, dates and column
    types with a live preview.  The settings are stored with the file, so ``data(name)`` reads it the same way."""

    def __init__(self, path: str, parent=None):
        super().__init__(parent)
        self.path = path
        self.setWindowTitle("Import %s" % os.path.basename(path))
        self.resize(980, 680)
        with open(path, "rb") as fh:
            self._raw = fh.read(64 * 1024 * 1024)
        self.truncated = os.path.getsize(path) > len(self._raw)
        self.column_types: Dict[int, str] = {}
        layout = QVBoxLayout(self)

        opts = QGroupBox("File format")
        grid = QGridLayout(opts)
        self.encoding = self._combo(ENCODINGS)
        self.delimiter = self._combo(DELIMS)
        self.other_delim = QLineEdit()
        self.other_delim.setMaxLength(1)
        self.other_delim.setFixedWidth(40)
        self.other_delim.setVisible(False)
        self.decimal = self._combo(DECIMALS)
        self.thousands = self._combo(THOUSANDS)
        self.header = self._combo(HEADERS)
        self.skip = QSpinBox()
        self.skip.setRange(0, 10000)
        self.skip.setToolTip("Lines to skip before the data (e.g. instrument headers)")
        self.date_format = self._combo(DATE_FORMATS)
        delim_row = QHBoxLayout()
        delim_row.addWidget(self.delimiter, 1)
        delim_row.addWidget(self.other_delim)
        grid.addWidget(QLabel("Encoding:"), 0, 0)
        grid.addWidget(self.encoding, 0, 1)
        grid.addWidget(QLabel("Delimiter:"), 0, 2)
        grid.addLayout(delim_row, 0, 3)
        grid.addWidget(QLabel("Decimal separator:"), 1, 0)
        grid.addWidget(self.decimal, 1, 1)
        grid.addWidget(QLabel("Thousands separator:"), 1, 2)
        grid.addWidget(self.thousands, 1, 3)
        grid.addWidget(QLabel("Header row:"), 2, 0)
        grid.addWidget(self.header, 2, 1)
        grid.addWidget(QLabel("Skip lines at top:"), 2, 2)
        grid.addWidget(self.skip, 2, 3)
        grid.addWidget(QLabel("Dates:"), 3, 0)
        grid.addWidget(self.date_format, 3, 1)
        layout.addWidget(opts)

        self.info = QLabel("")
        self.info.setStyleSheet("color: #5f6368;")
        layout.addWidget(self.info)
        self.table = QTableWidget()
        self.table.verticalHeader().setDefaultSectionSize(22)
        layout.addWidget(self.table, 1)
        self.error = QLabel("")
        self.error.setStyleSheet("color: #c62828;")
        layout.addWidget(self.error)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Store in the document")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.ok_button = buttons.button(QDialogButtonBox.Ok)
        layout.addWidget(buttons)

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(150)
        self._timer.timeout.connect(self.refresh)
        for w in (self.encoding, self.delimiter, self.decimal, self.thousands, self.header, self.date_format):
            w.currentIndexChanged.connect(self._changed)
        self.skip.valueChanged.connect(self._changed)
        self.other_delim.textChanged.connect(self._changed)
        self.refresh()

    @staticmethod
    def _combo(items) -> QComboBox:
        box = QComboBox()
        for label, value in items:
            box.addItem(label, value)
        return box

    def _changed(self, *_):
        self.other_delim.setVisible(self.delimiter.currentData() == "other")
        self._timer.start()

    # ------------------------------------------------------------ options
    def options(self) -> Dict[str, Any]:
        delim = self.delimiter.currentData()
        if delim == "other":
            delim = self.other_delim.text() or None
        opts: Dict[str, Any] = {
            "encoding": self.encoding.currentData(),
            "delimiter": delim,
            "decimal": self.decimal.currentData(),
            "thousands": self.thousands.currentData(),
            "header": self.header.currentData(),
            "skip_rows": self.skip.value(),
            "date_format": self.date_format.currentData(),
            "column_types": {k: v for k, v in self.column_types.items() if v != "auto"},
        }
        return opts

    def effective_options(self) -> Dict[str, Any]:
        opts = self.options()
        text, enc = decode_bytes(self._raw, opts["encoding"])
        guessed = sniff(text, opts)
        for k, v in guessed.items():
            if opts.get(k) is None:
                opts[k] = v
        opts["encoding"] = enc
        return opts

    # ------------------------------------------------------------ preview
    def refresh(self) -> None:
        try:
            opts = self.effective_options()
            text, _ = decode_bytes(self._raw, opts["encoding"])
            rows = read_rows(text, dict(opts, max_rows=PREVIEW_ROWS))
            grid = convert_rows(rows, dict(opts, column_types={}))
        except (CsvError, UnicodeError, LookupError) as exc:
            self.error.setText(str(exc))
            self.ok_button.setEnabled(False)
            return
        self.error.setText("")
        self.ok_button.setEnabled(True)
        names = {"\t": "tab", " ": "space"}
        self.info.setText("Detected: delimiter %s, decimal '%s', encoding %s, header: %s.   Showing first %d rows%s." % (
            names.get(opts["delimiter"], "'%s'" % opts["delimiter"]), opts["decimal"], opts["encoding"],
            "yes" if opts["header"] else "no", len(grid), " (file truncated to 64 MB in the preview)" if self.truncated else ""))
        width = max((len(r) for r in grid), default=0)
        self.table.clear()
        self.table.setColumnCount(width)
        self.table.setRowCount(len(grid) + 1)
        self.table.setHorizontalHeaderLabels([_col_letters(c) for c in range(width)])
        self.table.setVerticalHeaderLabels(["type"] + [str(i + 1) for i in range(len(grid))])
        for c in range(width):
            box = QComboBox()
            for t in COLUMN_TYPES:
                box.addItem(t, t)
            box.setCurrentIndex(COLUMN_TYPES.index(self.column_types.get(c, "auto")))
            box.currentIndexChanged.connect(lambda _i, c=c, b=box: self._set_type(c, b.currentData()))
            self.table.setCellWidget(0, c, box)
        typed = convert_rows(rows, opts)
        skipped = sorted(c for c, t in self.column_types.items() if t == "skip")
        for r, row in enumerate(grid):
            shown = typed[r] if r < len(typed) else []
            # re-insert skipped columns as greyed-out raw text
            col_iter = iter(shown)
            for c in range(width):
                if c in skipped:
                    item = QTableWidgetItem(rows[r][c] if c < len(rows[r]) else "")
                    item.setForeground(QColor("#bdbdbd"))
                else:
                    v = next(col_iter, None)
                    item = QTableWidgetItem("" if v is None else _preview_text(v))
                    if opts["header"] and r == 0:
                        f = item.font()
                        f.setBold(True)
                        item.setFont(f)
                    elif isinstance(v, (int, float)) and not isinstance(v, bool):
                        item.setForeground(QColor("#0d47a1"))
                        item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                    elif v is not None and not isinstance(v, str):
                        item.setForeground(QColor("#1b5e20"))
                item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                self.table.setItem(r + 1, c, item)

    def _set_type(self, col: int, value: str) -> None:
        self.column_types[col] = value
        self._timer.start()
