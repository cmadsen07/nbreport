"""Code views: shared code documents, detachable code docks and the
dedicated cell (formula / script) editor."""

from __future__ import annotations

import itertools
from typing import Callable, Dict, List, Optional, Tuple

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QTextDocument
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDockWidget,
    QLabel,
    QMessageBox,
    QPushButton,
    QToolButton,
    QWidget,
)

from pysheet.core.cell import CellContent, CellType
from pysheet.core.parsing import edit_text, parse_input
from pysheet.kernel.addressing import format_cell, quote_sheet_name

from .code_editor import CodeEditor, CodePane, new_code_document

Scope = Tuple[str, Optional[str]]  # ("global", None) | ("sheet", sheet_id) | ("module", name)


class CodeDocumentStore(QObject):
    """One shared QTextDocument per code block.

    Text edits stay in the document until *committed* (Run, leaving the
    editor, saving); a commit becomes one undoable ``SetCode`` command.
    Workbook-side changes (undo/redo, scripts) are pushed back into the
    documents.
    """

    dirtyChanged = Signal(object)  # scope

    def __init__(self, controller_getter: Callable, parent=None):
        super().__init__(parent)
        self._controller = controller_getter
        self._docs: Dict[Scope, QTextDocument] = {}
        self._baseline: Dict[Scope, str] = {}
        self._loading = False
        QApplication.instance().focusChanged.connect(self._focus_changed)

    # -------------------------------------------------------------- access
    def workbook_source(self, scope: Scope) -> Optional[str]:
        wb = self._controller().wb
        kind, target = scope
        try:
            if kind == "global":
                return wb.global_code
            if kind == "sheet":
                return wb.sheet(target).code
            return wb.modules.get(target)
        except KeyError:
            return None

    def document(self, scope: Scope) -> QTextDocument:
        doc = self._docs.get(scope)
        if doc is None:
            text = self.workbook_source(scope) or ""
            doc = new_code_document(text, self)
            doc.contentsChanged.connect(lambda s=scope: self.dirtyChanged.emit(s))
            self._docs[scope] = doc
            self._baseline[scope] = text
        return doc

    def is_dirty(self, scope: Scope) -> bool:
        doc = self._docs.get(scope)
        return doc is not None and doc.toPlainText() != self._baseline.get(scope, "")

    def scopes(self) -> List[Scope]:
        wb = self._controller().wb
        out: List[Scope] = [("global", None)]
        out += [("sheet", s.id) for s in wb.sheets]
        out += [("module", name) for name in wb.modules]
        return out

    def label(self, scope: Scope) -> str:
        kind, target = scope
        if kind == "global":
            return "Global definitions"
        if kind == "sheet":
            try:
                return "Sheet: %s" % self._controller().wb.sheet(target).name
            except KeyError:
                return "Sheet (deleted)"
        return "Module: %s" % target

    # --------------------------------------------------------------- sync
    def commit(self, scope: Scope) -> None:
        doc = self._docs.get(scope)
        if doc is None or self._loading:
            return
        text = doc.toPlainText()
        if text == self._baseline.get(scope):
            return
        if self.workbook_source(scope) is None and scope[0] != "global":
            return  # block was deleted meanwhile
        self._baseline[scope] = text
        self._controller().set_code(scope[0], scope[1], text)
        self.dirtyChanged.emit(scope)

    def commit_all(self) -> None:
        for scope in list(self._docs):
            self.commit(scope)

    def reload(self, scope: Scope) -> None:
        """Workbook changed this block: refresh the document (keeps it if equal)."""
        doc = self._docs.get(scope)
        if doc is None:
            return
        text = self.workbook_source(scope)
        if text is None:
            return
        self._baseline[scope] = text
        if doc.toPlainText() != text:
            self._loading = True
            try:
                doc.setPlainText(text)
            finally:
                self._loading = False
        self.dirtyChanged.emit(scope)

    def reset(self) -> None:
        """A different workbook was attached."""
        for doc in self._docs.values():
            doc.deleteLater()
        self._docs.clear()
        self._baseline.clear()

    def _focus_changed(self, old, new) -> None:
        if isinstance(old, CodeEditor) and not (isinstance(new, QWidget) and _within_completer(new, old)):
            for scope, doc in self._docs.items():
                if old.document() is doc:
                    self.commit(scope)


def _within_completer(widget: QWidget, editor: CodeEditor) -> bool:
    popup = editor.completer.popup()
    w = widget
    while w is not None:
        if w is popup:
            return True
        w = w.parentWidget()
    return False


_dock_ids = itertools.count(1)


