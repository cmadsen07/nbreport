"""Generic worker process host.

An application kernel is started as::

    <python> -c "<bootstrap>" <search path(s)> <role>

and its entry point calls :func:`serve` with a *session factory*.  The host
owns the protocol channel and the interrupt machinery; the session owns the
namespaces and handles application messages.

The protocol runs over the process's original stdin/stdout file descriptors.
Before any user code can run, those descriptors are duplicated for private
use and fd 0 / fd 1 are re-pointed (stdin -> null device, stdout -> a pipe
that is forwarded as ``stream`` messages), so ``print`` or C-level output
from extension modules can never corrupt the protocol channel.  fd 2 is left
alone: the application collects it as a crash log.

User code runs on the main thread (some libraries require it).  A reader
thread receives messages; ``interrupt`` requests are delivered with
``_thread.interrupt_main`` which raises ``KeyboardInterrupt`` in user code.

Session interface
-----------------
``session_factory(send, role=role)`` must return an object with

* ``handle(header, blobs)``          handle one queued message (main thread)
* ``completions(header) -> dict``    answer a ``complete`` request (reader thread)
* ``current_exec_id``                id of the work being executed, or None
* ``running_user_code``              True while user code runs
* ``cancel_requested``               set by the host; checked between work items
* ``on_user_code_exit``              assigned by the host; the session calls it
                                     when the outermost user code returns
* ``progress_marker()`` (optional)   a value that changes when a new work item
                                     starts within the same exec_id
"""

from __future__ import annotations

import _thread
import io
import os
import platform
import queue
import signal
import sys
import threading
from typing import Any, Callable, Dict, List, Optional, Sequence

from . import protocol as P
from .framing import ChannelClosed, FrameWriter, read_frame

DEFAULT_PROBE_PACKAGES = ("numpy", "pandas", "matplotlib", "scipy", "sympy")


def _marker(session: Any) -> Any:
    fn = getattr(session, "progress_marker", None)
    return fn() if fn is not None else None


class _StreamForwarder(io.TextIOBase):
    """``sys.stdout`` / ``sys.stderr`` replacement sending ``stream`` messages."""

    def __init__(self, writer: FrameWriter, name: str, host: "WorkerHost"):
        self._writer = writer
        self._name = name
        self._host = host
        self._lock = threading.Lock()
        self._buf: List[str] = []
        self._size = 0

    @property
    def encoding(self):  # pragma: no cover - attribute used by some libs
        return "utf-8"

    def writable(self):
        return True

    def fileno(self) -> int:
        # Native code and libraries such as faulthandler need a real descriptor;
        # fd 1 is redirected to the forwarding pipe and fd 2 to the worker's
        # stderr pipe, never to the protocol channel.
        return 1 if self._name == "stdout" else 2

    def isatty(self):
        return False

    def write(self, s: str) -> int:
        if not isinstance(s, str):
            raise TypeError("write() argument must be str, not %s" % type(s).__name__)
        with self._lock:
            self._buf.append(s)
            self._size += len(s)
            if "\n" in s or self._size > 8192:
                self._flush_locked()
        return len(s)

    def flush(self) -> None:
        with self._lock:
            self._flush_locked()

    def _flush_locked(self) -> None:
        if not self._buf:
            return
        text = "".join(self._buf)
        self._buf = []
        self._size = 0
        try:
            self._writer.send({"type": P.STREAM, "name": self._name, "text": text, "exec_id": self._host.current_exec_id()})
        except Exception:
            pass


_T0 = None
_TRACE_NAME = "kernel"


def _trace(message: str) -> None:
    """Interrupt diagnostics on the worker's stderr (shown by the app's logs
    and the test diagnostics); a handful of lines per cancel."""
    global _T0
    import time

    now = time.monotonic()
    if _T0 is None:
        _T0 = now
    try:
        os.write(2, ("[%s %8.3f] %s\n" % (_TRACE_NAME, now - _T0, message)).encode("utf-8", "replace"))
    except OSError:
        pass


def _set_async_exc(ident: int, exc: Any) -> None:
    """Schedule (or with ``exc=None`` clear) an exception in thread *ident*."""
    import ctypes

    func = ctypes.pythonapi.PyThreadState_SetAsyncExc
    func.argtypes = [ctypes.c_ulong, ctypes.py_object]
    func.restype = ctypes.c_int
    if exc is None:
        func.argtypes = [ctypes.c_ulong, ctypes.c_void_p]
    return func(ident, exc)


