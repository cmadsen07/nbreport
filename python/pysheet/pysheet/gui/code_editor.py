"""Python code editor widgets.

* :class:`PythonHighlighter` – syntax highlighting
* :class:`CodeEditor` – line numbers, indentation folding, auto-indent,
  block indent/dedent, comment toggling, autocomplete (live session +
  static fallback), go-to-line
* :class:`FindReplaceBar` – incremental search, regex/case/word, replace all
* :class:`CodePane` – editor + outline (function navigation) + find bar
"""

from __future__ import annotations

import keyword
import re
from typing import Callable, Dict, List, Optional, Tuple

from PySide6.QtCore import QRect, QRegularExpression, QSize, QStringListModel, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontDatabase,
    QFontMetrics,
    QKeySequence,
    QPainter,
    QPolygon,
    QShortcut,
    QSyntaxHighlighter,
    QTextCharFormat,
    QTextCursor,
    QTextDocument,
    QTextFormat,
)
from PySide6.QtCore import QPoint
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QCompleter,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QPlainTextDocumentLayout,
    QPlainTextEdit,
    QTextEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .code_analysis import defined_names, fold_regions, outline, static_completions

CompletionProvider = Callable[[str, Callable[[str, List[Tuple[str, str]]], None]], bool]


def mono_font() -> QFont:
    font = QFontDatabase.systemFont(QFontDatabase.FixedFont)
    font.setPointSize(max(font.pointSize(), 10))
    return font


def new_code_document(text: str = "", parent=None) -> QTextDocument:
    doc = QTextDocument(parent)
    doc.setDocumentLayout(QPlainTextDocumentLayout(doc))
    doc.setDefaultFont(mono_font())
    doc.setPlainText(text)
    doc._highlighter = PythonHighlighter(doc)  # keep alive with the document
    return doc


# ---------------------------------------------------------------------------
# Highlighting
# ---------------------------------------------------------------------------


class PythonHighlighter(QSyntaxHighlighter):
    def __init__(self, document):
        super().__init__(document)

        def fmt(color, bold=False, italic=False):
            f = QTextCharFormat()
            f.setForeground(QColor(color))
            if bold:
                f.setFontWeight(QFont.Bold)
            f.setFontItalic(italic)
            return f

        kw = r"\b(" + "|".join(keyword.kwlist) + r")\b"
        api = r"\b(cell|cells|sheet|workbook|spill|progress|self)\b"
        self.rules = [
            (re.compile(kw), fmt("#0033b3", bold=True)),
            (re.compile(api), fmt("#871094")),
            (re.compile(r"\b[0-9][0-9_]*(\.[0-9_]*)?([eE][+-]?[0-9]+)?j?\b"), fmt("#1750eb")),
            (re.compile(r"(?<=\bdef\s)\w+|(?<=\bclass\s)\w+"), fmt("#00627a", bold=True)),
            (re.compile(r"@[\w.]+"), fmt("#9e880d")),
        ]
        self.string_fmt = fmt("#067d17")
        self.comment_fmt = fmt("#8c8c8c", italic=True)

    def highlightBlock(self, text: str) -> None:
        for pattern, f in self.rules:
            for m in pattern.finditer(text):
                self.setFormat(m.start(), m.end() - m.start(), f)
        state = self.previousBlockState()
        i = 0
        if state in (1, 2):
            delim = "'''" if state == 1 else '"""'
            end = text.find(delim)
            if end < 0:
                self.setFormat(0, len(text), self.string_fmt)
                self.setCurrentBlockState(state)
                return
            self.setFormat(0, end + 3, self.string_fmt)
            i = end + 3
        self.setCurrentBlockState(0)
        while i < len(text):
            ch = text[i]
            if ch == "#":
                self.setFormat(i, len(text) - i, self.comment_fmt)
                return
            if ch in "'\"":
                triple = text[i:i + 3]
                if triple in ("'''", '"""'):
                    end = text.find(triple, i + 3)
                    if end < 0:
                        self.setFormat(i, len(text) - i, self.string_fmt)
                        self.setCurrentBlockState(1 if triple == "'''" else 2)
                        return
                    self.setFormat(i, end + 3 - i, self.string_fmt)
                    i = end + 3
                    continue
                j = i + 1
                while j < len(text) and text[j] != ch:
                    j += 2 if text[j] == "\\" else 1
                self.setFormat(i, j + 1 - i, self.string_fmt)
                i = j + 1
                continue
            i += 1


