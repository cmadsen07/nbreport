"""Format → Conditional formatting: manage a sheet's rules."""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from pysheet.core.condformat import RuleError, describe, normalize_rules

# (label, needs value 1, needs value 2, code template, blanks)
PRESETS = [
    ("Custom Python condition", False, False, None, False),
    ("Greater than", True, False, "value > {a}", False),
    ("Greater than or equal to", True, False, "value >= {a}", False),
    ("Less than", True, False, "value < {a}", False),
    ("Less than or equal to", True, False, "value <= {a}", False),
    ("Between", True, True, "{a} <= value <= {b}", False),
    ("Not between", True, True, "not ({a} <= value <= {b})", False),
    ("Equal to", True, False, "value == {a}", False),
    ("Not equal to", True, False, "value != {a}", False),
    ("Text contains", True, False, "isinstance(value, str) and {a} in value", False),
    ("Is an error", False, False, "error", False),
    ("Is blank", False, False, "value is None and not error", True),
]

COLORS = [("#f4c7c3", "Light red"), ("#fce8b2", "Light yellow"), ("#b7e1cd", "Light green"),
          ("#c9daf8", "Light blue"), ("#d9d2e9", "Light purple")]

HELP = ("The condition is Python. Names: value, row, col, address, error, plus everything formulas can use "
        "(cell(\"$B$1\"), your definitions...). True applies the formatting below; a dict such as "
        "{\"background\": \"#ff0000\"} applies that instead (e.g. computed colours). Blank cells are skipped "
        "unless \"Apply to blank cells\" is ticked.")


def _literal(text: str) -> str:
    """A preset value typed by the user -> Python literal (numbers stay numbers;
    references like B1 or $B$1 become cell("$B$1"))."""
    import re

    t = text.strip()
    if not t:
        return "None"
    try:
        float(t.replace(",", "."))
        return t.replace(",", ".") if "," in t and "." not in t else t
    except ValueError:
        pass
    if re.fullmatch(r"\$?[A-Za-z]{1,3}\$?[0-9]{1,7}", t) or re.fullmatch(r"[^!]+![$A-Za-z0-9]+", t):
        return 'cell("%s")' % t
    if t.startswith(("cell(", "'", '"')):
        return t
    return json.dumps(t)


class ColorButton(QPushButton):
    def __init__(self, title: str, parent=None):
        super().__init__(parent)
        self.title = title
        self._color: Optional[str] = None
        self.clicked.connect(self._pick)
        self.set_color(None)

    def color(self) -> Optional[str]:
        return self._color

    def set_color(self, color: Optional[str]) -> None:
        self._color = color.lower() if color else None
        if self._color:
            self.setText(self._color)
            text = "#000000" if QColor(self._color).lightness() > 128 else "#ffffff"
            self.setStyleSheet("QPushButton { background: %s; color: %s; }" % (self._color, text))
        else:
            self.setText("none")
            self.setStyleSheet("")

    def _pick(self) -> None:
        color = QColorDialog.getColor(QColor(self._color or "#ffffff"), self, self.title)
        if color.isValid():
            self.set_color(color.name())
            self.parent_changed()

    def parent_changed(self) -> None:
        dlg = self.window()
        if hasattr(dlg, "_editor_changed"):
            dlg._editor_changed()