class WorkerHost:
    def __init__(self, role: str, session_factory: Callable[..., Any], name: str = "kernel",
                 protocol_version: int = 1, start_delay_env: Optional[str] = None,
                 probe_packages: Sequence[str] = DEFAULT_PROBE_PACKAGES):
        global _TRACE_NAME
        _TRACE_NAME = name
        self.role = role
        self.name = name
        self.protocol_version = protocol_version
        self.start_delay_env = start_delay_env
        self.probe_packages = tuple(probe_packages)
        # Private protocol channel.
        self.proto_in = os.fdopen(os.dup(0), "rb", buffering=1 << 16)
        self.proto_out = os.fdopen(os.dup(1), "wb", buffering=1 << 16)
        self.writer = FrameWriter(self.proto_out)
        self._redirect_fds()
        self.inbox: "queue.Queue[Optional[tuple]]" = queue.Queue()
        self.session = session_factory(self.writer.send, role=role)
        sys.stdout = _StreamForwarder(self.writer, "stdout", self)
        sys.stderr = _StreamForwarder(self.writer, "stderr", self)
        # Interrupt state.  One cancel request delivers at most ONE
        # KeyboardInterrupt, and only while user code runs: on Windows the
        # simulated Ctrl+C can arrive late, after the fallback already stopped
        # the code, and must not hit the worker's own bookkeeping.
        self._irq_lock = threading.RLock()
        self._irq_armed = False
        self._irq_delivered = False
        self._main_ident = threading.main_thread().ident
        self.session.on_user_code_exit = self._disarm_interrupt
        self._handling = False
        # Every queued message gets a sequence number; a cancel request covers
        # all messages received before it, including ones not started yet
        # (the application may queue work while the worker is still starting).
        self._seq_in = 0
        self._cancel_upto = 0

    def current_exec_id(self) -> Optional[str]:
        return self.session.current_exec_id

    def _redirect_fds(self) -> None:
        devnull = os.open(os.devnull, os.O_RDONLY)
        os.dup2(devnull, 0)
        os.close(devnull)
        r, w = os.pipe()
        if sys.platform == "win32":
            import msvcrt

            # os.pipe() descriptors are text mode on Windows (CRLF translation,
            # Ctrl+Z = end of file); output forwarding must be byte-exact.
            msvcrt.setmode(r, os.O_BINARY)
            msvcrt.setmode(w, os.O_BINARY)
        os.dup2(w, 1)
        os.close(w)
        self._fd_reader = threading.Thread(target=self._forward_fd, args=(r,), name="fd1-forwarder", daemon=True)
        self._fd_reader.start()
        sys.stdin = open(os.devnull, "r")

    def _forward_fd(self, fd: int) -> None:
        with os.fdopen(fd, "rb", buffering=0) as f:
            while True:
                chunk = f.read(8192)
                if not chunk:
                    return
                try:
                    self.writer.send({"type": P.STREAM, "name": "stdout", "text": chunk.decode("utf-8", "replace"), "exec_id": None})
                except Exception:
                    return

    def _reader(self) -> None:
        try:
            while True:
                header, blobs = read_frame(self.proto_in)
                t = header.get("type")
                if t == P.INTERRUPT:
                    self._interrupt(header.get("exec_id"))
                elif t == P.COMPLETE:
                    try:
                        self.writer.send(self.session.completions(header))
                    except Exception:
                        pass
                elif t == P.SHUTDOWN:
                    self.inbox.put(None)
                    return
                else:
                    self._seq_in += 1
                    self.inbox.put((self._seq_in, header, blobs))
        except ChannelClosed:
            pass
        except Exception as exc:  # pragma: no cover - defensive
            try:
                sys.__stderr__.write("%s worker reader failed: %r\n" % (self.name, exc))
            except Exception:
                pass
        self.inbox.put(None)

    def _interrupt(self, exec_id: Optional[str]) -> None:
        """Runs on the protocol reader thread."""
        s = self.session
        _trace("interrupt received: exec_id=%r current=%r handling=%r user_code=%r depth=%d queued=%d"
               % (exec_id, s.current_exec_id, self._handling, s.running_user_code, getattr(s, "_user_depth", -1),
                  self.inbox.qsize()))
        if exec_id is not None and s.current_exec_id is not None and exec_id != s.current_exec_id:
            return
        self._cancel_upto = self._seq_in
        if self._handling:
            s.cancel_requested = True  # stops a batch between cells
        if not s.running_user_code:
            _trace("interrupt: no user code running; cancelling messages up to #%d" % self._cancel_upto)
            return
        with self._irq_lock:
            self._irq_armed = True
            self._irq_delivered = False
            token = (s.current_exec_id, _marker(s))
        _thread.interrupt_main()
        _trace("interrupt: interrupt_main() called")

        # Safety net: if the simulated Ctrl+C has no effect (handler replaced
        # by user code, native wait, platform quirk) raise KeyboardInterrupt in
        # the main thread directly.
        def fallback():
            import time

            time.sleep(0.5)
            with self._irq_lock:
                state = (self._irq_armed, self._irq_delivered, s.running_user_code,
                         (s.current_exec_id, _marker(s)) == token)
                if all((state[0], not state[1], state[2], state[3])):
                    self._irq_delivered = True
                    rc = _set_async_exc(self._main_ident, KeyboardInterrupt)
                    _trace("interrupt fallback: PyThreadState_SetAsyncExc(%r) -> %r" % (self._main_ident, rc))
                else:
                    _trace("interrupt fallback not needed: armed=%r delivered=%r user_code=%r same_work=%r" % state)
            time.sleep(1.5)
            if s.running_user_code and (s.current_exec_id, _marker(s)) == token:
                frame = sys._current_frames().get(self._main_ident)
                import traceback

                stack = "".join(traceback.format_stack(frame)) if frame is not None else "(no frame)"
                _trace("interrupt: user code still running 2 s after cancel; main thread stack:\n" + stack)

        threading.Thread(target=fallback, name="interrupt-fallback", daemon=True).start()

    def _on_sigint(self, signum, frame) -> None:
        """SIGINT handler (main thread): honour only an armed, undelivered cancel
        while user code runs; anything else is a stale or spurious signal."""
        with self._irq_lock:
            if not (self._irq_armed and not self._irq_delivered and self.session.running_user_code):
                _trace("SIGINT ignored: armed=%r delivered=%r user_code=%r"
                       % (self._irq_armed, self._irq_delivered, self.session.running_user_code))
                return
            self._irq_delivered = True
        _trace("SIGINT: raising KeyboardInterrupt in user code")
        raise KeyboardInterrupt

    def _disarm_interrupt(self) -> None:
        """Called on the main thread whenever the outermost user code returns."""
        if not self._irq_armed:
            return
        with self._irq_lock:
            if self._irq_delivered:
                # Drop an asynchronous KeyboardInterrupt that was scheduled but
                # not yet raised, so it cannot fire inside bookkeeping code.
                _set_async_exc(self._main_ident, None)
            self._irq_armed = False
        _trace("interrupt: user code finished; interrupt disarmed")

    def ready_message(self) -> Dict[str, Any]:
        import importlib.util

        packages = {}
        for name in self.probe_packages:
            try:
                from importlib.metadata import version

                packages[name] = version(name)
            except Exception:
                # Frozen builds may lack distribution metadata.
                try:
                    packages[name] = "available" if importlib.util.find_spec(name) is not None else None
                except Exception:
                    packages[name] = None
        return {
            "type": P.READY,
            "protocol": self.protocol_version,
            "role": self.role,
            "pid": os.getpid(),
            "python": platform.python_version(),
            "implementation": platform.python_implementation(),
            "executable": sys.executable,
            "prefix": sys.prefix,
            "packages": packages,
        }

    def run(self) -> int:
        signal.signal(signal.SIGINT, self._on_sigint)
        threading.Thread(target=self._reader, name="protocol-reader", daemon=True).start()
        delay = os.environ.get(self.start_delay_env) if self.start_delay_env else None
        if delay:  # tests: simulate a slow start-up (as on some Windows machines)
            import time

            time.sleep(float(delay))
        self.writer.send(self.ready_message())
        while True:
            try:
                item = self.inbox.get()
            except KeyboardInterrupt:
                continue
            if item is None:
                break
            seq, header, blobs = item
            self.session.cancel_requested = seq <= self._cancel_upto
            self._handling = True
            try:
                self.session.handle(header, blobs)
            except KeyboardInterrupt:
                # Interrupt arrived outside user code; nothing left to cancel.
                continue
            except Exception as exc:
                import traceback

                try:
                    self.writer.send({
                        "type": P.LOG,
                        "level": "error",
                        "message": "kernel error while handling %r: %s" % (header.get("type"), exc),
                        "traceback": traceback.format_exc(),
                    })
                except Exception:
                    break
            finally:
                self._handling = False
                self.session.cancel_requested = False
                try:
                    sys.stdout.flush()
                    sys.stderr.flush()
                except Exception:
                    pass
        return 0


def serve(session_factory: Callable[..., Any], argv: Optional[List[str]] = None,
          roles: Sequence[str] = ("session",), **host_options: Any) -> int:
    """Run a worker: pick the role from *argv*, serve until shutdown, return the exit code."""
    argv = list(sys.argv[1:] if argv is None else argv)
    role = roles[0]
    for arg in argv:
        if arg in roles:
            role = arg
    host = WorkerHost(role, session_factory, **host_options)
    code = host.run()
    try:
        host.proto_out.flush()
    except Exception:
        pass
    return code