class CodeDock(QDockWidget):
    """Code editor dock.  The main dock switches between blocks; extra docks
    are pinned to one block and may float as separate windows."""

    def __init__(self, window, store: CodeDocumentStore, scope: Scope, pinned: bool = False):
        super().__init__(window)
        self.window_ = window
        self.store = store
        self.scope: Scope = scope
        self.pinned = pinned
        self.setObjectName("dock_code" if not pinned else "dock_code_%d" % next(_dock_ids))
        self.setFeatures(QDockWidget.DockWidgetMovable | QDockWidget.DockWidgetFloatable | QDockWidget.DockWidgetClosable)
        if pinned:
            self.setAttribute(Qt.WA_DeleteOnClose)

        self.scope_box = QComboBox()
        self.scope_box.setMinimumContentsLength(16)
        self.scope_box.activated.connect(self._scope_chosen)
        self.dirty_label = QLabel("")
        self.dirty_label.setStyleSheet("color: #b26a00;")
        run = QPushButton("▶ Run")
        run.setToolTip("Commit this code to the workbook and execute it (Ctrl+Enter)")
        run.clicked.connect(self.run)
        new_window = QToolButton()
        new_window.setText("⧉")
        new_window.setToolTip("Open this code in a new window")
        new_window.clicked.connect(lambda: window.open_code_window(self.scope))
        float_btn = QToolButton()
        float_btn.setText("↗")
        float_btn.setToolTip("Detach / re-dock")
        float_btn.clicked.connect(lambda: self.setFloating(not self.isFloating()))
        widgets: List[QWidget] = [self.scope_box, self.dirty_label]
        if not pinned:
            new_mod = QToolButton()
            new_mod.setText("+ Module")
            new_mod.setToolTip("New embedded module")
            new_mod.clicked.connect(window.new_module)
            imp = QToolButton()
            imp.setText("Import .py…")
            imp.setToolTip("Copy an external .py file into the workbook as a module")
            imp.clicked.connect(window.import_module)
            self.del_mod = QToolButton()
            self.del_mod.setText("Delete module")
            self.del_mod.clicked.connect(self._delete_module)
            widgets += [new_mod, imp, self.del_mod]
        widgets += [new_window, float_btn, run]
        self.pane = CodePane(store.document(scope), self, widgets)
        self.pane.editor.runRequested.connect(self.run)
        self.pane.editor.completion_provider = self._complete
        self.setWidget(self.pane)
        store.dirtyChanged.connect(self._dirty_changed)
        self.refresh_scopes()

    # --------------------------------------------------------------- scope
    def refresh_scopes(self) -> None:
        scopes = self.store.scopes()
        if self.scope not in scopes:
            if self.pinned:
                self.close()
                return
            self.set_scope(("global", None))
            return
        self.scope_box.blockSignals(True)
        self.scope_box.clear()
        for sc in ([self.scope] if self.pinned else scopes):
            self.scope_box.addItem(self.store.label(sc), sc)
        self.scope_box.setCurrentIndex(max(0, self.scope_box.findData(self.scope)))
        self.scope_box.setEnabled(not self.pinned)
        self.scope_box.blockSignals(False)
        self.setWindowTitle(("Python code" if not self.pinned else "Code – " + self.store.label(self.scope)))
        if hasattr(self, "del_mod"):
            self.del_mod.setVisible(self.scope[0] == "module")
        self._dirty_changed(self.scope)

    def _scope_chosen(self, index: int) -> None:
        scope = self.scope_box.itemData(index)
        if scope and scope != self.scope:
            self.set_scope(scope)

    def set_scope(self, scope: Scope) -> None:
        self.store.commit(self.scope)
        self.scope = scope
        self.pane.set_document(self.store.document(scope))
        self.refresh_scopes()

    def _dirty_changed(self, scope) -> None:
        if scope == self.scope:
            self.dirty_label.setText("● not run" if self.store.is_dirty(scope) else "")

    def _delete_module(self) -> None:
        kind, name = self.scope
        if kind != "module":
            return
        if QMessageBox.question(self, "Delete module", "Delete module %r from the workbook? (Undo restores it.)" % name) != QMessageBox.Yes:
            return
        self.set_scope(("global", None))
        self.window_.controller.set_code("module", name, None)

    # ----------------------------------------------------------------- run
    def run(self) -> None:
        self.store.commit(self.scope)
        self.dirty_label.setText("")
        self.window_.run_definitions(self.scope[0], self.scope[1])

    def _complete(self, text, callback) -> bool:
        kind, target = self.scope
        sheet_id = target if kind == "sheet" else None
        return self.window_.controller.engine.request_completions(text, sheet_id, callback)


