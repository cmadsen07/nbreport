"""Document structure in the window: numbering sent to the editor, labels, problems,
document properties and the reference list."""

from __future__ import annotations

import os
from typing import Any, Dict, List, Optional

from PySide6.QtCore import QObject, Qt
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import QFileDialog, QInputDialog, QLineEdit, QMessageBox

from pyreport.app.runner import field_key
from pyreport.model import schema as S
from pyreport.model.attrs import is_label
from pyreport.model.bibtex import BibtexError, bibtex_to_csl
from pyreport.model.markdown_in import new_hidden_id
from pyreport.model.structure import structure

from .structure_docks import ProblemsDock, PropertiesDock, ReferenceDialog, ReferencesDock

# which label prefixes each block type may have
PREFIXES = {"heading": ("sec",), "codeBlock": ("code", "fig", "tbl"), "mathBlock": ("eq",),
            "figure": ("fig",), "gridFigure": ("fig",), "sheetFigure": ("tbl", "fig"),
            "tableFigure": ("tbl",), "measurementTable": ("tbl",)}


class StructureUI(QObject):
    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.last: Optional[Dict[str, Any]] = None
        self.target: Optional[Dict[str, Any]] = None   # labelable block at the cursor
        win.editor.selectionTarget.connect(lambda t: setattr(self, "target", t))

        self.problems = ProblemsDock()
        self.problems.activated.connect(win.editor.scroll_to)
        self.problems_dock = win._dock("Problems", self.problems, Qt.DockWidgetArea.LeftDockWidgetArea, "problems")
        self.properties = PropertiesDock()
        self.properties.load(win.ctl.document.meta)  # edits go into the document's front matter from the start
        self.properties.changed.connect(self._meta_changed)
        self.properties_dock = win._dock("Properties", self.properties, Qt.DockWidgetArea.RightDockWidgetArea, "properties")
        self.references = ReferencesDock()
        self.references.addRequested.connect(self.add_reference)
        self.references.editRequested.connect(self.edit_reference)
        self.references.removeRequested.connect(self.remove_reference)
        self.references.importRequested.connect(self.import_bibtex)
        self.references_dock = win._dock("References", self.references, Qt.DockWidgetArea.RightDockWidgetArea, "references")
        win.tabifyDockWidget(self.properties_dock, self.references_dock)
        win.tabifyDockWidget(win.outline_dock, self.problems_dock)
        win.outline_dock.raise_()
        self.properties_dock.hide()
        self.references_dock.hide()

        label = QAction("&Label\u2026", win)
        label.setShortcut(QKeySequence("Ctrl+L"))
        label.triggered.connect(self.label_dialog)
        win.format_menu.addSeparator()
        win.format_menu.addAction(label)
        for dock in (self.problems_dock, self.properties_dock, self.references_dock):
            win.view_menu.addAction(dock.toggleViewAction())

    # ------------------------------------------------------------ refresh
    def document_replaced(self) -> None:
        self.last = None
        self.properties.load(self.win.ctl.document.meta)
        self.references.load(self.win.ctl.bundle.library)
        self.refresh()

    def refresh(self) -> None:
        ctl = self.win.ctl
        settings = ctl.bundle.settings.get("numbering") if isinstance(ctl.bundle.settings.get("numbering"), dict) else {}
        runner = getattr(self.win, "kernel", None) and self.win.kernel.runner
        data = structure(ctl.document.doc, ctl.bundle.library, settings.get("formats"), bool(settings.get("chapters")),
                         field_value=runner.field_value if runner else None)
        problems = data["problems"] + self._run_problems()
        if data != self.last:
            self.last = data
            self.win.editor.set_structure(data)
        self.problems.set_problems(problems)

    def _run_problems(self) -> List[Dict[str, Any]]:
        out = []
        runner = getattr(self.win, "kernel", None) and self.win.kernel.runner
        if runner is None:
            return out
        for index, bid, _ in runner.code_blocks():
            stored = self.win.ctl.bundle.outputs.get(bid)
            if stored is not None and stored.data.get("status") == "error":
                name = bid if is_label(bid) else "a code block"
                out.append({"kind": "code", "index": index, "message": "%s raised an error when it last ran" % name})
        cache = self.win.ctl.bundle.fields_cache
        seen = set()
        for index, b in enumerate(self.win.ctl.document.doc.get("content") or []):
            for n in S.walk(b):
                if n["type"] != "field":
                    continue
                a = S.attrs_of(n)
                key = field_key(a["expr"], a["format"])
                v = cache.get(key)
                if v and v.get("state") == "error" and key not in seen:
                    seen.add(key)
                    out.append({"kind": "field", "index": index,
                                "message": "field {=%s} failed: %s" % (a["expr"], v.get("error") or "error")})
        return out

    def numbering(self) -> Dict[str, str]:
        return dict((self.last or {}).get("numbering") or {})

    # ------------------------------------------------------------ properties
    def _meta_changed(self) -> None:
        self.win._document_meta_changed()

    def reload_properties(self) -> None:
        self.properties.load(self.win.ctl.document.meta)

    # ------------------------------------------------------------ labels
    def label_dialog(self) -> None:
        self.win.sync(self._label_dialog)

    def _label_dialog(self) -> None:
        t = self.target
        if not t or t.get("type") not in PREFIXES:
            QMessageBox.information(self.win, "Label", "Put the cursor in a heading, figure, table, equation or "
                                                       "code block to give it a label.")
            return
        kind, old = t["type"], t.get("id")
        prefixes = PREFIXES[kind]
        current = old if is_label(old) else prefixes[0] + ":"
        taken = set(self.win.ctl.document.labels()) - {old}
        while True:
            text, ok = QInputDialog.getText(self.win, "Label",
                                            "Label (%s), referenced as @label; empty removes it:" %
                                            " / ".join(p + ":name" for p in prefixes), QLineEdit.EchoMode.Normal, current)
            if not ok:
                return
            text = text.strip()
            if not text or text in [p + ":" for p in prefixes]:
                new = new_hidden_id() if kind in S.DATA_BLOCKS else None
                break
            if not is_label(text) or text.split(":", 1)[0] not in prefixes:
                QMessageBox.warning(self.win, "Label", "A %s label starts with %s, followed by letters, digits, "
                                    "_ . or -." % (kind, " or ".join(p + ":" for p in prefixes)))
                current = text
                continue
            if text in taken:
                QMessageBox.warning(self.win, "Label", "%s is already used in this document." % text)
                current = text
                continue
            new = text
            break
        if new == old:
            return
        self.set_label(old, new)

    def set_label(self, old: Optional[str], new: Optional[str]) -> None:
        """Apply a label to the block at the cursor; stored outputs move with the id."""
        bundle = self.win.ctl.bundle
        if old and new and old in bundle.outputs:
            bundle.outputs[new] = bundle.outputs.pop(old)
            self.win.ctl.dirty_extra = True
        self.win.editor.command("setLabel", id=new)

    # ------------------------------------------------------------ references
    def _library_changed(self) -> None:
        self.win.ctl.dirty_extra = True
        self.references.load(self.win.ctl.bundle.library)
        self.refresh()
        self.win._update_title()

    def add_reference(self) -> None:
        dlg = ReferenceDialog(None, [str(i.get("id")) for i in self.win.ctl.bundle.library], self.win)
        if self.win._exec_dialog(dlg) == dlg.DialogCode.Accepted:
            self.win.ctl.bundle.library.append(dlg.item)
            self._library_changed()

    def edit_reference(self, row: int) -> None:
        lib = self.win.ctl.bundle.library
        if not 0 <= row < len(lib):
            return
        dlg = ReferenceDialog(lib[row], [str(i.get("id")) for i in lib], self.win)
        if self.win._exec_dialog(dlg) == dlg.DialogCode.Accepted:
            lib[row] = dlg.item
            self._library_changed()

    def remove_reference(self, row: int) -> None:
        lib = self.win.ctl.bundle.library
        if 0 <= row < len(lib):
            del lib[row]
            self._library_changed()

    def import_bibtex(self, path: Optional[str] = None) -> None:
        if path is None:
            path, _ = QFileDialog.getOpenFileName(self.win, "Import BibTeX", "", "BibTeX (*.bib);;All files (*)")
            if not path:
                return
        try:
            with open(path, "r", encoding="utf-8-sig", errors="replace") as fh:
                text = fh.read()
            items = bibtex_to_csl(text)
        except (OSError, BibtexError) as exc:
            QMessageBox.warning(self.win, "Import BibTeX", "Could not read %s:\n%s" % (path, exc))
            return
        self.merge_references(items, os.path.splitext(os.path.basename(path))[0], text)

    def merge_references(self, items: List[Dict[str, Any]], name: str, text: str) -> None:
        lib = self.win.ctl.bundle.library
        index = {str(i.get("id")): k for k, i in enumerate(lib)}
        added = updated = 0
        for it in items:
            if it["id"] in index:
                lib[index[it["id"]]] = it
                updated += 1
            else:
                index[it["id"]] = len(lib)
                lib.append(it)
                added += 1
        safe = "".join(c if c.isalnum() or c in "_.-" else "_" for c in name)[:80] or "references"
        self.win.ctl.bundle.bib_files[safe] = text
        self._library_changed()
        self.win.statusBar().showMessage("Imported %d references (%d new, %d updated)" % (added + updated, added, updated), 6000)
