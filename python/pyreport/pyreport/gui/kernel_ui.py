"""Running code from the window: Kernel menu, trust prompt, Python choice, console."""

from __future__ import annotations

import os
import re
from typing import Dict, List, Optional, Tuple

from PySide6.QtCore import QObject, Qt
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import QLabel, QMessageBox

from pyshared.runtime.process import WorkerStartError
from pyshared.security.trust import TrustStore

from pyreport.app.datafiles import DataFiles
from pyreport.app.logs import log
from pyreport.app.paths import user_data_dir
from pyreport.app.runner import Runner
from pyreport.kernel import protocol as P
from pyreport.kernel.client import BUSY, DEAD, IDLE, OFF, STARTING, KernelClient, resolve

from .kernel_widgets import ConsoleDock, PythonDialog

_STATE_TEXT = {OFF: "Python: not started", STARTING: "Python: starting\u2026", IDLE: "Python %s: idle",
               BUSY: "Python %s: running\u2026", DEAD: "Python: stopped"}


def trust_store() -> TrustStore:
    return TrustStore(os.path.join(user_data_dir(), "trust.json"), id_key="document_id")


class KernelUI(QObject):
    def __init__(self, win, store: Optional[TrustStore] = None):
        super().__init__(win)
        self.win = win
        self.store = store or trust_store()
        self.client = KernelClient(self)
        self.runner = Runner(win.ctl)
        self.datafiles = DataFiles()
        self.trusted = False
        self.selected_block = 0
        self._sent: Dict[str, Tuple[bool, bool]] = {}   # block id -> (has view, stale) last sent
        self._fields_stale: Optional[bool] = None
        self.ask = QMessageBox.question                 # replaced in tests

        self.client.message.connect(self._on_message)
        self.client.stateChanged.connect(self._on_state)
        self.client.exited.connect(self._on_exit)
        ed = win.editor
        ed.runRequested.connect(lambda bid, adv: self.run_blocks([bid]))
        ed.completeRequested.connect(self.complete)
        ed.selectionChanged.connect(lambda i: setattr(self, "selected_block", i))
        ed.loaded.connect(self.push_all)

        self.console = ConsoleDock()
        self.console.submitted.connect(self.run_console)
        self.console_dock = win._dock("Console", self.console, Qt.DockWidgetArea.BottomDockWidgetArea, "console")
        self.console_dock.hide()
        self.status = QLabel()
        win.statusBar().addPermanentWidget(self.status)
        self._build_menu()
        self._on_state(OFF)
        self.document_replaced()

    # ------------------------------------------------------------ menu
    def _build_menu(self) -> None:
        win = self.win
        menu = win.menuBar().addMenu("&Kernel")
        win.menuBar().insertMenu(win.help_menu.menuAction(), menu)

        def act(text, slot, shortcut=None):
            a = QAction(text, win)
            if shortcut:
                a.setShortcut(QKeySequence(shortcut))
            a.triggered.connect(slot)
            menu.addAction(a)
            return a

        act("Run &all", lambda: win.sync(self.run_all), "F5")
        act("Run &above", lambda: win.sync(self.run_above))
        act("Run &below", lambda: win.sync(self.run_below))
        act("&Update fields", lambda: win.sync(self.update_fields), "F9")
        menu.addSeparator()
        act("&Interrupt", self.interrupt, "Ctrl+Shift+C")
        act("&Restart", self.restart)
        menu.addSeparator()
        act("Choose &Python\u2026", self.choose_python)
        menu.addSeparator()
        menu.addAction(self.console_dock.toggleViewAction())
        self.menu = menu

    # ------------------------------------------------------------ document
    def send_context(self) -> None:
        """Give the kernel the document's data files, tables and verdict before code runs."""
        try:
            books = self.win.sheets.kernel_workbooks() if hasattr(self.win, "sheets") else {}
            self.client.context(self.datafiles.context(self.win.ctl.bundle, self.runner.field_value, books))
        except (WorkerStartError, OSError) as exc:
            log.warning("could not send the data context: %s", exc)

    def document_replaced(self) -> None:
        self.client.shutdown()
        self.datafiles.cleanup()
        self.runner = Runner(self.win.ctl)
        doc = self.win.ctl.document
        self.trusted = self.store.is_trusted(doc)
        self._sent.clear()
        self._fields_stale = None
        self.push_all()

    def push_all(self) -> None:
        views = self.runner.views()
        self.win.editor.set_outputs(views)
        self._sent = {bid: (True, v["stale"]) for bid, v in views.items()}
        self.win.editor.set_fields(self.runner.field_values())
        self._fields_stale = self.runner.any_stale()

    def document_changed(self) -> None:
        """After an edit: refresh stale markers (only for blocks whose state changed)."""
        seen = set()
        for _, bid, _ in self.runner.code_blocks():
            seen.add(bid)
            v = self.runner.view(bid)
            sig = (v is not None, bool(v and v["stale"]))
            if self._sent.get(bid) != sig:
                self._sent[bid] = sig
                self.win.editor.set_output(bid, v)
        for bid in list(self._sent):
            if bid not in seen:
                del self._sent[bid]
        stale = self.runner.any_stale()
        if stale != self._fields_stale:
            self._fields_stale = stale
            self.win.editor.set_fields(self.runner.field_values())

    def after_save(self) -> None:
        """Code edited in a trusted session stays trusted (re-trusted on save)."""
        if self.trusted and self.win.ctl.document.has_executable_content():
            self.store.trust(self.win.ctl.document, self.win.ctl.path)

    # ------------------------------------------------------------ trust and Python
    def _summary(self) -> str:
        doc = self.win.ctl.document
        blocks = [code for name, code in doc.executable_items() if name.startswith("code:")]
        imports = set()
        for code in blocks:
            for m in re.finditer(r"^\s*(?:from\s+([\w.]+)\s+import|import\s+([\w., ]+))", code or "", re.M):
                for name in (m.group(1) or m.group(2) or "").split(","):
                    name = name.strip().split(" ")[0].split(".")[0]
                    if name:
                        imports.add(name)
        parts = ["%d code block%s" % (len(blocks), "" if len(blocks) == 1 else "s")]
        nf = len(doc.fields())
        if nf:
            parts.append("%d inline field%s" % (nf, "" if nf == 1 else "s"))
        text = "This document contains " + " and ".join(parts) + "."
        if imports:
            text += "\nIt imports: " + ", ".join(sorted(imports)) + "."
        return text

    def ensure_trusted(self) -> bool:
        doc = self.win.ctl.document
        if self.trusted or not doc.has_executable_content():
            self.trusted = True
            return True
        r = self.ask(self.win, "Run code in this document?",
                     self._summary() + "\n\nCode runs with your permissions on this computer, like any program. "
                     "Only trust documents from people you trust.\n\nTrust this document and run its code?",
                     QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
        if r != QMessageBox.StandardButton.Yes:
            return False
        self.trusted = True
        self.store.trust(doc, self.win.ctl.path)
        return True

    def _settings(self) -> Tuple[Optional[str], Optional[str]]:
        return self.win.ctl.bundle.settings.get("python_executable"), self.win.settings.get("python_executable")

    def choose_python(self) -> bool:
        doc_setting, global_setting = self._settings()
        dlg = PythonDialog(doc_setting or global_setting, bool(doc_setting), self.win)
        if self.win._exec_dialog(dlg) != dlg.DialogCode.Accepted or not dlg.chosen:
            return False
        if dlg.for_this.isChecked():
            self.win.ctl.bundle.settings["python_executable"] = dlg.chosen
            self.win.ctl.dirty_extra = True
        else:
            self.win.ctl.bundle.settings.pop("python_executable", None)
            self.win.settings.set("python_executable", dlg.chosen)
        if self.client.running:
            self.client.shutdown()
        self.win._update_title()
        return True

    def ensure_kernel(self) -> bool:
        if self.client.running:
            return True
        env = resolve(*self._settings())
        if env.executable is None:
            if not self.choose_python():
                return False
            env = resolve(*self._settings())
        cwd = os.path.dirname(self.win.ctl.path) if self.win.ctl.path else None
        try:
            self.client.start(env, cwd)
        except WorkerStartError as exc:
            QMessageBox.critical(self.win, "Python", "Could not start %s:\n%s\n\nChoose another Python in "
                                                     "Kernel \u25b8 Choose Python." % (env.executable, exc))
            return False
        return True

    # ------------------------------------------------------------ running
    def run_blocks(self, block_ids: List[str]) -> None:
        block_ids = [b for b in block_ids if self.runner.code_of(b) is not None]
        if not block_ids or not self.ensure_trusted() or not self.ensure_kernel():
            return
        self.send_context()
        for bid in block_ids:
            code = self.runner.code_of(bid)
            try:
                eid = self.client.run(bid, code)
            except WorkerStartError as exc:
                self.win.statusBar().showMessage(str(exc), 6000)
                return
            self.runner.start(eid, bid, code)
            self.win.editor.set_output(bid, self.runner.view(bid))

    def run_all(self) -> None:
        self.run_blocks([bid for _, bid, _ in self.runner.code_blocks()])

    def run_above(self) -> None:
        self.run_blocks([bid for i, bid, _ in self.runner.code_blocks() if i < self.selected_block])

    def run_below(self) -> None:
        self.run_blocks([bid for i, bid, _ in self.runner.code_blocks() if i >= self.selected_block])

    def run_console(self, code: str) -> None:
        if not self.ensure_trusted() or not self.ensure_kernel():
            self.console.write("(not run)\n")
            return
        self.send_context()
        eid = self.client.run(None, code)
        self.runner.start(eid, None, code)

    def update_fields(self) -> None:
        items = self.runner.field_items()
        if not items:
            return
        if not self.client.running:
            if not self.ensure_trusted() or not self.ensure_kernel():
                return
        self.send_context()
        self.runner.field_exec = self.client.fields(items)

    def interrupt(self) -> None:
        self.client.interrupt()

    def restart(self) -> None:
        env_known = self.client.env is not None
        self.client.shutdown()
        for bid in self.runner.abandon("The Python kernel was restarted."):
            self.win.editor.set_output(bid, self.runner.view(bid))
        self.console.write("\u2500\u2500 restarted \u2500\u2500\n")
        if env_known:
            self.ensure_kernel()

    def complete(self, req: str, block_id: str, text: str) -> None:
        self.client.complete(text, lambda prefix, items: self.win.editor.reply(req, prefix=prefix, items=items))

    # ------------------------------------------------------------ kernel events
    def _on_message(self, header: dict, blobs: list) -> None:
        t = header.get("type")
        if t == "stderr":  # the worker's own stderr: crashes, warnings from C code
            log.info("kernel stderr: %s", str(header.get("text", "")).rstrip())
            return
        for bid in self.runner.handle(header, blobs):
            v = self.runner.view(bid)
            self._sent[bid] = (v is not None, bool(v and v["stale"]))
            self.win.editor.set_output(bid, v)
        self.console.write(self.runner.take_console())
        if t in (P.RUN_DONE, P.FIELDS_DONE) and hasattr(self.win, "structure"):
            self.win.structure.refresh()  # code and field errors are listed as problems
        if t == P.FIELDS_DONE:
            self.win.editor.set_fields(self.runner.field_values())
            self._fields_stale = self.runner.any_stale()
        elif t == P.RUN_DONE:
            # after the last queued run: refresh the inline fields and anything that depended on the outputs
            if not self.runner.busy() and self.runner.field_items():
                self.update_fields()
            self._fields_stale = None
            self.document_changed()
            self.win._update_title()
        elif t == P.READY:
            self.console.write("\u2500\u2500 Python %s (%s) \u2500\u2500\n" % (header.get("python"), header.get("executable")))

    def _on_state(self, state: str) -> None:
        version = self.client.info.get("python", "")
        text = _STATE_TEXT.get(state, state)
        self.status.setText(text % version if "%s" in text else text)

    def _on_exit(self, tail: str) -> None:
        msg = "The Python process stopped unexpectedly."
        if tail.strip():
            msg += "\n" + tail.strip()[-2000:]
        for bid in self.runner.abandon(msg):
            self.win.editor.set_output(bid, self.runner.view(bid))
        self.console.write(msg + "\n")
        log.warning("kernel exited: %s", tail[-500:])
