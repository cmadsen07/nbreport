"""Table previews for NumPy arrays, Pandas DataFrames/Series and nested lists."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QHeaderView, QLabel, QTableView, QVBoxLayout, QWidget

from pysheet.core.formatting import compact
from pyshared.kernel.values import OpaqueValue


def is_tabular(value: Any) -> bool:
    root = type(value).__module__.partition(".")[0]
    if root == "pandas":
        import pandas as pd

        return isinstance(value, (pd.DataFrame, pd.Series))
    if root == "numpy":
        import numpy as np

        return isinstance(value, np.ndarray) and value.ndim >= 1
    if isinstance(value, (list, tuple)) and value and len(value) <= 10_000_000:
        return True
    return False


def describe(value: Any) -> str:
    root = type(value).__module__.partition(".")[0]
    if root == "pandas":
        import pandas as pd

        if isinstance(value, pd.DataFrame):
            dtypes = ", ".join("%s: %s" % (c, t) for c, t in list(value.dtypes.items())[:12])
            more = " …" if value.shape[1] > 12 else ""
            return "DataFrame %d rows × %d columns   (%s%s)" % (value.shape[0], value.shape[1], dtypes, more)
        if isinstance(value, pd.Series):
            return "Series %r, %d values, dtype %s" % (value.name, len(value), value.dtype)
    if root == "numpy":
        extra = ""
        if value.ndim > 2:
            extra = "   (showing [%s, :, :] as a %d×%d table)" % (", ".join("0" for _ in range(value.ndim - 2)),
                                                                    value.shape[-2], value.shape[-1])
        return "ndarray shape %s, dtype %s%s" % (value.shape, value.dtype, extra)
    return "%s with %d items" % (type(value).__name__, len(value))


class ValueTableModel(QAbstractTableModel):
    """Read-only, lazily formatted table over a tabular Python value."""

    def __init__(self, value: Any, parent=None):
        super().__init__(parent)
        self.kind = "list"
        self.value = value
        root = type(value).__module__.partition(".")[0]
        if root == "pandas":
            import pandas as pd

            if isinstance(value, pd.Series):
                value = value.to_frame()
            self.kind = "frame"
            self.value = value
        elif root == "numpy":
            arr = value
            while arr.ndim > 2:
                arr = arr[0]
            self.kind = "array"
            self.value = arr
        else:
            rows = list(value)
            self.kind = "rows" if rows and all(isinstance(r, (list, tuple)) for r in rows) else "list"
            self.value = rows

    def rowCount(self, parent=QModelIndex()):
        if parent.isValid():
            return 0
        if self.kind == "frame":
            return self.value.shape[0]
        if self.kind == "array":
            return self.value.shape[0]
        return len(self.value)

    def columnCount(self, parent=QModelIndex()):
        if parent.isValid():
            return 0
        if self.kind == "frame":
            return self.value.shape[1]
        if self.kind == "array":
            return 1 if self.value.ndim == 1 else self.value.shape[1]
        if self.kind == "rows":
            return max((len(r) for r in self.value[:10000]), default=0)
        return 1

    def _cell(self, r: int, c: int) -> Any:
        if self.kind == "frame":
            return self.value.iat[r, c]
        if self.kind == "array":
            return self.value[r] if self.value.ndim == 1 else self.value[r, c]
        if self.kind == "rows":
            row = self.value[r]
            return row[c] if c < len(row) else None
        return self.value[r]

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        if role == Qt.DisplayRole:
            v = self._cell(index.row(), index.column())
            if isinstance(v, OpaqueValue):
                return v.repr_text
            return compact(v)
        if role == Qt.TextAlignmentRole:
            v = self._cell(index.row(), index.column())
            numeric = isinstance(v, (int, float)) or (type(v).__module__ == "numpy" and getattr(v, "dtype", None) is not None
                                                     and v.dtype.kind in "iufc")
            return int((Qt.AlignRight if numeric else Qt.AlignLeft) | Qt.AlignVCenter)
        if role == Qt.ForegroundRole:
            v = self._cell(index.row(), index.column())
            if v is None or (isinstance(v, float) and v != v):
                return QColor("#9e9e9e")
        return None

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if role != Qt.DisplayRole:
            return None
        if self.kind == "frame":
            labels = self.value.columns if orientation == Qt.Horizontal else self.value.index
            try:
                return str(labels[section])
            except IndexError:
                return None
        return str(section)


class DataPreview(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.info = QLabel("")
        self.info.setWordWrap(True)
        self.info.setStyleSheet("color: #5f6368; padding: 2px 4px;")
        self.table = QTableView()
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.table.verticalHeader().setDefaultSectionSize(22)
        layout.addWidget(self.info)
        layout.addWidget(self.table, 1)

    def set_value(self, value: Any) -> None:
        old = self.table.model()
        self.table.setModel(ValueTableModel(value, self.table))
        if old is not None:
            old.deleteLater()
        self.info.setText(describe(value))


class DataViewerWindow(QWidget):
    """Separate window showing a full value (scrolls through large frames lazily)."""

    def __init__(self, title: str, value: Any, parent=None):
        super().__init__(parent, Qt.Window)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setWindowTitle(title)
        layout = QVBoxLayout(self)
        self.preview = DataPreview()
        self.preview.set_value(value)
        layout.addWidget(self.preview)
        self.resize(820, 560)

