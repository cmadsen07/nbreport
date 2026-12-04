"""Undo history panel: every workbook change, grouped by script / callback run."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import QHBoxLayout, QListWidget, QListWidgetItem, QToolButton, QVBoxLayout, QWidget

_GROUP_COLORS = ("#e8f0fe", "#fef7e0")


class UndoHistoryPanel(QWidget):
    """Click an entry to undo/redo to that point.  Changes made by one script,
    button callback, console input or on_change run share a tinted band and
    can be undone together."""

    def __init__(self, stack_getter, parent=None):
        super().__init__(parent)
        self._stack = stack_getter
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        bar = QHBoxLayout()
        bar.setContentsMargins(4, 2, 4, 2)
        self.undo_group_btn = QToolButton()
        self.undo_group_btn.setText("Undo run")
        self.undo_group_btn.setToolTip("Undo every change of the most recent script/callback run")
        self.undo_group_btn.clicked.connect(lambda: self._stack().undo_group())
        self.redo_group_btn = QToolButton()
        self.redo_group_btn.setText("Redo run")
        self.redo_group_btn.clicked.connect(lambda: self._stack().redo_group())
        bar.addWidget(self.undo_group_btn)
        bar.addWidget(self.redo_group_btn)
        bar.addStretch(1)
        layout.addLayout(bar)
        self.list = QListWidget()
        self.list.itemClicked.connect(self._clicked)
        layout.addWidget(self.list)
        self._updating = False

    def refresh(self) -> None:
        stack = self._stack()
        undo, redo = stack.entries()
        self._updating = True
        self.list.clear()
        start = QListWidgetItem("— start —")
        start.setData(Qt.UserRole, 0)
        self.list.addItem(start)
        group_index = -1
        last_exec = None
        for i, cmd in enumerate(undo + redo, start=1):
            text = cmd.label
            item = QListWidgetItem(text)
            item.setData(Qt.UserRole, i)
            if cmd.exec_id is not None:
                if cmd.exec_id != last_exec:
                    group_index += 1
                item.setBackground(QBrush(QColor(_GROUP_COLORS[group_index % 2])))
                item.setToolTip("Part of run: %s (%s)" % (cmd.exec_label or "script", cmd.exec_id))
            last_exec = cmd.exec_id
            if i > len(undo):
                item.setForeground(QBrush(QColor("#9e9e9e")))
            self.list.addItem(item)
        current = self.list.item(len(undo))
        if current is not None:
            current.setSelected(True)
            f = current.font()
            f.setBold(True)
            current.setFont(f)
            self.list.scrollToItem(current)
        self.undo_group_btn.setEnabled(bool(undo))
        self.redo_group_btn.setEnabled(bool(redo))
        self._updating = False

    def _clicked(self, item: QListWidgetItem) -> None:
        if not self._updating:
            self._stack().go_to(int(item.data(Qt.UserRole)))