# ---------------------------------------------------------------------------
# Editor
# ---------------------------------------------------------------------------


class _Gutter(QWidget):
    def __init__(self, editor: "CodeEditor"):
        super().__init__(editor)
        self.editor = editor
        self.setCursor(Qt.ArrowCursor)

    def sizeHint(self):
        return QSize(self.editor.gutter_width(), 0)

    def paintEvent(self, event):
        self.editor.paint_gutter(event)

    def mousePressEvent(self, event):
        self.editor.gutter_clicked(event.position().y())


_KIND_MARK = {"function": "ƒ", "class": "C", "module": "M", "keyword": "k", "property": "p", "variable": "v"}


class CodeEditor(QPlainTextEdit):
    """Python editor with folding, completion and smart indentation."""

    runRequested = Signal()

    def __init__(self, parent=None, document: Optional[QTextDocument] = None):
        super().__init__(parent)
        if document is None:
            document = new_code_document("", self)
        self.setDocument(document)
        self.setFont(mono_font())
        self.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.setTabStopDistance(QFontMetrics(self.font()).horizontalAdvance(" ") * 4)
        self.gutter = _Gutter(self)
        self.folded: set = set()
        self._regions: Dict[int, int] = {}
        self.completion_provider: Optional[CompletionProvider] = None
        self.extra_names_provider: Optional[Callable[[], List[str]]] = None
        self._completion_token = None
        self.completer = QCompleter(self)
        self.completer.setWidget(self)
        self.completer.setCompletionMode(QCompleter.PopupCompletion)
        self.completer.setCaseSensitivity(Qt.CaseInsensitive)
        self.completer.setModel(QStringListModel(self.completer))
        self.completer.activated.connect(self._insert_completion)
        self._kinds: Dict[str, str] = {}
        self._regions_timer = QTimer(self)
        self._regions_timer.setSingleShot(True)
        self._regions_timer.setInterval(250)
        self._regions_timer.timeout.connect(self.recompute_regions)
        self.blockCountChanged.connect(lambda _: self._update_margins())
        self.updateRequest.connect(self._update_gutter)
        self.cursorPositionChanged.connect(self._highlight_line)
        self.textChanged.connect(self._regions_timer.start)
        self._update_margins()
        self.recompute_regions()
        self._search_selections: List[QTextEdit.ExtraSelection] = []

    # ---------------------------------------------------------- gutter
    def gutter_width(self) -> int:
        digits = len(str(max(1, self.blockCount())))
        return 22 + QFontMetrics(self.font()).horizontalAdvance("9") * max(3, digits)

    def _update_margins(self):
        self.setViewportMargins(self.gutter_width(), 0, 0, 0)

    def _update_gutter(self, rect, dy):
        if dy:
            self.gutter.scroll(0, dy)
        else:
            self.gutter.update(0, rect.y(), self.gutter.width(), rect.height())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        cr = self.contentsRect()
        self.gutter.setGeometry(QRect(cr.left(), cr.top(), self.gutter_width(), cr.height()))

    def paint_gutter(self, event):
        painter = QPainter(self.gutter)
        painter.fillRect(event.rect(), QColor("#f3f3f3"))
        block = self.firstVisibleBlock()
        number = block.blockNumber()
        top = round(self.blockBoundingGeometry(block).translated(self.contentOffset()).top())
        bottom = top + round(self.blockBoundingRect(block).height())
        fh = self.fontMetrics().height()
        width = self.gutter.width()
        current = self.textCursor().blockNumber()
        while block.isValid() and top <= event.rect().bottom():
            if block.isVisible() and bottom >= event.rect().top():
                painter.setPen(QColor("#202124") if number == current else QColor("#9e9e9e"))
                painter.drawText(0, top, width - 16, fh, Qt.AlignRight, str(number + 1))
                if number in self._regions:
                    self._draw_fold_marker(painter, width - 13, top + fh // 2, number in self.folded)
            block = block.next()
            top = bottom
            bottom = top + round(self.blockBoundingRect(block).height())
            number += 1

    @staticmethod
    def _draw_fold_marker(painter: QPainter, x: int, y: int, folded: bool):
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor("#757575"))
        if folded:
            pts = [QPoint(x, y - 4), QPoint(x + 6, y), QPoint(x, y + 4)]
        else:
            pts = [QPoint(x - 1, y - 2), QPoint(x + 7, y - 2), QPoint(x + 3, y + 3)]
        painter.drawPolygon(QPolygon(pts))

    def gutter_clicked(self, y: float) -> None:
        block = self.firstVisibleBlock()
        top = self.blockBoundingGeometry(block).translated(self.contentOffset()).top()
        while block.isValid():
            height = self.blockBoundingRect(block).height()
            if block.isVisible() and top <= y < top + height:
                if block.blockNumber() in self._regions:
                    self.toggle_fold(block.blockNumber())
                return
            if block.isVisible():
                top += height
            block = block.next()

    def _highlight_line(self):
        sel = QTextEdit.ExtraSelection()
        sel.format.setBackground(QColor("#fffbe6"))
        sel.format.setProperty(QTextFormat.FullWidthSelection, True)
        sel.cursor = self.textCursor()
        sel.cursor.clearSelection()
        self.setExtraSelections([sel] + self._search_selections)
        self.gutter.update()

    def set_search_selections(self, selections: List[QTextEdit.ExtraSelection]) -> None:
        self._search_selections = selections
        self._highlight_line()

    # --------------------------------------------------------- folding
    def lines(self) -> List[str]:
        return self.toPlainText().split("\n")

    def recompute_regions(self) -> None:
        self._regions = fold_regions(self.lines())
        stale = [n for n in self.folded if n not in self._regions]
        for n in stale:
            self.folded.discard(n)
        self._apply_visibility()

    def fold_regions(self) -> Dict[int, int]:
        return dict(self._regions)

    def toggle_fold(self, line: int) -> None:
        if line in self.folded:
            self.folded.discard(line)
        elif line in self._regions:
            self.folded.add(line)
            cur = self.textCursor().blockNumber()
            if line < cur <= self._regions[line]:
                c = self.textCursor()
                c.setPosition(self.document().findBlockByNumber(line).position())
                self.setTextCursor(c)
        self._apply_visibility()

    def fold_all(self) -> None:
        self.folded = set(self._regions)
        self._apply_visibility()

    def unfold_all(self) -> None:
        self.folded.clear()
        self._apply_visibility()

    def _hidden_lines(self) -> set:
        hidden = set()
        for start in self.folded:
            end = self._regions.get(start)
            if end is not None:
                hidden.update(range(start + 1, end + 1))
        return hidden

    def _apply_visibility(self) -> None:
        hidden = self._hidden_lines()
        doc = self.document()
        changed = False
        block = doc.firstBlock()
        while block.isValid():
            visible = block.blockNumber() not in hidden
            if block.isVisible() != visible:
                block.setVisible(visible)
                changed = True
            block = block.next()
        if changed:
            doc.markContentsDirty(0, doc.characterCount())
            self.viewport().update()
            self.updateGeometry()
        self.gutter.update()

    def reveal_line(self, line: int) -> None:
        for start in list(self.folded):
            end = self._regions.get(start, -1)
            if start < line <= end:
                self.folded.discard(start)
        self._apply_visibility()

    def go_to_line(self, line: int, column: int = 0) -> None:
        """Move to 1-based *line* (unfolding as needed) and centre it."""
        line = max(1, min(line, self.blockCount()))
        self.reveal_line(line - 1)
        block = self.document().findBlockByNumber(line - 1)
        cursor = QTextCursor(block)
        cursor.movePosition(QTextCursor.Right, QTextCursor.MoveAnchor, min(column, max(0, block.length() - 1)))
        self.setTextCursor(cursor)
        self.centerCursor()
        self.setFocus()

    def ask_go_to_line(self) -> None:
        line, ok = QInputDialog.getInt(self, "Go to line", "Line:", self.textCursor().blockNumber() + 1, 1, self.blockCount())
        if ok:
            self.go_to_line(line)

    # ------------------------------------------------------- editing
    def _selected_block_range(self) -> Tuple[int, int]:
        c = self.textCursor()
        start = self.document().findBlock(c.selectionStart()).blockNumber()
        end_block = self.document().findBlock(c.selectionEnd())
        end = end_block.blockNumber()
        if c.hasSelection() and c.selectionEnd() == end_block.position() and end > start:
            end -= 1
        return start, end

    def _edit_lines(self, fn: Callable[[str], str]) -> None:
        start, end = self._selected_block_range()
        cursor = self.textCursor()
        cursor.beginEditBlock()
        for n in range(start, end + 1):
            block = self.document().findBlockByNumber(n)
            new = fn(block.text())
            if new != block.text():
                c = QTextCursor(block)
                c.movePosition(QTextCursor.EndOfBlock, QTextCursor.KeepAnchor)
                c.insertText(new)
        cursor.endEditBlock()
        first = self.document().findBlockByNumber(start)
        last = self.document().findBlockByNumber(end)
        c = QTextCursor(first)
        c.setPosition(last.position() + last.length() - 1, QTextCursor.KeepAnchor)
        self.setTextCursor(c)

    def indent_selection(self) -> None:
        self._edit_lines(lambda t: ("    " + t) if t.strip() else t)

    def dedent_selection(self) -> None:
        def dedent(t):
            n = 0
            while n < 4 and n < len(t) and t[n] == " ":
                n += 1
            return t[n:]

        self._edit_lines(dedent)

    def toggle_comment(self) -> None:
        start, end = self._selected_block_range()
        texts = [self.document().findBlockByNumber(n).text() for n in range(start, end + 1)]
        code = [t for t in texts if t.strip()]
        uncomment = bool(code) and all(t.lstrip().startswith("#") for t in code)
        indent = min((len(t) - len(t.lstrip()) for t in code), default=0)

        def fn(t):
            if not t.strip():
                return t
            if uncomment:
                i = t.index("#")
                rest = t[i + 1:]
                return t[:i] + (rest[1:] if rest.startswith(" ") else rest)
            return t[:indent] + "# " + t[indent:]

        self._edit_lines(fn)

    def keyPressEvent(self, event):
        popup = self.completer.popup()
        key = event.key()
        mods = event.modifiers()
        if popup.isVisible() and key in (Qt.Key_Enter, Qt.Key_Return, Qt.Key_Escape, Qt.Key_Tab, Qt.Key_Backtab):
            event.ignore()
            if key == Qt.Key_Tab:
                idx = popup.currentIndex()
                if idx.isValid():
                    self._insert_completion(idx.data())
                popup.hide()
                event.accept()
            return
        if key == Qt.Key_Space and mods & Qt.ControlModifier:
            self.request_completion(force=True)
            return
        if key in (Qt.Key_Return, Qt.Key_Enter) and mods & Qt.ControlModifier:
            self.runRequested.emit()
            return
        if key == Qt.Key_Slash and mods & Qt.ControlModifier:
            self.toggle_comment()
            return
        if key == Qt.Key_Tab and not mods:
            if self.textCursor().hasSelection():
                self.indent_selection()
            else:
                col = self.textCursor().positionInBlock()
                self.insertPlainText(" " * (4 - col % 4))
            return
        if key == Qt.Key_Backtab:
            self.dedent_selection()
            return
        if key == Qt.Key_Backspace and not mods and not self.textCursor().hasSelection():
            c = self.textCursor()
            before = c.block().text()[: c.positionInBlock()]
            if before and not before.strip() and len(before) % 4 == 0:
                c.movePosition(QTextCursor.Left, QTextCursor.KeepAnchor, 4)
                c.removeSelectedText()
                return
        if key in (Qt.Key_Return, Qt.Key_Enter) and not (mods & ~Qt.KeypadModifier):
            line = self.textCursor().block().text()[: self.textCursor().positionInBlock()]
            indent = len(line) - len(line.lstrip(" "))
            stripped = line.split("#")[0].rstrip()
            if stripped.endswith(":"):
                indent += 4
            elif stripped.split() and stripped.split()[0] in ("return", "pass", "break", "continue", "raise"):
                indent = max(0, indent - 4)
            super().keyPressEvent(event)
            self.insertPlainText(" " * indent)
            return
        super().keyPressEvent(event)
        text = event.text()
        if popup.isVisible():
            if text and (text.isalnum() or text == "_") or key == Qt.Key_Backspace:
                self.request_completion()
            elif text:
                popup.hide()
            return
        if text == ".":
            self.request_completion()
        elif text and (text.isalnum() or text == "_"):
            prefix = self._current_word()
            if len(prefix) >= 3 and not prefix[0].isdigit():
                self.request_completion()

    # -------------------------------------------------------- completion
    def _text_before_cursor(self) -> str:
        c = self.textCursor()
        return c.block().text()[: c.positionInBlock()]

    def _current_word(self) -> str:
        m = re.search(r"[A-Za-z_][A-Za-z0-9_]*$", self._text_before_cursor())
        return m.group(0) if m else ""

    def _in_string_or_comment(self, text: str) -> bool:
        quote = None
        for i, ch in enumerate(text):
            if quote:
                if ch == quote and text[i - 1] != "\\":
                    quote = None
            elif ch in "'\"":
                quote = ch
            elif ch == "#":
                return True
        return quote is not None

    def request_completion(self, force: bool = False) -> None:
        text = self._text_before_cursor()
        if not force and self._in_string_or_comment(text):
            return
        token = (self.textCursor().position(), self.document().revision())
        self._completion_token = token

        def deliver(prefix: str, items: List[Tuple[str, str]], token=token, live=True):
            if token != self._completion_token:
                return
            if live and not items:
                self._show_static()
                return
            self._show_completions(prefix, items)

        provider_used = False
        if self.completion_provider is not None:
            try:
                provider_used = self.completion_provider(text, deliver)
            except Exception:
                provider_used = False
        if not provider_used:
            self._show_static()

    def _show_static(self) -> None:
        text = self._text_before_cursor()
        if re.search(r"\.\s*[A-Za-z0-9_]*$", text):
            self.completer.popup().hide()
            return
        prefix = self._current_word()
        extra = defined_names(self.toPlainText())
        if self.extra_names_provider is not None:
            try:
                extra = list(extra) + list(self.extra_names_provider())
            except Exception:
                pass
        self._show_completions(prefix, static_completions(prefix, extra))

    def _show_completions(self, prefix: str, items: List[Tuple[str, str]]) -> None:
        current = self._current_word() if not self._text_before_cursor().endswith(".") else ""
        if current != prefix and not current.startswith(prefix):
            prefix = current
        items = [(n, k) for n, k in items if n.lower().startswith(prefix.lower()) and n != prefix]
        if not items:
            self.completer.popup().hide()
            return
        self._kinds = dict(items)
        model: QStringListModel = self.completer.model()
        model.setStringList([n for n, _ in items])
        self.completer.setCompletionPrefix(prefix)
        popup = self.completer.popup()
        popup.setCurrentIndex(self.completer.completionModel().index(0, 0))
        rect = self.cursorRect()
        rect.setWidth(max(220, popup.sizeHintForColumn(0) + popup.verticalScrollBar().sizeHint().width() + 10))
        self.completer.complete(rect)

    def _insert_completion(self, name: str) -> None:
        prefix = self._current_word() if not self._text_before_cursor().endswith(".") else ""
        c = self.textCursor()
        c.movePosition(QTextCursor.Left, QTextCursor.KeepAnchor, len(prefix))
        c.insertText(name)
        self.setTextCursor(c)