class ConditionalFormatDialog(QDialog):
    def __init__(self, rules: List[Dict[str, Any]], default_range: str, errors: Dict[str, str], parent=None,
                 sheet_name: str = ""):
        super().__init__(parent)
        self.setWindowTitle("Conditional formatting – %s" % sheet_name if sheet_name else "Conditional formatting")
        self.resize(860, 560)
        self.rules: List[Dict[str, Any]] = [dict(r, style=dict(r.get("style") or {})) for r in rules]
        self.default_range = default_range
        self.errors = errors
        self._loading = False

        root = QHBoxLayout(self)
        left = QVBoxLayout()
        left.addWidget(QLabel("Rules (first has priority):"))
        self.list = QListWidget()
        self.list.currentRowChanged.connect(self._load_current)
        left.addWidget(self.list, 1)
        row = QHBoxLayout()
        self.btn_new = QPushButton("New rule")
        self.btn_new.clicked.connect(self.new_rule)
        self.btn_delete = QPushButton("Delete")
        self.btn_delete.clicked.connect(self.delete_rule)
        self.btn_up = QPushButton("↑")
        self.btn_up.setToolTip("Higher priority")
        self.btn_up.clicked.connect(lambda: self.move_rule(-1))
        self.btn_down = QPushButton("↓")
        self.btn_down.setToolTip("Lower priority")
        self.btn_down.clicked.connect(lambda: self.move_rule(1))
        for b in (self.btn_new, self.btn_delete, self.btn_up, self.btn_down):
            row.addWidget(b)
        left.addLayout(row)
        root.addLayout(left, 2)

        self.editor = QWidget()
        form = QFormLayout(self.editor)
        self.range_edit = QLineEdit()
        self.range_edit.setPlaceholderText("e.g. B2:B20")
        form.addRow("Applies to:", self.range_edit)
        self.preset = QComboBox()
        for label, *_ in PRESETS:
            self.preset.addItem(label)
        form.addRow("Format cells when:", self.preset)
        values = QHBoxLayout()
        self.value_a = QLineEdit()
        self.value_a.setPlaceholderText("value, text or cell such as $B$1")
        self.value_b = QLineEdit()
        self.and_label = QLabel("and")
        values.addWidget(self.value_a)
        values.addWidget(self.and_label)
        values.addWidget(self.value_b)
        form.addRow("", values)
        self.code = QPlainTextEdit()
        font = QFont("Consolas")
        font.setStyleHint(QFont.Monospace)
        self.code.setFont(font)
        self.code.setFixedHeight(84)
        self.code.setPlaceholderText("value > 3")
        form.addRow("Python condition:", self.code)
        help_label = QLabel(HELP)
        help_label.setWordWrap(True)
        help_label.setStyleSheet("color: #5f6368;")
        form.addRow("", help_label)

        style_box = QGroupBox("Formatting")
        sform = QFormLayout(style_box)
        fill_row = QHBoxLayout()
        self.background = ColorButton("Fill colour")
        fill_row.addWidget(self.background)
        for color, name in COLORS:
            b = QPushButton()
            b.setFixedSize(22, 22)
            b.setToolTip(name)
            b.setStyleSheet("QPushButton { background: %s; border: 1px solid #9aa0a6; }" % color)
            b.clicked.connect(lambda _=False, c=color: (self.background.set_color(c), self._editor_changed()))
            fill_row.addWidget(b)
        fill_row.addStretch(1)
        sform.addRow("Fill:", fill_row)
        self.color = ColorButton("Text colour")
        sform.addRow("Text colour:", self.color)
        flags = QHBoxLayout()
        self.bold = QCheckBox("Bold")
        self.italic = QCheckBox("Italic")
        self.underline = QCheckBox("Underline")
        for w in (self.bold, self.italic, self.underline):
            flags.addWidget(w)
        flags.addStretch(1)
        sform.addRow("", flags)
        self.number_format = QLineEdit()
        self.number_format.setPlaceholderText("optional, e.g. .2f or ,.0f")
        sform.addRow("Number format:", self.number_format)
        self.preview = QLabel("  AaBbCc 123  ")
        self.preview.setAutoFillBackground(True)
        sform.addRow("Preview:", self.preview)
        form.addRow(style_box)
        self.stop = QCheckBox("Stop if true (later rules do not apply to these cells)")
        self.blanks = QCheckBox("Apply to blank cells")
        form.addRow("", self.stop)
        form.addRow("", self.blanks)
        self.error_label = QLabel()
        self.error_label.setWordWrap(True)
        self.error_label.setStyleSheet("color: #d93025;")
        form.addRow("", self.error_label)

        right = QVBoxLayout()
        right.addWidget(self.editor, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        right.addWidget(buttons)
        root.addLayout(right, 3)

        for w in (self.range_edit, self.value_a, self.value_b, self.number_format):
            w.textChanged.connect(self._editor_changed)
        self.code.textChanged.connect(self._code_typed)
        self.preset.currentIndexChanged.connect(self._preset_changed)
        for w in (self.bold, self.italic, self.underline, self.stop, self.blanks):
            w.toggled.connect(self._editor_changed)

        self._refresh_list()
        if self.rules:
            self.list.setCurrentRow(0)
        else:
            self.new_rule()

    # ---------------------------------------------------------------- list
    def _refresh_list(self) -> None:
        current = self.list.currentRow()
        self.list.blockSignals(True)
        self.list.clear()
        for rule in self.rules:
            text = "%s   %s" % (rule.get("range") or "?", describe(rule) if rule.get("code") else "(no condition)")
            if rule.get("id") in self.errors:
                text = "⚠ " + text
            item = QListWidgetItem(text)
            bg = (rule.get("style") or {}).get("background")
            if bg:
                item.setBackground(QColor(bg))
            fg = (rule.get("style") or {}).get("color")
            if fg:
                item.setForeground(QColor(fg))
            self.list.addItem(item)
        self.list.blockSignals(False)
        if 0 <= current < self.list.count():
            self.list.setCurrentRow(current)
        self.editor.setEnabled(bool(self.rules))
        self.btn_delete.setEnabled(bool(self.rules))

    def new_rule(self) -> None:
        self.rules.append({"range": self.default_range, "code": "", "style": {"background": COLORS[0][0]},
                           "stop": False, "blanks": False, "_preset": 1})
        self._refresh_list()
        self.list.setCurrentRow(len(self.rules) - 1)
        self.value_a.setFocus()

    def delete_rule(self) -> None:
        row = self.list.currentRow()
        if 0 <= row < len(self.rules):
            del self.rules[row]
            self._refresh_list()
            self.list.setCurrentRow(min(row, len(self.rules) - 1))
            if not self.rules:
                self._load_current(-1)

    def move_rule(self, delta: int) -> None:
        row = self.list.currentRow()
        new = row + delta
        if 0 <= row < len(self.rules) and 0 <= new < len(self.rules):
            self.rules[row], self.rules[new] = self.rules[new], self.rules[row]
            self._refresh_list()
            self.list.setCurrentRow(new)

    # -------------------------------------------------------------- editor
    def _current(self) -> Optional[Dict[str, Any]]:
        row = self.list.currentRow()
        return self.rules[row] if 0 <= row < len(self.rules) else None

    def _load_current(self, row: int) -> None:
        rule = self._current()
        self._loading = True
        try:
            if rule is None:
                for w in (self.range_edit, self.value_a, self.value_b, self.number_format):
                    w.clear()
                self.code.clear()
                return
            self.range_edit.setText(rule.get("range") or "")
            preset = rule.get("_preset", 0)
            self.preset.setCurrentIndex(preset)
            self.value_a.setText(rule.get("_a", ""))
            self.value_b.setText(rule.get("_b", ""))
            self.code.setPlainText(rule.get("code") or "")
            st = rule.get("style") or {}
            self.background.set_color(st.get("background"))
            self.color.set_color(st.get("color"))
            self.bold.setChecked(bool(st.get("bold")))
            self.italic.setChecked(bool(st.get("italic")))
            self.underline.setChecked(bool(st.get("underline")))
            self.number_format.setText(st.get("number_format") or "")
            self.stop.setChecked(bool(rule.get("stop")))
            self.blanks.setChecked(bool(rule.get("blanks")))
            self.error_label.setText(("Last evaluation failed: " + self.errors[rule["id"]])
                                     if rule.get("id") in self.errors else "")
        finally:
            self._loading = False
        self._update_preset_widgets()
        self._update_preview()

    def _update_preset_widgets(self) -> None:
        _, need_a, need_b, template, _ = PRESETS[self.preset.currentIndex()]
        self.value_a.setVisible(need_a)
        self.value_b.setVisible(need_b)
        self.and_label.setVisible(need_b)
        self.code.setReadOnly(template is not None)
        self.code.setStyleSheet("QPlainTextEdit { background: #f1f3f4; }" if template is not None else "")

    def _preset_changed(self, index: int) -> None:
        self._update_preset_widgets()
        if not self._loading and PRESETS[index][4]:
            self.blanks.setChecked(True)
        self._editor_changed()

    def _code_typed(self) -> None:
        if self._loading or self.code.isReadOnly():
            return
        self._editor_changed()

    def _editor_changed(self) -> None:
        if self._loading:
            return
        rule = self._current()
        if rule is None:
            return
        idx = self.preset.currentIndex()
        _, need_a, need_b, template, _ = PRESETS[idx]
        rule["_preset"] = idx
        rule["_a"] = self.value_a.text()
        rule["_b"] = self.value_b.text()
        if template is not None:
            code = template.format(a=_literal(self.value_a.text()), b=_literal(self.value_b.text()))
            self._loading = True
            self.code.setPlainText(code)
            self._loading = False
        rule["code"] = self.code.toPlainText()
        rule["range"] = self.range_edit.text().strip()
        style = {}
        if self.background.color():
            style["background"] = self.background.color()
        if self.color.color():
            style["color"] = self.color.color()
        for name, box in (("bold", self.bold), ("italic", self.italic), ("underline", self.underline)):
            if box.isChecked():
                style[name] = True
        if self.number_format.text().strip():
            style["number_format"] = self.number_format.text().strip()
        rule["style"] = style
        rule["stop"] = self.stop.isChecked()
        rule["blanks"] = self.blanks.isChecked()
        self._update_preview()
        item = self.list.currentItem()
        if item is not None:
            item.setText("%s   %s" % (rule["range"] or "?", describe(rule) if rule["code"].strip() else "(no condition)"))
            item.setBackground(QColor(style["background"]) if style.get("background") else QColor(0, 0, 0, 0))
            if style.get("color"):
                item.setForeground(QColor(style["color"]))

    def _update_preview(self) -> None:
        bg = self.background.color() or "#ffffff"
        fg = self.color.color() or "#202124"
        css = "QLabel { background: %s; color: %s; border: 1px solid #dadce0; %s%s%s }" % (
            bg, fg, "font-weight: bold; " if self.bold.isChecked() else "",
            "font-style: italic; " if self.italic.isChecked() else "",
            "text-decoration: underline; " if self.underline.isChecked() else "")
        self.preview.setStyleSheet(css)

    # -------------------------------------------------------------- result
    def result_rules(self) -> List[Dict[str, Any]]:
        """The edited rules, validated (raises RuleError naming the rule)."""
        cleaned = []
        for i, rule in enumerate(self.rules, start=1):
            data = {k: v for k, v in rule.items() if not k.startswith("_")}
            try:
                cleaned.append(normalize_rules([data])[0])
            except RuleError as exc:
                raise RuleError("Rule %d (%s): %s" % (i, rule.get("range") or "no range", exc)) from None
        return normalize_rules(cleaned)

    def accept(self) -> None:
        from PySide6.QtWidgets import QMessageBox

        try:
            self.result = self.result_rules()
        except RuleError as exc:
            QMessageBox.warning(self, "Conditional formatting", str(exc))
            return
        super().accept()
