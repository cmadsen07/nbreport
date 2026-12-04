"""Edit a picture grid: pictures, their sub-captions and the number of columns."""

from __future__ import annotations

import mimetypes
import os
from typing import Any, Callable, Dict, List, Optional, Tuple

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon, QImage, QPixmap
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QMessageBox, QPushButton, QSpinBox, QVBoxLayout,
)

PICTURES = "Pictures (*.png *.jpg *.jpeg *.gif *.bmp *.webp)"


class GridDialog(QDialog):
    """``images`` is [{src, caption}]; ``add_picture(data, name, mime) -> src`` stores a new picture."""

    def __init__(self, images: List[Dict[str, str]], cols: int, load: Callable[[str], Optional[bytes]],
                 add_picture: Callable[[bytes, str, str], str], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Picture grid")
        self.load = load
        self.add_picture = add_picture
        self.list = QListWidget()
        self.list.setIconSize(QSize(96, 72))
        self.list.currentRowChanged.connect(self._select)
        self.caption = QLineEdit()
        self.caption.setPlaceholderText("Sub-caption of the selected picture: (a), (b), \u2026")
        self.caption.textEdited.connect(self._caption)
        self.cols = QSpinBox()
        self.cols.setRange(1, 6)
        self.cols.setValue(max(1, min(6, cols)))
        add = QPushButton("Add pictures\u2026")
        add.clicked.connect(self.add_files)
        remove = QPushButton("Remove")
        remove.clicked.connect(self._remove)
        up = QPushButton("Up")
        up.clicked.connect(lambda: self._move(-1))
        down = QPushButton("Down")
        down.clicked.connect(lambda: self._move(1))
        side = QVBoxLayout()
        for b in (add, remove, up, down):
            side.addWidget(b)
        side.addStretch(1)
        row = QHBoxLayout()
        row.addWidget(self.list, 1)
        row.addLayout(side)
        crow = QHBoxLayout()
        crow.addWidget(QLabel("Columns:"))
        crow.addWidget(self.cols)
        crow.addStretch(1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(row, 1)
        lay.addWidget(self.caption)
        lay.addLayout(crow)
        lay.addWidget(buttons)
        self.images: List[Dict[str, str]] = []
        for im in images:
            self._append(dict(im))
        self.resize(560, 460)

    def _label(self, k: int) -> str:
        im = self.images[k]
        return "(%s) %s" % (chr(97 + k), im.get("caption") or "")

    def _append(self, im: Dict[str, str]) -> None:
        self.images.append(im)
        item = QListWidgetItem(self._label(len(self.images) - 1))
        data = self.load(im["src"])
        if data:
            img = QImage()
            if img.loadFromData(data):
                item.setIcon(QIcon(QPixmap.fromImage(img.scaled(96, 72, Qt.AspectRatioMode.KeepAspectRatio,
                                                                Qt.TransformationMode.SmoothTransformation))))
        self.list.addItem(item)

    def _relabel(self) -> None:
        for k in range(self.list.count()):
            self.list.item(k).setText(self._label(k))

    def _select(self, row: int) -> None:
        self.caption.setText(self.images[row].get("caption", "") if 0 <= row < len(self.images) else "")

    def _caption(self, text: str) -> None:
        row = self.list.currentRow()
        if 0 <= row < len(self.images):
            self.images[row]["caption"] = text
            self._relabel()

    def add_files(self, paths: Optional[List[str]] = None) -> None:
        if paths is None:
            paths, _ = QFileDialog.getOpenFileNames(self, "Add pictures", "", PICTURES)
        for path in paths:
            try:
                with open(path, "rb") as fh:
                    data = fh.read()
            except OSError as exc:
                QMessageBox.warning(self, "Picture grid", "Could not read %s:\n%s" % (path, exc))
                continue
            src = self.add_picture(data, os.path.basename(path), mimetypes.guess_type(path)[0] or "image/png")
            self._append({"src": src, "caption": os.path.splitext(os.path.basename(path))[0]})
        self.list.setCurrentRow(self.list.count() - 1)

    def _remove(self) -> None:
        row = self.list.currentRow()
        if 0 <= row < len(self.images):
            del self.images[row]
            self.list.takeItem(row)
            self._relabel()

    def _move(self, d: int) -> None:
        row = self.list.currentRow()
        new = row + d
        if 0 <= row < len(self.images) and 0 <= new < len(self.images):
            self.images[row], self.images[new] = self.images[new], self.images[row]
            item = self.list.takeItem(row)
            self.list.insertItem(new, item)
            self.list.setCurrentRow(new)
            self._relabel()

    def _accept(self) -> None:
        if not self.images:
            QMessageBox.information(self, "Picture grid", "Add at least one picture.")
            return
        self.accept()

    def grid_result(self) -> Tuple[List[Dict[str, str]], int]:
        return [{"src": im["src"], "caption": im.get("caption", "")} for im in self.images], self.cols.value()