# ---------------------------------------------------------------------------
# Find / replace
# ---------------------------------------------------------------------------


class FindReplaceBar(QWidget):
    def __init__(self, editor: CodeEditor, parent=None):
        super().__init__(parent)
        self.editor = editor
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.setSpacing(2)
        row1 = QHBoxLayout()
        self.find_edit = QLineEdit()
        self.find_edit.setPlaceholderText("Find")
        self.find_edit.textChanged.connect(self._refresh)
        self.find_edit.returnPressed.connect(self.find_next)
        self.case = QCheckBox("Aa")
        self.case.setToolTip("Match case")
        self.word = QCheckBox("W")
        self.word.setToolTip("Whole words")
        self.regex = QCheckBox(".*")
        self.regex.setToolTip("Regular expression")
        for cb in (self.case, self.word, self.regex):
            cb.toggled.connect(self._refresh)
        prev_btn = QToolButton()
        prev_btn.setText("↑")
        prev_btn.clicked.connect(self.find_prev)
        next_btn = QToolButton()
        next_btn.setText("↓")
        next_btn.clicked.connect(self.find_next)
        self.count = QLabel("")
        close = QToolButton()
        close.setText("✕")
        close.clicked.connect(self.close_bar)
        for w in (self.find_edit, self.case, self.word, self.regex, prev_btn, next_btn, self.count, close):
            row1.addWidget(w)
        row1.setStretch(0, 1)
        self.replace_row = QWidget()
        row2 = QHBoxLayout(self.replace_row)
        row2.setContentsMargins(0, 0, 0, 0)
        self.replace_edit = QLineEdit()
        self.replace_edit.setPlaceholderText("Replace")
        self.replace_edit.returnPressed.connect(self.replace_one)
        rep = QToolButton()
        rep.setText("Replace")
        rep.clicked.connect(self.replace_one)
        rep_all = QToolButton()
        rep_all.setText("All")
        rep_all.clicked.connect(self.replace_all)
        row2.addWidget(self.replace_edit, 1)
        row2.addWidget(rep)
        row2.addWidget(rep_all)
        layout.addLayout(row1)
        layout.addWidget(self.replace_row)
        self.hide()

    def open(self, replace: bool = False) -> None:
        sel = self.editor.textCursor().selectedText()
        if sel and " " not in sel:
            self.find_edit.setText(sel)
        self.replace_row.setVisible(replace)
        self.show()
        self.find_edit.setFocus()
        self.find_edit.selectAll()
        self._refresh()

    def close_bar(self) -> None:
        self.hide()
        self.editor.set_search_selections([])
        self.editor.setFocus()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.close_bar()
            return
        if event.key() in (Qt.Key_Return, Qt.Key_Enter) and event.modifiers() & Qt.ShiftModifier:
            self.find_prev()
            return
        super().keyPressEvent(event)

    def _pattern(self) -> Optional[QRegularExpression]:
        text = self.find_edit.text()
        if not text:
            return None
        pat = text if self.regex.isChecked() else QRegularExpression.escape(text)
        if self.word.isChecked():
            pat = r"\b" + pat + r"\b"
        rx = QRegularExpression(pat)
        if not self.case.isChecked():
            rx.setPatternOptions(QRegularExpression.CaseInsensitiveOption)
        return rx if rx.isValid() else None

    def matches(self) -> List[Tuple[int, int]]:
        rx = self._pattern()
        if rx is None:
            return []
        text = self.editor.toPlainText()
        out = []
        it = rx.globalMatch(text)
        while it.hasNext() and len(out) < 5000:
            m = it.next()
            if m.capturedLength() == 0:
                continue
            out.append((m.capturedStart(), m.capturedEnd()))
        return out

    def _refresh(self) -> None:
        if not self.isVisible():
            return
        found = self.matches()
        sels = []
        for start, end in found[:2000]:
            sel = QTextEdit.ExtraSelection()
            sel.format.setBackground(QColor("#ffe082"))
            c = QTextCursor(self.editor.document())
            c.setPosition(start)
            c.setPosition(end, QTextCursor.KeepAnchor)
            sel.cursor = c
            sels.append(sel)
        self.editor.set_search_selections(sels)
        if self._pattern() is None and self.find_edit.text():
            self.count.setText("invalid")
        else:
            self.count.setText("%d" % len(found) if self.find_edit.text() else "")

    def _select(self, span: Tuple[int, int]) -> None:
        line = self.editor.document().findBlock(span[0]).blockNumber()
        self.editor.reveal_line(line)
        c = self.editor.textCursor()
        c.setPosition(span[0])
        c.setPosition(span[1], QTextCursor.KeepAnchor)
        self.editor.setTextCursor(c)
        self.editor.centerCursor()

    def find_next(self) -> bool:
        found = self.matches()
        if not found:
            return False
        pos = self.editor.textCursor().selectionEnd()
        for span in found:
            if span[0] >= pos:
                self._select(span)
                return True
        self._select(found[0])
        return True

    def find_prev(self) -> bool:
        found = self.matches()
        if not found:
            return False
        pos = self.editor.textCursor().selectionStart()
        for span in reversed(found):
            if span[1] <= pos:
                self._select(span)
                return True
        self._select(found[-1])
        return True

    def _replacement(self, matched: str) -> str:
        if self.regex.isChecked():
            rx = self._pattern()
            m = rx.match(matched)
            out = self.replace_edit.text()
            for i in range(rx.captureCount(), -1, -1):
                out = out.replace("\\%d" % i, m.captured(i) or "")
            return out
        return self.replace_edit.text()

    def replace_one(self) -> None:
        c = self.editor.textCursor()
        sel = (c.selectionStart(), c.selectionEnd())
        if sel in self.matches():
            c.insertText(self._replacement(c.selectedText()))
            self.editor.setTextCursor(c)
        self.find_next()
        self._refresh()

    def replace_all(self) -> int:
        found = self.matches()
        if not found:
            return 0
        text = self.editor.toPlainText()
        cursor = QTextCursor(self.editor.document())
        cursor.beginEditBlock()
        for start, end in reversed(found):
            c = QTextCursor(self.editor.document())
            c.setPosition(start)
            c.setPosition(end, QTextCursor.KeepAnchor)
            c.insertText(self._replacement(text[start:end]))
        cursor.endEditBlock()
        self._refresh()
        self.count.setText("replaced %d" % len(found))
        return len(found)


