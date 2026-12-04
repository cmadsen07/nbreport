"""Worker subprocess management (application side)."""

from __future__ import annotations

import collections
import os
import queue
import subprocess
import sys
import threading
from typing import Any, Callable, Dict, List, Optional

from pyshared.kernel import protocol as P
from pyshared.kernel.framing import ChannelClosed, FrameWriter, FramingError, read_frame

MessageCallback = Callable[["WorkerProcess", Dict[str, Any], List[bytes]], None]
ExitCallback = Callable[["WorkerProcess", Optional[int], str], None]


class WorkerStartError(RuntimeError):
    pass


class WorkerProcess:
    """One kernel process speaking the framed pipe protocol.

    Callbacks run on background reader threads; the owner is responsible for
    marshalling them to its own thread (the engine queues them).
    """

    def __init__(self, command: List[str], role: str, on_message: MessageCallback, on_exit: ExitCallback,
                 env: Optional[Dict[str, str]] = None, cwd: Optional[str] = None):
        self.command = list(command)
        self.role = role
        self._on_message = on_message
        self._on_exit = on_exit
        self._env = env
        self._cwd = cwd
        self.proc: Optional[subprocess.Popen] = None
        self.writer: Optional[FrameWriter] = None
        self.info: Dict[str, Any] = {}
        self.ready = threading.Event()
        self._stderr_tail: "collections.deque[str]" = collections.deque(maxlen=200)
        self._exit_reported = False
        self._lock = threading.Lock()
        self._outq: "queue.Queue[Optional[tuple]]" = queue.Queue()
        self.alive = False

    # ------------------------------------------------------------- control
    def start(self) -> None:
        env = dict(os.environ if self._env is None else self._env)
        env["PYTHONIOENCODING"] = "utf-8"
        env.pop("PYTHONSTARTUP", None)
        # Use a non-interactive matplotlib backend in workers by default.
        env.setdefault("MPLBACKEND", "Agg")
        kwargs: Dict[str, Any] = {}
        if sys.platform == "win32":
            kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
        else:
            kwargs["start_new_session"] = True  # terminal Ctrl+C must not reach workers
        try:
            self.proc = subprocess.Popen(
                self.command,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=env,
                cwd=self._cwd,
                bufsize=0,
                **kwargs,
            )
        except OSError as exc:
            raise WorkerStartError("cannot start Python (%s): %s" % (self.command[0], exc)) from exc
        self.writer = FrameWriter(self.proc.stdin)
        self.alive = True
        threading.Thread(target=self._read_stdout, name="worker-%s-out" % self.role, daemon=True).start()
        threading.Thread(target=self._read_stderr, name="worker-%s-err" % self.role, daemon=True).start()
        threading.Thread(target=self._write_loop, name="worker-%s-in" % self.role, daemon=True).start()

    def wait_ready(self, timeout: float = 60.0) -> Dict[str, Any]:
        if not self.ready.wait(timeout):
            if not self.alive:
                raise WorkerStartError("Python process exited during start-up:\n" + self.stderr_tail())
            raise WorkerStartError("Python process did not start within %.0f s" % timeout)
        return self.info

    def send(self, header: Dict[str, Any], blobs: Optional[List[bytes]] = None) -> bool:
        """Queue a message; never blocks on the pipe."""
        if not self.alive or self.writer is None:
            return False
        self._outq.put((header, blobs))
        return True

    def _write_loop(self) -> None:
        while True:
            item = self._outq.get()
            if item is None:
                return
            try:
                self.writer.send(item[0], item[1])
            except (OSError, ValueError):
                self.alive = False
                return

    def interrupt(self, exec_id: Optional[str] = None) -> None:
        self.send({"type": P.INTERRUPT, "exec_id": exec_id})

    def shutdown(self, timeout: float = 3.0) -> None:
        if self.proc is None:
            return
        self.send({"type": P.SHUTDOWN})
        self._outq.put(None)
        try:
            self.proc.wait(timeout)
        except subprocess.TimeoutExpired:
            self.kill()
        self._close_pipes()

    def kill(self) -> None:
        if self.proc is None:
            return
        try:
            self.proc.kill()
        except OSError:
            pass
        try:
            self.proc.wait(5)
        except subprocess.TimeoutExpired:  # pragma: no cover
            pass
        self.alive = False
        self._close_pipes()

    def _close_pipes(self) -> None:
        self._outq.put(None)
        for stream in (self.proc.stdin,):
            try:
                stream.close()
            except Exception:
                pass

    @property
    def pid(self) -> Optional[int]:
        return self.proc.pid if self.proc else None

    def stderr_tail(self) -> str:
        return "".join(self._stderr_tail)

    # ------------------------------------------------------------- threads
    def _read_stdout(self) -> None:
        stream = self.proc.stdout
        error = ""
        try:
            while True:
                header, blobs = read_frame(stream)
                if header.get("type") == P.READY:
                    self.info = header
                    self.ready.set()
                try:
                    self._on_message(self, header, blobs)
                except Exception as exc:  # pragma: no cover - callback bug
                    sys.__stderr__.write("worker message callback failed: %r\n" % (exc,))
        except ChannelClosed:
            pass
        except FramingError as exc:
            error = "protocol error: %s" % exc
        except Exception as exc:  # pragma: no cover
            error = "reader failed: %r" % (exc,)
        self.alive = False
        try:
            code = self.proc.wait(10)
        except subprocess.TimeoutExpired:  # pragma: no cover
            code = None
        self._report_exit(code, error)

    def _read_stderr(self) -> None:
        stream = self.proc.stderr
        for raw in iter(stream.readline, b""):
            line = raw.decode("utf-8", "replace")
            self._stderr_tail.append(line)
            try:
                self._on_message(self, {"type": "stderr", "text": line}, [])
            except Exception:  # pragma: no cover
                pass

    def _report_exit(self, code: Optional[int], error: str) -> None:
        with self._lock:
            if self._exit_reported:
                return
            self._exit_reported = True
        self.ready.set()
        tail = self.stderr_tail()
        if error:
            tail = error + "\n" + tail
        self._on_exit(self, code, tail)
