"""The application side of the kernel: one worker process per open document.

Runs on the GUI thread; worker messages arrive on reader threads and are
passed on through a queued Qt signal.  (This module is application-only: it
imports Qt, so the worker never imports it.)
"""

from __future__ import annotations

import os
import sys
import uuid
from typing import Any, Callable, Dict, List, Optional

from PySide6.QtCore import QObject, Signal

from pyshared.runtime.environment import KernelSpec, PythonEnvironment, resolve_environment
from pyshared.runtime.process import WorkerProcess, WorkerStartError

from . import protocol as P
from .worker_main import BOOTSTRAP

KERNEL_SPEC = KernelSpec(
    bootstrap=BOOTSTRAP,
    packages=("pyreport", "pyshared"),
    kernel_exe="pyreport-kernel.exe" if sys.platform == "win32" else "pyreport-kernel",
    app_name="PyReport",
    environment_hint="Kernel ▸ Choose Python…",
)

OFF, STARTING, IDLE, BUSY, DEAD = "off", "starting", "idle", "busy", "dead"


def resolve(document_setting: Optional[str], global_setting: Optional[str]) -> PythonEnvironment:
    """The user's own Python: per-document setting, then the global one; no bundled fallback."""
    return resolve_environment(KERNEL_SPEC, document_setting, global_setting, allow_bundled=False)


class KernelClient(QObject):
    stateChanged = Signal(str)
    message = Signal(dict, list)      # every worker message (GUI thread)
    exited = Signal(str)              # the worker ended unexpectedly: stderr tail
    _incoming = Signal(object, object, object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.proc: Optional[WorkerProcess] = None
        self.env: Optional[PythonEnvironment] = None
        self.state = OFF
        self.info: Dict[str, Any] = {}
        self.pending: List[str] = []          # exec ids sent and not finished
        self._completions: Dict[str, Callable[[str, list], None]] = {}
        self._incoming.connect(self._dispatch)

    # ------------------------------------------------------------ lifecycle
    def _set_state(self, state: str) -> None:
        if state != self.state:
            self.state = state
            self.stateChanged.emit(state)

    @property
    def running(self) -> bool:
        return self.proc is not None and self.proc.alive

    def start(self, env: PythonEnvironment, cwd: Optional[str] = None) -> None:
        """Start a worker (raises WorkerStartError if the interpreter cannot be started)."""
        self.shutdown()
        if env.executable is None:
            raise WorkerStartError("no Python environment chosen")
        self.env = env
        proc = WorkerProcess(env.worker_command("session"), "session",
                             lambda p, h, b: self._incoming.emit(p, h, b),
                             lambda p, code, tail: self._incoming.emit(p, {"type": "_exit", "code": code, "tail": tail}, []),
                             cwd=cwd if cwd and os.path.isdir(cwd) else None)
        self.proc = proc
        self._set_state(STARTING)
        proc.start()

    def shutdown(self) -> None:
        proc, self.proc = self.proc, None
        self.pending.clear()
        self._completions.clear()
        if proc is not None:
            try:
                proc.shutdown(timeout=2.0)
            except Exception:
                proc.kill()
        self._set_state(OFF)

    def restart(self) -> None:
        env = self.env
        self.shutdown()
        if env is not None:
            self.start(env)

    # ------------------------------------------------------------ requests
    def _new_id(self) -> str:
        return uuid.uuid4().hex[:12]

    def run(self, block_id: Optional[str], code: str) -> str:
        exec_id = self._new_id()
        self.pending.append(exec_id)
        self._send({"type": P.RUN, "exec_id": exec_id, "block_id": block_id, "code": code})
        self._set_state(BUSY)
        return exec_id

    def context(self, msg: Dict[str, Any]) -> None:
        """The document's data for code (files, tables, verdict); sent before code runs."""
        self._send(msg)

    def fields(self, items: List[Dict[str, Any]]) -> str:
        exec_id = self._new_id()
        self.pending.append(exec_id)
        self._send({"type": P.FIELDS, "exec_id": exec_id, "items": items})
        self._set_state(BUSY)
        return exec_id

    def interrupt(self) -> None:
        if self.proc is not None:
            self.proc.interrupt(None)

    def complete(self, text: str, callback: Callable[[str, list], None]) -> None:
        if not self.running:
            callback("", [])
            return
        req = self._new_id()
        self._completions[req] = callback
        self._send({"type": P.COMPLETE, "req": req, "text": text})

    def _send(self, header: Dict[str, Any]) -> None:
        if self.proc is None or not self.proc.send(header):
            raise WorkerStartError("the Python kernel is not running")

    # ------------------------------------------------------------ messages
    def _dispatch(self, proc, header: dict, blobs: list) -> None:
        if proc is not self.proc:
            return  # a worker we already stopped
        t = header.get("type")
        if t == "_exit":
            self.proc = None
            self.pending.clear()
            self._set_state(DEAD)
            self.exited.emit(str(header.get("tail") or ""))
            return
        if t == P.READY:
            self.info = header
            self._set_state(BUSY if self.pending else IDLE)
        elif t in (P.RUN_DONE, P.FIELDS_DONE):
            if header.get("exec_id") in self.pending:
                self.pending.remove(header["exec_id"])
            if not self.pending and self.state != STARTING:
                self._set_state(IDLE)
        elif t == P.COMPLETIONS:
            cb = self._completions.pop(header.get("req"), None)
            if cb is not None:
                cb(str(header.get("prefix") or ""), list(header.get("items") or []))
            return
        self.message.emit(header, list(blobs or []))
