"""Help: the user guide (Markdown files in ``docs/``, shown offline) and the self-test."""

from __future__ import annotations

import os
from typing import List, Tuple

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QFontDatabase
from PySide6.QtWidgets import (
    QApplication, QDialog, QDialogButtonBox, QHBoxLayout, QListWidget, QListWidgetItem, QPlainTextEdit, QSplitter,
    QTextBrowser, QVBoxLayout,
)

from pyreport.app.paths import docs_dir


def guide_pages() -> List[Tuple[str, str]]:
    """[(file name, title)] in the order of docs/index.md's links, then the rest."""
    folder = docs_dir()
    if not os.path.isdir(folder):
        return []
    files = sorted(f for f in os.listdir(folder) if f.endswith(".md"))
    order = ["index.md"]
    try:
        import re

        with open(os.path.join(folder, "index.md"), encoding="utf-8") as fh:
            order += [m for m in re.findall(r"\]\(([\w\-]+\.md)\)", fh.read()) if m not in order]
    except OSError:
        pass
    ordered = [f for f in order if f in files] + [f for f in files if f not in order]
    out = []
    for f in ordered:
        title = f
        try:
            with open(os.path.join(folder, f), encoding="utf-8") as fh:
                for line in fh:
                    if line.startswith("# "):
                        title = line[2:].strip()
                        break
        except OSError:
            pass
        out.append((f, title))
    return out


class GuideDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("PyReport user guide")
        self.resize(1000, 720)
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, True)
        lay = QVBoxLayout(self)
        split = QSplitter()
        self.pages = QListWidget()
        self.pages.setMaximumWidth(260)
        self.view = QTextBrowser()
        self.view.setOpenLinks(False)
        self.view.anchorClicked.connect(self._link)
        self.view.setSearchPaths([docs_dir()])
        split.addWidget(self.pages)
        split.addWidget(self.view)
        split.setStretchFactor(1, 1)
        lay.addWidget(split)
        for f, title in guide_pages():
            item = QListWidgetItem(title)
            item.setData(Qt.ItemDataRole.UserRole, f)
            self.pages.addItem(item)
        self.pages.currentItemChanged.connect(lambda cur, _old: cur and self._show(cur.data(Qt.ItemDataRole.UserRole)))
        self.current = ""

    def open_page(self, name: str) -> None:
        for k in range(self.pages.count()):
            if self.pages.item(k).data(Qt.ItemDataRole.UserRole) == name:
                self.pages.setCurrentRow(k)
                return
        self._show(name)

    def _show(self, name: str, anchor: str = "") -> None:
        path = os.path.join(docs_dir(), name)
        try:
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
        except OSError:
            text = "# Not found\n\nThe user guide is not installed (%s)." % path
        self.current = name
        self.view.setMarkdown(text)
        if anchor:
            self.view.scrollToAnchor(anchor)
        else:
            self.view.verticalScrollBar().setValue(0)

    def _link(self, url: QUrl) -> None:
        if url.scheme() in ("http", "https", "mailto"):
            QDesktopServices.openUrl(url)  # only when the user clicks a web link
            return
        target = url.path() or self.current
        name = os.path.basename(target)
        if name.endswith(".md"):
            self.open_page(name)
            if url.fragment():
                self.view.scrollToAnchor(url.fragment())
        elif url.fragment():
            self.view.scrollToAnchor(url.fragment())


class SelfTestDialog(QDialog):
    def __init__(self, text: str, ok: bool, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Self-test: " + ("passed" if ok else "FAILED"))
        self.resize(820, 420)
        lay = QVBoxLayout(self)
        self.report = QPlainTextEdit(text)
        self.report.setReadOnly(True)
        self.report.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        lay.addWidget(self.report)
        row = QHBoxLayout()
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        copy = buttons.addButton("Copy report", QDialogButtonBox.ButtonRole.ActionRole)
        copy.clicked.connect(lambda: QApplication.clipboard().setText(text))
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self.accept)
        row.addWidget(buttons)
        lay.addLayout(row)


def run_self_test_dialog(win) -> None:
    from pyreport.app.selftest import run_self_test

    win.statusBar().showMessage("Running the self-test…")
    QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
    try:
        ok, text = run_self_test(win.settings.get("python_executable"))
    finally:
        QApplication.restoreOverrideCursor()
    win.statusBar().showMessage("Self-test %s" % ("passed" if ok else "FAILED"), 8000)
    win._exec_dialog(SelfTestDialog(text, ok, win))