# ---------------------------------------------------------------------------
# Pane: editor + outline + find bar
# ---------------------------------------------------------------------------


class CodePane(QWidget):
    """A code editor with function navigation and a find/replace bar."""

    def __init__(self, document: Optional[QTextDocument] = None, parent=None, toolbar_widgets=()):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.toolbar = QHBoxLayout()
        self.toolbar.setContentsMargins(4, 2, 4, 2)
        for w in toolbar_widgets:
            self.toolbar.addWidget(w)
        self.outline_box = QComboBox()
        self.outline_box.setMinimumContentsLength(18)
        self.outline_box.setToolTip("Go to function or class")
        self.outline_box.activated.connect(self._outline_activated)
        self.toolbar.addWidget(self.outline_box, 1)
        layout.addLayout(self.toolbar)
        self.editor = CodeEditor(self, document)
        self.find_bar = FindReplaceBar(self.editor, self)
        layout.addWidget(self.editor, 1)
        layout.addWidget(self.find_bar)
        self._outline_timer = QTimer(self)
        self._outline_timer.setSingleShot(True)
        self._outline_timer.setInterval(400)
        self._outline_timer.timeout.connect(self.refresh_outline)
        self.editor.textChanged.connect(self._outline_timer.start)
        self.editor.cursorPositionChanged.connect(self._sync_outline)
        for seq, fn in (("Ctrl+F", lambda: self.find_bar.open(False)), ("Ctrl+H", lambda: self.find_bar.open(True)),
                        ("Ctrl+G", self.editor.ask_go_to_line), ("F3", self.find_bar.find_next),
                        ("Shift+F3", self.find_bar.find_prev), ("Ctrl+Shift+[", self._fold_current),
                        ("Ctrl+Shift+]", self._unfold_current), ("Ctrl+K, Ctrl+0", self.editor.fold_all),
                        ("Ctrl+K, Ctrl+J", self.editor.unfold_all)):
            sc = QShortcut(QKeySequence(seq), self)
            sc.setContext(Qt.WidgetWithChildrenShortcut)
            sc.activated.connect(fn)
        self.refresh_outline()

    def set_document(self, document: QTextDocument) -> None:
        self.editor.setDocument(document)
        self.editor.setFont(mono_font())
        self.editor.folded.clear()
        self.editor.recompute_regions()
        self.refresh_outline()

    def refresh_outline(self) -> None:
        items = outline(self.editor.lines())
        self._items = items
        self.outline_box.blockSignals(True)
        self.outline_box.clear()
        self.outline_box.addItem("(top level)" if items else "(no functions)", -1)
        for it in items:
            icon = "Ⓒ " if it.kind == "class" else "ƒ "
            self.outline_box.addItem("    " * it.depth + icon + it.name, it.line)
        self.outline_box.blockSignals(False)
        self._sync_outline()

    def _sync_outline(self) -> None:
        line = self.editor.textCursor().blockNumber()
        best = 0
        for i, it in enumerate(getattr(self, "_items", [])):
            if it.line <= line:
                best = i + 1
        self.outline_box.blockSignals(True)
        self.outline_box.setCurrentIndex(best)
        self.outline_box.blockSignals(False)

    def _outline_activated(self, index: int) -> None:
        line = self.outline_box.itemData(index)
        if line is not None and line >= 0:
            self.editor.go_to_line(line + 1)

    def _fold_current(self) -> None:
        line = self.editor.textCursor().blockNumber()
        regions = self.editor.fold_regions()
        candidates = [s for s, e in regions.items() if s <= line <= e]
        if candidates:
            start = max(candidates)
            if start not in self.editor.folded:
                self.editor.toggle_fold(start)

    def _unfold_current(self) -> None:
        line = self.editor.textCursor().blockNumber()
        if line in self.editor.folded:
            self.editor.toggle_fold(line)