class CellEditorDock(QDockWidget):
    """Dedicated multi-line editor for one cell (formula, script, LaTeX, value)."""

    KINDS = [(CellType.FORMULA, "Formula"), (CellType.SCRIPT, "Script"), (CellType.LATEX, "LaTeX"), (CellType.VALUE, "Value")]

    def __init__(self, window):
        super().__init__("Cell editor", window)
        self.window_ = window
        self.setObjectName("dock_cell_editor")
        self.setFeatures(QDockWidget.DockWidgetMovable | QDockWidget.DockWidgetFloatable | QDockWidget.DockWidgetClosable)
        self.key = None
        self._baseline = ""
        self._loading = False
        self.address = QLabel("")
        self.address.setStyleSheet("font-weight: bold; padding-right: 6px;")
        self.kind_box = QComboBox()
        for kind, label in self.KINDS:
            self.kind_box.addItem(label, kind)
        self.kind_box.activated.connect(lambda _: self._mark())
        self.follow = QCheckBox("Follow selection")
        self.follow.setChecked(True)
        self.dirty_label = QLabel("")
        self.dirty_label.setStyleSheet("color: #b26a00;")
        apply_btn = QPushButton("Apply")
        apply_btn.setToolTip("Write to the cell (Ctrl+Enter)")
        apply_btn.clicked.connect(self.apply)
        self.run_btn = QPushButton("Apply && Run")
        self.run_btn.setToolTip("Apply and run the script cell")
        self.run_btn.clicked.connect(self.apply_and_run)
        revert = QToolButton()
        revert.setText("Revert")
        revert.clicked.connect(self.revert)
        self.pane = CodePane(None, self, [self.address, self.kind_box, self.follow, self.dirty_label, revert, apply_btn, self.run_btn])
        self.pane.editor.runRequested.connect(self.apply)
        self.pane.editor.completion_provider = self._complete
        self.pane.editor.textChanged.connect(self._mark)
        self.setWidget(self.pane)

    # ------------------------------------------------------------- binding
    @property
    def dirty(self) -> bool:
        return self.key is not None and (self.pane.editor.toPlainText() != self._baseline or self._kind_changed())

    def _combo_kind(self) -> CellType:
        # PySide returns str-based enums from item data as plain str
        return CellType(self.kind_box.currentData())

    def _kind_changed(self) -> bool:
        cell = self.window_.controller.wb.cell(self.key) if self.key else None
        current = cell.kind if cell is not None else CellType.FORMULA
        chosen = self._combo_kind()
        if cell is None or cell.is_blank:
            return chosen is not CellType.FORMULA
        return chosen is not current

    def _mark(self) -> None:
        if not self._loading:
            self.dirty_label.setText("● not applied" if self.dirty else "")

    def load(self, key, force: bool = False) -> None:
        if not force and self.dirty and key != self.key:
            return  # keep unapplied edits; user applies or reverts first
        ctl = self.window_.controller
        self.key = key
        cell = ctl.wb.cell(key)
        kind = cell.kind if cell is not None and not cell.is_blank else CellType.FORMULA
        if cell is None or cell.is_blank:
            text = ""
        elif kind is CellType.VALUE and cell.flags and "textbox" in cell.flags:
            text = cell.value if isinstance(cell.value, str) else ""   # Markdown of a text box, verbatim
        elif kind is CellType.VALUE:
            text = edit_text(cell.content())
        else:
            text = cell.source or ""
        self._loading = True
        try:
            self.kind_box.setCurrentIndex(self.kind_box.findData(kind))
            self.pane.editor.setPlainText(text)
            self.pane.editor.folded.clear()
            self.pane.editor.recompute_regions()
        finally:
            self._loading = False
        self._baseline = text
        sheet = ctl.wb.sheet(key[0])
        self.address.setText("%s!%s" % (quote_sheet_name(sheet.name), format_cell(key[1], key[2])))
        self.run_btn.setVisible(kind is CellType.SCRIPT)
        self.dirty_label.setText("")
        self.pane.refresh_outline()

    def selection_changed(self, key) -> None:
        if self.isVisible() and self.follow.isChecked() and key != self.key:
            self.load(key)

    def cell_changed_externally(self, keys) -> None:
        if self.key is not None and self.key in keys and not self.dirty:
            self.load(self.key, force=True)

    def revert(self) -> None:
        if self.key is not None:
            self.load(self.key, force=True)

    def content(self) -> CellContent:
        kind = self._combo_kind()
        text = self.pane.editor.toPlainText()
        cell = self.window_.controller.wb.cell(self.key)
        flags = dict(cell.flags) if cell is not None and cell.flags else None
        if kind is CellType.VALUE and flags and "textbox" in flags:
            return CellContent(CellType.VALUE, None, text, flags)
        if kind is CellType.VALUE:
            return parse_input(text, None, flags) if not text.startswith("=") else parse_input("'" + text, None, flags)
        if kind is CellType.FORMULA and not text.strip():
            return CellContent.blank()
        return CellContent(kind, text, None, flags)

    def apply(self) -> bool:
        if self.key is None:
            return False
        content = self.content()
        if content != self.window_.controller.wb.content(self.key):
            self.window_.controller.set_contents([(self.key, content)], "Edit %s" % format_cell(self.key[1], self.key[2]))
        self.load(self.key, force=True)
        return True

    def apply_and_run(self) -> None:
        if self.apply() and self._combo_kind() is CellType.SCRIPT:
            self.window_.run_script(self.key)

    def go_to_line(self, line: int) -> None:
        self.show()
        self.raise_()
        self.pane.editor.go_to_line(line)

    def _complete(self, text, callback) -> bool:
        sheet_id = self.key[0] if self.key else None
        return self.window_.controller.engine.request_completions(text, sheet_id, callback)
