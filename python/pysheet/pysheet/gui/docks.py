"""Formula bar and cell-details panel."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from pysheet.core.cell import CellType
from pysheet.core.formatting import expanded
from pysheet.kernel.addressing import format_cell, format_range

from .code_analysis import find_location
from .code_editor import PythonHighlighter, mono_font


# ---------------------------------------------------------------------------
# Formula bar
# ---------------------------------------------------------------------------


class FormulaBar(QWidget):
    committed = Signal(str)
    committed_fill = Signal(str)   # Ctrl+Enter: into every selected cell
    navigate = Signal(str)
    cancelled = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        self.address = QLineEdit()
        self.address.setFixedWidth(110)
        self.address.setPlaceholderText("A1")
        self.address.returnPressed.connect(lambda: self.navigate.emit(self.address.text()))
        self.kind = QLabel("")
        self.kind.setMinimumWidth(70)
        self.kind.setStyleSheet("color: #5f6368;")
        self.editor = _BarEditor(self)
        self.editor.setFont(mono_font())
        self.editor.commit.connect(lambda: self.committed.emit(self.editor.toPlainText()))
        self.editor.commit_fill.connect(lambda: self.committed_fill.emit(self.editor.toPlainText()))
        self.editor.cancel.connect(self.cancelled.emit)
        layout.addWidget(self.address)
        layout.addWidget(self.kind)
        layout.addWidget(self.editor, 1)

    def show_cell(self, address: str, kind_label: str, text: str) -> None:
        self.address.setText(address)
        self.kind.setText(kind_label)
        if not self.editor.hasFocus():
            self.editor.set_text(text)


class _BarEditor(QPlainTextEdit):
    commit = Signal()
    commit_fill = Signal()
    cancel = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.textChanged.connect(self._fit)
        self.highlighter = PythonHighlighter(self.document())
        self.expand_mode = "editing"   # "always" | "editing" | "never"
        self._fit()

    def set_text(self, text: str) -> None:
        self.blockSignals(True)
        self.setPlainText(text)
        self.blockSignals(False)
        self._fit()

    def set_expand_mode(self, mode: str) -> None:
        self.expand_mode = mode if mode in ("always", "editing", "never") else "editing"
        self._fit()

    def _fit(self):
        total = self.document().blockCount()
        grow = self.expand_mode == "always" or (self.expand_mode == "editing" and self.hasFocus())
        lines = max(1, min(8, total)) if grow else 1
        self.setFixedHeight(QFontMetrics(self.font()).lineSpacing() * lines + 12)
        self.setToolTip("" if lines >= min(8, total) else
                        "%d lines \u2013 click to edit (Preferences: formula bar growth)" % total)

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self._fit()

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self._fit()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            if event.modifiers() & Qt.ControlModifier:
                self.commit_fill.emit()
                return
            if event.modifiers() & (Qt.AltModifier | Qt.ShiftModifier):
                self.insertPlainText("\n")
                return
            self.commit.emit()
            return
        if event.key() == Qt.Key_Escape:
            self.cancel.emit()
            return
        super().keyPressEvent(event)


# ---------------------------------------------------------------------------
# Details
# ---------------------------------------------------------------------------


class DetailsPanel(QPlainTextEdit):
    locationActivated = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setReadOnly(True)
        self.setFont(mono_font())
        self.setToolTip("Double-click a traceback line to jump to the code")

    def mouseDoubleClickEvent(self, event):
        loc = find_location(self.cursorForPosition(event.position().toPoint()).block().text())
        if loc is not None:
            self.locationActivated.emit(loc)
            return
        super().mouseDoubleClickEvent(event)

    def show_cell(self, wb, engine, key) -> None:
        sid, r, c = key
        sheet = wb.sheet(sid)
        cell = sheet.get(r, c)
        lines = ["%s!%s" % (sheet.name, format_cell(r, c))]
        if cell is None or cell.is_blank:
            has, value = sheet.display_value(r, c)
            if has:
                anchor = sheet.spill_owner.get((r, c))
                lines.append("Spilled from %s" % format_cell(*anchor))
                lines.append("")
                lines.append(expanded(value))
            else:
                lines.append("(empty)")
            self.setPlainText("\n".join(lines))
            return
        lines.append("Type: %s" % cell.kind.value + ("   [parallel]" if cell.flags and cell.flags.get("parallel") else ""))
        if cell.kind is CellType.FORMULA:
            lines.append("State: %s" % cell.state.value)
            deps = engine.graph.deps(key)
            if deps is not None and (deps.cells or deps.ranges):
                reads = [format_cell(k[1], k[2]) if k[0] == sid else "%s!%s" % (wb.sheet(k[0]).name, format_cell(k[1], k[2]))
                         for k in sorted(deps.cells) if k[0] in {s.id for s in wb.sheets}]
                reads += [format_range(*rg[1:]) if rg[0] == sid else "%s!%s" % (wb.sheet(rg[0]).name, format_range(*rg[1:]))
                          for rg in deps.ranges if rg[0] in {s.id for s in wb.sheets}]
                lines.append("Reads: " + ", ".join(reads[:50]) + (" …" if len(reads) > 50 else ""))
            readers = sorted(engine.graph.readers_of(key))
            if readers:
                lines.append("Used by: " + ", ".join(format_cell(k[1], k[2]) if k[0] == sid else "%s!%s" % (wb.sheet(k[0]).name, format_cell(k[1], k[2])) for k in readers[:50]))
        if cell.kind in (CellType.FORMULA, CellType.SCRIPT, CellType.LATEX):
            lines.append("")
            lines.append("Source:")
            lines.append(cell.source or "")
        if cell.kind is CellType.FORMULA and cell.error is not None:
            lines.append("")
            lines.append("Error: %s" % cell.error.get("message", ""))
            if cell.error.get("hint"):
                lines.append("")
                lines.append(cell.error["hint"])
            if cell.error.get("traceback"):
                lines.append("")
                lines.append(cell.error["traceback"])
        elif cell.kind in (CellType.FORMULA, CellType.VALUE) and cell.value is not None:
            lines.append("")
            lines.append("Value (%s):" % type(cell.value).__name__)
            lines.append(expanded(cell.value))
        self.setPlainText("\n".join(lines))


class DetailsView(QWidget):
    """Cell details: text summary plus a rich preview (chart image, LaTeX
    rendering, table view of arrays / DataFrames)."""

    locationActivated = Signal(object)
    openViewer = Signal(object)  # key

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        split = QSplitter(Qt.Vertical)
        self.text = DetailsPanel()
        self.text.locationActivated.connect(self.locationActivated.emit)
        self.preview = QStackedWidget()
        self.image_label = QLabel()
        self.image_label.setAlignment(Qt.AlignCenter)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.image_label)
        from .data_viewer import DataPreview

        self.table = DataPreview()
        table_page = QWidget()
        tl = QVBoxLayout(table_page)
        tl.setContentsMargins(0, 0, 0, 0)
        tl.addWidget(self.table, 1)
        self.open_btn = QPushButton("Open in window")
        self.open_btn.clicked.connect(lambda: self._key is not None and self.openViewer.emit(self._key))
        tl.addWidget(self.open_btn)
        self.preview.addWidget(QWidget())  # 0: nothing
        self.preview.addWidget(scroll)     # 1: image
        self.preview.addWidget(table_page)  # 2: table
        split.addWidget(self.text)
        split.addWidget(self.preview)
        split.setSizes([200, 260])
        layout.addWidget(split)
        self._key = None

    def toPlainText(self) -> str:
        return self.text.toPlainText()

    def show_cell(self, wb, engine, key) -> None:
        from PySide6.QtGui import QPixmap

        from pysheet.core.charts import is_image

        from .data_viewer import is_tabular
        from .images import to_qimage
        from pyshared.gui.latex import render_latex

        self._key = key
        self.text.show_cell(wb, engine, key)
        cell = wb.cell(key)
        sheet = wb.sheet(key[0])
        value = cell.value if cell is not None and not cell.is_blank else sheet.display_value(key[1], key[2])[1]
        if cell is not None and cell.kind is CellType.LATEX:
            image, error = render_latex(cell.source or "", 16.0)
            if image is not None:
                self.image_label.setPixmap(QPixmap.fromImage(image))
                self.preview.setCurrentIndex(1)
                return
        if cell is not None and cell.error is None and is_image(value):
            image = to_qimage(value)
            if image is not None:
                self.image_label.setPixmap(QPixmap.fromImage(image))
                self.preview.setCurrentIndex(1)
                return
        if value is not None and is_tabular(value) and not isinstance(value, str):
            self.table.set_value(value)
            self.preview.setCurrentIndex(2)
            return
        self.preview.setCurrentIndex(0)
