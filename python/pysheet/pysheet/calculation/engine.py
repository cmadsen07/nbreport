"""Reactive calculation engine and runtime coordinator.

The engine sits between the workbook model and the Python worker
processes.  It

* mirrors model changes into the authoritative session (and the optional
  parallel pool),
* invalidates formulas through the dynamic dependency graph,
* schedules evaluation batches (serial by default; cells flagged
  ``parallel`` may run in pool workers),
* rejects stale results using per-formula generation numbers,
* applies script edits as individually undoable commands, with rollback,
* runs definition code only when explicitly asked (``initialize`` /
  ``run_definitions``).

All public methods and :meth:`process_messages` must be called from the
owner thread (the GUI thread).  Worker callbacks only enqueue messages and
call the ``notify`` hook, which the GUI uses to schedule
:meth:`process_messages`.
"""

from __future__ import annotations

import collections
import itertools
import os
import queue
import re
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterable, List, Optional, Set, Tuple

from pysheet.core import commands as C
from pysheet.core import events as ev
from pysheet.core.cell import CalcState, CellContent, CellType
from pysheet.core.charts import chart_of
from pysheet.core.controls import control_of, describe as describe_control, has_code
from pysheet.core.workbook import Key, Workbook
from pysheet.core.worksheet import Worksheet
from pysheet.kernel import protocol as P
from pysheet.kernel.addressing import format_cell
from pyshared.kernel.values import OpaqueValue, ValueDecodeError, decode_value, encode_value
from pysheet.runtime.environment import PythonEnvironment, missing_package_hint, resolve_environment
from pyshared.runtime.process import WorkerProcess, WorkerStartError

from .graph import DependencyGraph

_MODULE_RE = re.compile(r"No module named '([^']+)'")


class NotTrustedError(RuntimeError):
    pass


class NotInitializedError(RuntimeError):
    pass


# --------------------------------------------------------------------------
# Engine events (for GUI / tests)
# --------------------------------------------------------------------------


@dataclass
class ConsoleEvent:
    stream: str          # stdout | stderr | info | error
    text: str
    source: str = "session"
    exec_id: Optional[str] = None


@dataclass
class StatusEvent:
    busy: bool
    message: str = ""
    pending: int = 0


@dataclass
class ProgressEvent:
    exec_id: Optional[str]
    key: Optional[Key]
    fraction: Optional[float]
    message: str


@dataclass
class RunDoneEvent:
    exec_id: str
    scope: str
    target: Optional[str]
    error: Optional[str]
    traceback: Optional[str]
    changed: List[str] = field(default_factory=list)


@dataclass
class ScriptDoneEvent:
    exec_id: str
    key: Optional[Key]
    error: Optional[str]
    traceback: Optional[str]
    rolled_back: int
    applied: int
    result: Optional[str]
    label: Optional[str] = None


@dataclass
class RuntimeEvent:
    state: str           # stopped | starting | ready | crashed
    message: str = ""
    info: Optional[dict] = None


@dataclass
class CancelUnresponsiveEvent:
    seconds: float


@dataclass
class HistoryRecord:
    exec_id: str
    kind: str            # calc | run | script | console | callback
    label: str
    started: float       # time.time()
    finished: Optional[float] = None
    status: str = "running"   # running | ok | error | cancelled
    message: str = ""

    @property
    def duration(self) -> Optional[float]:
        return None if self.finished is None else self.finished - self.started


@dataclass
class HistoryEvent:
    record: HistoryRecord


# --------------------------------------------------------------------------


class _Pool:
    """Optional pool of worker processes for parallel-flagged formulas."""

    def __init__(self) -> None:
        self.workers: List[WorkerProcess] = []
        self.busy: Dict[WorkerProcess, Key] = {}
        self.defs_version: Dict[WorkerProcess, int] = {}

    def idle(self) -> List[WorkerProcess]:
        return [w for w in self.workers if w.alive and w not in self.busy]


class Engine:
    def __init__(self, workbook: Workbook, undo_stack: Optional[C.UndoStack] = None, *,
                 trusted: bool = False, global_python: Optional[str] = None,
                 notify: Optional[Callable[[], None]] = None, cancel_grace: float = 5.0):
        self.wb = workbook
        self.undo = undo_stack or C.UndoStack(workbook)
        self.trusted = trusted
        self.global_python = global_python
        self.cancel_grace = cancel_grace
        self.notify = notify or (lambda: None)
        self.listeners: List[Callable[[object], None]] = []

        self.graph = DependencyGraph()
        self.gen: Dict[Key, int] = {}
        self.pending: Set[Key] = set()
        self.waiting: Dict[Key, Key] = {}
        self.inflight: Dict[Key, Tuple[str, int]] = {}  # key -> (target, gen)
        self._batch_counter = itertools.count(1)
        self._batch_inflight: Optional[int] = None
        # Input revision tracking: results computed from inputs that changed
        # after dispatch are rejected even when the formula's dependencies
        # were not known at dispatch time.
        self._seq = 0
        self._change_log: "collections.deque[Tuple[int, Key]]" = collections.deque()
        self._dispatch_seq: Dict[Key, int] = {}

        self.session: Optional[WorkerProcess] = None
        self.env: Optional[PythonEnvironment] = None
        self.runtime_info: Optional[dict] = None
        self.initialized = False
        self._initializing: Set[str] = set()
        self._outstanding: Dict[str, str] = {}  # exec_id/batch -> kind
        self._runs: Dict[str, Tuple[str, Optional[str]]] = {}
        self._def_log: Dict[Tuple[str, Optional[str]], str] = {}
        self._def_version = 0
        self._force_recalc = False
        self._cancel_deadline: Optional[float] = None
        self._unresponsive_reported = False
        self._hinted_modules: Set[str] = set()
        self._results_changed: Set[Key] = set()
        self._pool = _Pool()
        self._suspend_sync = 0
        self.base_dir: Optional[str] = None
        self.history: List[HistoryRecord] = []
        self._history_by_id: Dict[str, HistoryRecord] = {}
        self._completion_counter = itertools.count(1)
        self._completion_callbacks: Dict[int, Callable[[str, List[Tuple[str, str]]], None]] = {}
        self._console_ids: Set[str] = set()
        # Control callbacks / on_change events wait until calculation settles.
        self._pending_events: List[Tuple[dict, list, str, str]] = []
        self._event_sent_at: Dict[str, float] = {}
        self._handler_count = 0
        # Charts with refresh='manual' only recalculate when explicitly asked.
        self._refresh_ok: Set[Key] = set()
        self._render_counter = itertools.count(1)
        self._render_callbacks: Dict[int, Callable[[Optional[Any], Optional[str]], None]] = {}
        # Conditional formatting: re-evaluated in the session once calculation settles.
        self._cf_dirty = True
        self._cf_req: Optional[int] = None
        self._cf_counter = itertools.count(1)
        self.cf_errors: Dict[str, str] = {}     # rule id -> first error message

        self._inbox: "queue.Queue[Tuple[WorkerProcess, dict, list]]" = queue.Queue()
        self.wb.subscribe(self._on_model_event)
        for key in self.wb.iter_formula_keys():
            self.graph.ensure(key)
            cell = self.wb.cell(key)
            if cell.state is CalcState.PENDING:
                self.pending.add(key)
                self.gen[key] = 1

    # ------------------------------------------------------------ listeners
    def subscribe(self, fn: Callable[[object], None]) -> None:
        self.listeners.append(fn)

    def _emit(self, event: object) -> None:
        for fn in list(self.listeners):
            fn(event)

    def _console(self, stream: str, text: str, source: str = "engine", exec_id: Optional[str] = None) -> None:
        self._emit(ConsoleEvent(stream, text if text.endswith("\n") else text + "\n", source, exec_id))

    def _status(self, message: str = "") -> None:
        self._emit(StatusEvent(self.busy, message, len(self.pending)))

    # ---------------------------------------------------------------- state
    @property
    def busy(self) -> bool:
        return bool(self._outstanding) or bool(self._pool.busy) or bool(self._render_callbacks) \
            or self._cf_req is not None

    @property
    def runtime_running(self) -> bool:
        return self.session is not None and self.session.alive

    @property
    def auto_recalc(self) -> bool:
        return bool(self.wb.settings.get("auto_recalc", True))

    def environment(self) -> PythonEnvironment:
        return resolve_environment(self.wb.settings.get("python_executable"), self.global_python)

    def set_trusted(self, trusted: bool) -> None:
        self.trusted = trusted
        if not trusted:
            self.stop_runtime()

    # ---------------------------------------------------------- runtime
    def _on_worker_message(self, proc: WorkerProcess, header: dict, blobs: list) -> None:
        self._inbox.put((proc, header, blobs))
        self.notify()

    def _on_worker_exit(self, proc: WorkerProcess, code: Optional[int], tail: str) -> None:
        self._inbox.put((proc, {"type": "_exit", "code": code, "tail": tail}, []))
        self.notify()

    def _spawn(self, role: str) -> WorkerProcess:
        env = self.env or self.environment()
        cwd = None
        proc = WorkerProcess(env.worker_command(role), role, self._on_worker_message, self._on_worker_exit, cwd=cwd)
        proc.start()
        return proc

    def start_runtime(self) -> None:
        """Start the session process and send it the workbook snapshot."""
        if not self.trusted:
            raise NotTrustedError("this workbook is not trusted; Python execution is disabled")
        if self.runtime_running:
            return
        self.env = self.environment()
        self._emit(RuntimeEvent("starting", "Starting %s…" % self.env.label))
        try:
            self.session = self._spawn("session")
        except WorkerStartError as exc:
            self.session = None
            self._emit(RuntimeEvent("crashed", str(exc)))
            raise
        self._outstanding.clear()
        self._batch_inflight = None
        self.inflight.clear()
        self.waiting.clear()
        header, blobs = self._snapshot()
        self.session.send(header, blobs)

    def stop_runtime(self, message: str = "Python session stopped") -> None:
        procs = ([self.session] if self.session else []) + list(self._pool.workers)
        self.session = None
        self._pool = _Pool()
        for p in procs:
            p._on_exit = lambda *a: None
            p.kill() if p.alive else None
        self._after_runtime_loss()
        self._emit(RuntimeEvent("stopped", message))
        self._status()

    def restart_runtime(self) -> None:
        self.stop_runtime("Python session restarted; press Run to initialise definitions")

    def _after_runtime_loss(self) -> None:
        self.initialized = False
        self._initializing.clear()
        self._outstanding.clear()
        self._batch_inflight = None
        self._cancel_deadline = None
        for key in list(self.inflight):
            self._set_state(key, CalcState.PENDING)
        self.inflight.clear()
        self.waiting.clear()
        self._runs.clear()
        self._dispatch_seq.clear()
        self._change_log.clear()
        for exec_id in list(self._history_by_id):
            self._history_finish(exec_id, "cancelled", "session stopped")
        self._completion_callbacks.clear()
        self._console_ids.clear()
        self._pending_events.clear()
        self._event_sent_at.clear()
        self._handler_count = 0
        self._render_callbacks.clear()
        self._cf_req = None
        self._cf_dirty = True

    def shutdown(self) -> None:
        procs = ([self.session] if self.session else []) + list(self._pool.workers)
        self.session = None
        self._pool = _Pool()
        for p in procs:
            p._on_exit = lambda *a: None
            if p.alive:
                p.shutdown(timeout=2.0)
        self.wb.unsubscribe(self._on_model_event)

    def _broadcast(self, header: dict, blobs: Optional[list] = None, include_session: bool = True) -> None:
        if include_session and self.session is not None:
            self.session.send(header, blobs)
        for w in self._pool.workers:
            w.send(header, blobs)

    # ----------------------------------------------------------- snapshot
    def _cell_op(self, key: Key, blobs: list, include_cache: bool = False) -> dict:
        cell = self.wb.cell(key)
        if cell is None:
            return {"op": "cell", "key": list(key), "kind": None}
        op: Dict[str, Any] = {"op": "cell", "key": list(key), "kind": cell.kind.value}
        if cell.source is not None:
            op["source"] = cell.source
        if cell.kind is CellType.VALUE:
            op["value"] = encode_value(cell.value, blobs)
        elif cell.kind is CellType.FORMULA and include_cache:
            if cell.error is not None:
                op["error"] = cell.error
            elif cell.value is not None:
                op["value"] = encode_value(cell.value, blobs)
        if cell.style_id:
            op["style"] = self.wb.styles.get(cell.style_id).to_dict()
        ctl = control_of(cell)
        if ctl is not None:
            op["control"] = ctl
        ch = chart_of(cell)
        if ch is not None:
            op["chart"] = ch
        return op

    def _snapshot(self) -> Tuple[dict, list]:
        blobs: list = []
        ops: List[dict] = []
        for sheet in self.wb.sheets:
            for (r, c) in sheet.cells:
                ops.append(self._cell_op((sheet.id, r, c), blobs, include_cache=True))
            for (ar, ac), region in sheet.spill_regions.items():
                grid = [[None] * (region[3] - region[1] + 1) for _ in range(region[2] - region[0] + 1)]
                anchor = sheet.cells.get((ar, ac))
                grid[0][0] = anchor.value if anchor is not None else None
                for (r, c), owner in sheet.spill_owner.items():
                    if owner == (ar, ac):
                        grid[r - region[0]][c - region[1]] = sheet.spill_values.get((r, c))
                ops.append({"op": "result", "key": [sheet.id, ar, ac],
                            "value": encode_value(grid[0][0], blobs), "error": None,
                            "spill": {"region": list(region), "values": encode_value(grid, blobs)}})
        ops.append({"op": "sources", "modules": dict(self.wb.modules)})
        ops.append({"op": "sys_path", "paths": self.module_paths()})
        ops.append({"op": "base_dir", "path": self.base_dir})
        header = {"type": P.LOAD, "sheets": [{"id": s.id, "name": s.name} for s in self.wb.sheets], "ops": ops}
        return header, blobs

    # ------------------------------------------------------- model events
    def _on_model_event(self, event: object) -> None:
        if isinstance(event, ev.CondFormatsChanged):
            self._cf_dirty = True
            sheet = self.wb.sheet(event.sheet_id) if any(s.id == event.sheet_id for s in self.wb.sheets) else None
            if sheet is not None and not sheet.cond_formats:
                self.wb.put_cf_styles(sheet.id, {})   # no rules left: plain formatting at once
            self.notify()
            return
        if isinstance(event, ev.CellsChanged):
            if event.content:
                self._cf_dirty = True
            self._sync_cells(event.keys, content=event.content)
            if event.content:
                self._invalidate_cells(event.keys)
                if event.origin in (None, "control"):
                    self._queue_change_event(event)
        elif isinstance(event, ev.SheetsChanged):
            self._on_sheets_changed(event)
        elif isinstance(event, ev.CodeChanged):
            if event.scope == "module" and (self.session or self._pool.workers):
                if event.removed:
                    self._broadcast({"type": P.APPLY, "ops": [{"op": "sources", "removed_modules": [event.target]}]})
                else:
                    self._broadcast({"type": P.APPLY, "ops": [{"op": "sources", "modules": {event.target: self.wb.modules[event.target]}}]})
        elif isinstance(event, ev.FlagsChanged):
            self._on_flags_changed(event.keys)
        elif isinstance(event, ev.SettingsChanged):
            if "auto_recalc" in event.keys and self.auto_recalc:
                self.schedule()

    def _sync_cells(self, keys: Iterable[Key], content: bool) -> None:
        if self.session is None and not self._pool.workers:
            return
        blobs: list = []
        ops = []
        for key in keys:
            if content:
                ops.append(self._cell_op(key, blobs))
            else:
                cell = self.wb.cell(key)
                style = self.wb.styles.get(cell.style_id).to_dict() if cell is not None and cell.style_id else None
                ops.append({"op": "style", "key": list(key), "style": style})
        if ops:
            self._broadcast({"type": P.APPLY, "ops": ops}, blobs)

    def _on_sheets_changed(self, event: ev.SheetsChanged) -> None:
        sid = event.sheet_id
        if event.kind == "added":
            sheet = self.wb.sheet(sid)
            if self.session or self._pool.workers:
                self._broadcast({"type": P.APPLY, "ops": [{"op": "add_sheet", "id": sid, "name": sheet.name, "index": event.index}]})
            for (r, c), cell in sheet.cells.items():
                if cell.kind is CellType.FORMULA:
                    self.graph.ensure((sid, r, c))
            self._invalidate_text_mentions(sheet.name, errors_only=True)
        elif event.kind == "removed":
            if self.session or self._pool.workers:
                self._broadcast({"type": P.APPLY, "ops": [{"op": "remove_sheet", "id": sid}]})
            readers = self.graph.readers_of_sheet(sid)
            for k in self.graph.remove_sheet(sid):
                self.pending.discard(k)
                self.waiting.pop(k, None)
                self.inflight.pop(k, None)
                self.gen[k] = self.gen.get(k, 0) + 1
            self._mark_dirty(k for k in readers if k[0] != sid)
        elif event.kind == "renamed":
            sheet = self.wb.sheet(sid)
            if self.session or self._pool.workers:
                self._broadcast({"type": P.APPLY, "ops": [{"op": "rename_sheet", "id": sid, "name": sheet.name}]})
            dirty = self.graph.readers_of_sheet(sid)
            self._mark_dirty(dirty)
            self._invalidate_text_mentions(sheet.name)
        elif event.kind == "moved":
            if self.session or self._pool.workers:
                self._broadcast({"type": P.APPLY, "ops": [{"op": "order", "order": [s.id for s in self.wb.sheets]}]})

    def _invalidate_text_mentions(self, text: str, errors_only: bool = False) -> None:
        dirty = []
        for key in self.graph.formulas():
            cell = self.wb.cell(key)
            if cell is None or not cell.source or text not in cell.source:
                continue
            if errors_only and cell.error is None:
                continue
            dirty.append(key)
        self._mark_dirty(dirty)

    # ------------------------------------------------------- invalidation
    def _log_changes(self, keys: Iterable[Key]) -> None:
        if not self._dispatch_seq:
            self._change_log.clear()
            return
        self._seq += 1
        for k in keys:
            self._change_log.append((self._seq, k))

    def _changed_since(self, seq0: int, deps_cells, deps_ranges) -> bool:
        cells = set(deps_cells)
        for s, k in reversed(self._change_log):
            if s <= seq0:
                break
            if k in cells:
                return True
            for (sid, r1, c1, r2, c2) in deps_ranges:
                if k[0] == sid and r1 <= k[1] <= r2 and c1 <= k[2] <= c2:
                    return True
        return False

    def _prune_change_log(self) -> None:
        if not self._dispatch_seq:
            self._change_log.clear()
            return
        low = min(self._dispatch_seq.values())
        while self._change_log and self._change_log[0][0] <= low:
            self._change_log.popleft()

    def _invalidate_cells(self, keys: Iterable[Key]) -> None:
        changed: Set[Key] = set()
        formulas: Set[Key] = set()
        for key in keys:
            changed.add(key)
            cell = self.wb.cell(key)
            if cell is not None and cell.kind is CellType.FORMULA:
                self.graph.ensure(key)
                formulas.add(key)
            else:
                if key in self.graph:
                    self.graph.remove(key)
                self.pending.discard(key)
                self.waiting.pop(key, None)
                self.inflight.pop(key, None)
                self.gen[key] = self.gen.get(key, 0) + 1
                sheet = self.wb.sheet(key[0])
                region = sheet.spill_regions.get((key[1], key[2]))
                if region is not None:
                    self.wb.put_spill(key, None, None)
                    changed |= _region_keys(key[0], region)
        # A spill anchor's own key changing also frees its region.
        for key in formulas:
            sheet = self.wb.sheet(key[0])
            region = sheet.spill_regions.get((key[1], key[2]))
            if region is not None:
                changed |= _region_keys(key[0], region)
        self._log_changes(changed)
        dirty = formulas | self.graph.transitive_readers(changed)
        self._mark_dirty(dirty)

    def _mark_dirty(self, keys: Iterable[Key]) -> None:
        any_new = False
        for key in keys:
            cell = self.wb.cell(key)
            if cell is None or cell.kind is not CellType.FORMULA:
                continue
            self.gen[key] = self.gen.get(key, 0) + 1
            self.pending.add(key)
            self.waiting.pop(key, None)
            self.inflight.pop(key, None)
            if cell.state is not CalcState.PENDING:
                cell.state = CalcState.PENDING
                self._results_changed.add(key)
            any_new = True
        if any_new:
            self.schedule()

    def _set_state(self, key: Key, state: CalcState) -> None:
        cell = self.wb.cell(key)
        if cell is not None and cell.kind is CellType.FORMULA and cell.state is not state:
            cell.state = state
            self._results_changed.add(key)

    # ---------------------------------------------------------- scheduling
    @property
    def can_calculate(self) -> bool:
        return self.trusted and self.initialized and self.runtime_running and not self._initializing

    def recalculate_all(self) -> None:
        self._force_recalc = True
        self._refresh_ok |= set(self.graph.formulas())
        self._mark_dirty(list(self.graph.formulas()))
        self.schedule()

    def recalculate(self, keys: Iterable[Key]) -> None:
        keys = list(keys)
        self._force_recalc = True
        self._refresh_ok |= set(keys)
        self._mark_dirty(set(keys) | self.graph.transitive_readers(keys))
        self.schedule()

    def refresh_chart(self, key: Key) -> None:
        """Recalculate a chart (needed for refresh='manual', harmless otherwise)."""
        self.recalculate([key])

    def _is_manual(self, key: Key) -> bool:
        ch = chart_of(self.wb.cell(key))
        return bool(ch and ch.get("refresh") == "manual" and key not in self._refresh_ok)

    def _dispatchable(self) -> List[Key]:
        return [k for k in self.pending if k not in self.waiting and not self._is_manual(k)]

    def calculate_now(self) -> None:
        """Evaluate pending formulas even when automatic recalculation is off."""
        self._force_recalc = True
        self.schedule()

    def _is_parallel(self, key: Key) -> bool:
        cell = self.wb.cell(key)
        return bool(cell is not None and cell.flags and cell.flags.get("parallel"))

    def schedule(self) -> None:
        self._schedule()
        self._flush_events()

    def _schedule(self) -> None:
        if not self.can_calculate:
            return
        if not self.auto_recalc and not self._force_recalc:
            return
        candidates = [k for k in self._dispatchable() if k not in self.inflight]
        if not candidates:
            if not self.pending:
                self._force_recalc = False
            return
        parallel = [k for k in candidates if self._is_parallel(k)]
        serial = [k for k in candidates if not self._is_parallel(k)]
        if parallel:
            self._dispatch_parallel(parallel)
        if serial and self._batch_inflight is None:
            order = self.graph.topo_order(serial)
            batch_id = next(self._batch_counter)
            self._batch_inflight = batch_id
            exec_id = "calc-%d" % batch_id
            items = [[list(k), self.gen[k]] for k in order]
            pending = [[k[0], k[1], k[2], self.gen[k]] for k in self.pending]
            for k in order:
                self.inflight[k] = ("session", self.gen[k])
                self._dispatch_seq[k] = self._seq
                self._set_state(k, CalcState.RUNNING)
            self._outstanding[exec_id] = "batch"
            self._history_start(exec_id, "calc", "Calculate %d cell%s" % (len(order), "" if len(order) == 1 else "s"))
            self.session.send({"type": P.EVALUATE, "batch_id": batch_id, "exec_id": exec_id,
                               "items": items, "pending": pending})
            self._status("Calculating %d cell%s…" % (len(order), "" if len(order) == 1 else "s"))

    # -------------------------------------------------------- parallel pool
    def _pool_size(self) -> int:
        n = int(self.wb.settings.get("parallel_workers") or 0)
        if n <= 0:
            n = max(1, min(4, (os.cpu_count() or 2) - 1))
        return n

    def _ensure_pool(self) -> None:
        if self._pool.workers:
            return
        header, blobs = self._snapshot()
        for _ in range(self._pool_size()):
            w = self._spawn("pool")
            w.send(header, blobs)
            self._pool.workers.append(w)
            self._pool.defs_version[w] = -1
        # Pool mirrors also need results computed so far.
        self._sync_results_to_pool(list(self.graph.formulas()))

    def _sync_results_to_pool(self, keys: Iterable[Key]) -> None:
        blobs: list = []
        ops = []
        for key in keys:
            cell = self.wb.cell(key)
            if cell is None or cell.kind is not CellType.FORMULA or cell.state not in (CalcState.FRESH, CalcState.ERROR):
                continue
            ops.append({"op": "result", "key": list(key), "gen": self.gen.get(key),
                        "value": encode_value(cell.value, blobs) if cell.error is None else None,
                        "error": cell.error, "spill": self._spill_payload(key, blobs)})
        if ops:
            for w in self._pool.workers:
                w.send({"type": P.APPLY, "ops": ops}, blobs)

    def _spill_payload(self, key: Key, blobs: list) -> Optional[dict]:
        sheet = self.wb.sheet(key[0])
        region = sheet.spill_regions.get((key[1], key[2]))
        if region is None:
            return None
        grid = [[None] * (region[3] - region[1] + 1) for _ in range(region[2] - region[0] + 1)]
        grid[0][0] = sheet.cells[(key[1], key[2])].value
        for (r, c), owner in sheet.spill_owner.items():
            if owner == (key[1], key[2]):
                grid[r - region[0]][c - region[1]] = sheet.spill_values.get((r, c))
        return {"region": list(region), "values": encode_value(grid, blobs)}

    def _deps_ready(self, key: Key) -> bool:
        d = self.graph.deps(key)
        if d is None:
            return True
        if any(c in self.pending for c in d.cells):
            return False
        for (sid, r1, c1, r2, c2) in d.ranges:
            for p in self.pending:
                if p[0] == sid and r1 <= p[1] <= r2 and c1 <= p[2] <= c2 and p != key:
                    return False
        return True

    def _dispatch_parallel(self, keys: List[Key]) -> None:
        try:
            self._ensure_pool()
        except WorkerStartError as exc:
            self._console("error", "Cannot start parallel workers: %s" % exc)
            return
        for key in self.graph.topo_order(keys):
            if not self._deps_ready(key):
                continue
            idle = self._pool.idle()
            if not idle:
                break
            w = idle[0]
            if self._pool.defs_version.get(w) != self._def_version:
                for (scope, target), source in self._def_log.items():
                    hdr = {"type": P.RUN_CODE, "exec_id": "pooldefs", "scope": scope, "source": source}
                    if scope == P.SCOPE_SHEET:
                        hdr["sheet_id"] = target
                    elif scope == P.SCOPE_MODULE:
                        hdr["name"] = target
                    w.send(hdr)
                self._pool.defs_version[w] = self._def_version
            batch_id = next(self._batch_counter)
            pending = [[k[0], k[1], k[2], self.gen[k]] for k in self.pending]
            w.send({"type": P.EVALUATE, "batch_id": batch_id, "exec_id": "par-%d" % batch_id,
                    "items": [[list(key), self.gen[key]]], "pending": pending})
            self._pool.busy[w] = key
            self.inflight[key] = ("pool", self.gen[key])
            self._dispatch_seq[key] = self._seq
            self._set_state(key, CalcState.RUNNING)

    # ---------------------------------------------------- definitions / run
    def _require_runtime(self) -> None:
        if not self.trusted:
            raise NotTrustedError("this workbook is not trusted; Python execution is disabled")
        if not self.runtime_running:
            self.start_runtime()

    def _new_exec_id(self, prefix: str) -> str:
        return "%s-%s" % (prefix, uuid.uuid4().hex[:8])

    def _send_run(self, scope: str, target: Optional[str], source: str) -> str:
        exec_id = self._new_exec_id("run")
        header = {"type": P.RUN_CODE, "exec_id": exec_id, "scope": scope, "source": source}
        if scope == P.SCOPE_SHEET:
            header["sheet_id"] = target
        elif scope == P.SCOPE_MODULE:
            header["name"] = target
        self._runs[exec_id] = (scope, target)
        self._outstanding[exec_id] = "run"
        self._history_start(exec_id, "run", {"global": "Run global definitions", "sheet": "Run sheet definitions (%s)"
                                             % (self._sheet_name(target),), "module": "Run module %s" % target}.get(scope, scope))
        self.session.send(header)
        self._def_log[(scope, target)] = source
        return exec_id

    def initialize(self) -> List[str]:
        """Run all definitions (modules, global, sheets) then recalculate everything."""
        self._require_runtime()
        self._def_log.clear()
        # Re-import external modules from disk on every full Run; on_change
        # registrations are rebuilt by the definitions themselves.
        self._broadcast({"type": P.APPLY, "ops": [{"op": "sys_path", "paths": self.module_paths()},
                                                  {"op": "reset_events"}]})
        self._handler_count = 0
        self._pending_events.clear()
        ids = []
        for name, source in self.wb.modules.items():
            ids.append(self._send_run(P.SCOPE_MODULE, name, source))
        if self.wb.global_code.strip():
            ids.append(self._send_run(P.SCOPE_GLOBAL, None, self.wb.global_code))
        for sheet in self.wb.sheets:
            if sheet.code.strip():
                ids.append(self._send_run(P.SCOPE_SHEET, sheet.id, sheet.code))
        self._initializing = set(ids)
        self._console("info", "Initialising Python definitions (%d block%s)…" % (len(ids), "" if len(ids) == 1 else "s"))
        if not ids:
            self._finish_initialize()
        self._status("Initialising…")
        return ids

    def _finish_initialize(self) -> None:
        self._initializing.clear()
        self.initialized = True
        self._def_version += 1
        self._refresh_ok |= set(self.graph.formulas())
        self._mark_dirty(list(self.graph.formulas()))
        self._force_recalc = True
        self.schedule()

    def run_definitions(self, scope: str, target: Optional[str] = None) -> str:
        """Run one definitions block (explicit Run button)."""
        self._require_runtime()
        if scope == P.SCOPE_GLOBAL:
            source = self.wb.global_code
        elif scope == P.SCOPE_SHEET:
            source = self.wb.sheet(target).code
        elif scope == P.SCOPE_MODULE:
            source = self.wb.modules[target]
        else:
            raise ValueError(scope)
        if not self.initialized and not self._initializing:
            # The first Run in a session initialises everything (all blocks,
            # then a full recalculation); later Runs re-run just this block.
            ids = self.initialize()
            return ids[-1] if ids else ""
        return self._send_run(scope, target, source)

    def run_script(self, key: Key) -> str:
        cell = self.wb.cell(key)
        if cell is None or cell.kind is not CellType.SCRIPT:
            raise ValueError("%s is not a Script cell" % format_cell(key[1], key[2]))
        if not self.initialized and not self._initializing:
            raise NotInitializedError("press Run (initialise Python) before running scripts")
        self._require_runtime()
        exec_id = self._new_exec_id("script")
        self._outstanding[exec_id] = "script"
        self._history_start(exec_id, "script", "Script %s!%s" % (self._sheet_name(key[0]), format_cell(key[1], key[2])))
        self.session.send({"type": P.RUN_SCRIPT, "exec_id": exec_id, "key": list(key),
                           "label": "Script %s" % format_cell(key[1], key[2])})
        self._status("Running script %s…" % format_cell(key[1], key[2]))
        return exec_id

    def run_callback(self, source: str, sheet_id: str, label: str = "Callback") -> str:
        """Run inline callback code with script (write) permissions."""
        if not self.initialized and not self._initializing:
            raise NotInitializedError("press Run (initialise Python) before using callbacks")
        self._require_runtime()
        exec_id = self._new_exec_id("cb")
        self._outstanding[exec_id] = "script"
        self._history_start(exec_id, "callback", label)
        self.session.send({"type": P.RUN_SCRIPT, "exec_id": exec_id, "key": None, "sheet_id": sheet_id,
                           "source": source, "filename": "<%s>" % label, "label": label})
        return exec_id

    def run_console(self, source: str, sheet_id: str) -> str:
        """Execute interactive console input in the sheet namespace.

        Variables persist in the session; workbook writes are allowed (like a
        script) and are rolled back if the input raises.
        """
        if not self.initialized and not self._initializing:
            raise NotInitializedError("press Run (initialise Python) before using the console")
        self._require_runtime()
        exec_id = self._new_exec_id("con")
        self._outstanding[exec_id] = "script"
        self._console_ids.add(exec_id)
        first = source.strip().splitlines()[0] if source.strip() else ""
        self._history_start(exec_id, "console", first[:80])
        self.session.send({"type": P.RUN_SCRIPT, "exec_id": exec_id, "key": None, "sheet_id": sheet_id,
                           "source": source, "filename": "<console>", "label": "Console", "mode": "console"})
        return exec_id

    # ------------------------------------------------------------ charts
    def _on_flags_changed(self, keys) -> None:
        if self.session is None and not self._pool.workers:
            return
        ops = []
        for key in keys:
            cell = self.wb.cell(key)
            ops.append({"op": "flags", "key": list(key), "control": control_of(cell), "chart": chart_of(cell)})
        self._broadcast({"type": P.APPLY, "ops": ops})
        for key in keys:
            ch = chart_of(self.wb.cell(key))
            cell = self.wb.cell(key)
            img = getattr(cell, "value", None) if cell is not None else None
            if ch and getattr(img, "width", None) is not None and (img.width, img.height) != (ch["width"], ch["height"]):
                self.render_chart(key, ch["width"], ch["height"])
            if ch and ch.get("refresh") == "auto" and key in self.pending:
                self.schedule()

    def render_chart(self, key: Key, width: Optional[int] = None, height: Optional[int] = None,
                     limits: Optional[Dict[int, List[float]]] = None, reset: bool = False,
                     callback: Optional[Callable[[Optional[Any], Optional[str]], None]] = None,
                     store: bool = True, scale: Optional[float] = None) -> bool:
        """Ask the session to re-render a cell's live figure (no code is re-run).

        With *store* the new image replaces the cell's cached result; otherwise
        it is only handed to *callback* (e.g. a zoomed view in a window)."""
        cell = self.wb.cell(key)
        if not self.runtime_running or cell is None or cell.kind is not CellType.FORMULA or key in self.pending:
            return False
        ch = chart_of(cell) or {}
        req = next(self._render_counter)
        self._render_callbacks[req] = (callback, store)
        self.session.send({"type": P.RENDER, "req": req, "key": list(key), "gen": self.gen.get(key),
                           "width": width or ch.get("width"), "height": height or ch.get("height"),
                           "limits": {str(i): v for i, v in (limits or {}).items()}, "reset": reset,
                           "scale": scale})
        return True

    def _on_image(self, h: dict, blobs: list) -> None:
        cb, store = self._render_callbacks.pop(h.get("req"), (None, True))
        key = tuple(h["key"])
        if h.get("error"):
            if cb:
                cb(None, h["error"])
            return
        image = self._decode(h.get("value"), blobs)
        if store and h.get("gen") == self.gen.get(key) and key not in self.pending:
            cell = self.wb.cell(key)
            if cell is not None and cell.kind is CellType.FORMULA and cell.error is None:
                cell.value = image
                self._results_changed.add(key)
        if cb:
            cb(image, None)

    # ------------------------------------------------- controls / events
    def _event_values(self, content, blobs: list):
        if content is None or content.kind is not CellType.VALUE:
            return None
        return encode_value(content.value, blobs)

    def _queue_change_event(self, event: ev.CellsChanged) -> None:
        if not self._handler_count or not self.initialized or not self.runtime_running or not self.trusted:
            return
        blobs: list = []
        changes = []
        for key in sorted(event.keys):
            old = (event.old or {}).get(key)
            new = self.wb.content(key)
            changes.append([list(key), self._event_values(old, blobs), self._event_values(new, blobs)])
        header = {"type": P.RUN_SCRIPT, "mode": "events", "changes": changes,
                  "sheet_id": next(iter(event.keys))[0]}
        self._pending_events.append((header, blobs, "event", "on_change"))
        self._flush_events()

    def press_button(self, key: Key) -> Optional[str]:
        """Run a button's callback.  Returns the execution id (None: no callback)."""
        control = control_of(self.wb.cell(key))
        if control is None or control.get("type") != "button":
            raise ValueError("%s is not a button" % format_cell(key[1], key[2]))
        if not has_code(control):
            self._console("info", "%s has no callback." % describe_control(control))
            return None
        return self._send_control_callback(key, control, None, None, immediate=True)

    def control_changed(self, key: Key, value: Any, old_value: Any) -> Optional[str]:
        """A checkbox / dropdown / slider value was changed by the user."""
        control = control_of(self.wb.cell(key))
        if control is None or not has_code(control):
            return None
        if not (self.trusted and (self.initialized or self._initializing) and self.runtime_running):
            self._console("info", "%s changed; its callback did not run because Python is not initialised (press Run)."
                          % describe_control(control))
            return None
        return self._send_control_callback(key, control, value, old_value, immediate=False)

    def _send_control_callback(self, key: Key, control: dict, value: Any, old_value: Any, immediate: bool) -> str:
        if not self.initialized and not self._initializing:
            raise NotInitializedError("press Run (initialise Python) before using controls")
        self._require_runtime()
        blobs: list = []
        event = {"kind": control["type"], "key": list(key), "value": encode_value(value, blobs),
                 "old_value": encode_value(old_value, blobs)}
        event["control"] = control
        label = "%s %s" % (describe_control(control), format_cell(key[1], key[2]))
        header = {"type": P.RUN_SCRIPT, "mode": "call", "sheet_id": key[0], "label": label,
                  "filename": "<control %s!%s>" % (self._sheet_name(key[0]), format_cell(key[1], key[2])),
                  "call": {"callback": control.get("callback"), "code": control.get("code"), "event": event}}
        if immediate:
            return self._dispatch_event(header, blobs, "callback", label)
        exec_id = self._new_exec_id("cb")
        header["exec_id"] = exec_id
        self._pending_events.append((header, blobs, "callback", label))
        self._flush_events()
        return exec_id

    def _dispatch_event(self, header: dict, blobs: list, kind: str, label: str) -> str:
        exec_id = header.get("exec_id") or self._new_exec_id("cb" if kind == "callback" else "evt")
        header["exec_id"] = exec_id
        self._outstanding[exec_id] = "script"
        if kind == "event":
            self._event_sent_at[exec_id] = time.time()  # history only if a handler runs
        else:
            self._history_start(exec_id, kind, label)
        self.session.send(header, blobs)
        return exec_id

    def _settled(self) -> bool:
        if self._batch_inflight is not None or self._pool.busy or self._initializing:
            return False
        if self.auto_recalc or self._force_recalc:
            if self._dispatchable():
                return False
        return True

    def _flush_events(self) -> None:
        if not self._pending_events or not self.runtime_running:
            return
        if not self._settled():
            return
        events, self._pending_events = self._pending_events, []
        for header, blobs, kind, label in events:
            self._dispatch_event(header, blobs, kind, label)

    # ---------------------------------------------------------- completion
    def request_completions(self, text: str, sheet_id: Optional[str],
                            callback: Callable[[str, List[Tuple[str, str]]], None]) -> bool:
        """Ask the live session for completions; *callback* runs on the owner
        thread (from :meth:`process_messages`).  Returns False when no session."""
        if not self.runtime_running:
            return False
        req = next(self._completion_counter)
        self._completion_callbacks[req] = callback
        if len(self._completion_callbacks) > 50:
            for old in sorted(self._completion_callbacks)[:-50]:
                self._completion_callbacks.pop(old, None)
        self.session.send({"type": P.COMPLETE, "req_id": req, "text": text[-2000:], "sheet_id": sheet_id})
        return True

    # ------------------------------------------------------------- paths
    def set_base_dir(self, path: Optional[str]) -> None:
        """Folder of the workbook file (relative paths in scripts and module paths)."""
        self.base_dir = path
        if self.session is not None or self._pool.workers:
            self._broadcast({"type": P.APPLY, "ops": [{"op": "base_dir", "path": path}]})

    def module_paths(self) -> List[str]:
        out = []
        for p in self.wb.settings.get("module_paths") or []:
            if not isinstance(p, str) or not p.strip():
                continue
            p = os.path.expanduser(p.strip())
            if not os.path.isabs(p):
                p = os.path.join(self.base_dir or os.getcwd(), p)
            out.append(os.path.normpath(p))
        return out

    # ------------------------------------------------------------ history
    def _sheet_name(self, sheet_id: Optional[str]) -> str:
        try:
            return self.wb.sheet(sheet_id).name
        except Exception:
            return str(sheet_id)

    def _history_start(self, exec_id: str, kind: str, label: str) -> None:
        rec = HistoryRecord(exec_id, kind, label, time.time())
        self.history.append(rec)
        self._history_by_id[exec_id] = rec
        if len(self.history) > 1000:
            drop = self.history[:-1000]
            del self.history[:-1000]
            for r in drop:
                self._history_by_id.pop(r.exec_id, None)
        self._emit(HistoryEvent(rec))

    def _history_finish(self, exec_id: Optional[str], status: str, message: str = "") -> None:
        rec = self._history_by_id.pop(exec_id, None) if exec_id else None
        if rec is None:
            return
        rec.finished = time.time()
        rec.status = status
        rec.message = message
        self._emit(HistoryEvent(rec))

    def cancel(self) -> None:
        """Interrupt running user code; escalate if it does not respond."""
        if not self.busy:
            return
        if self.session is not None:
            self.session.interrupt()
        for w in self._pool.workers:
            w.interrupt()
        self._cancel_deadline = time.monotonic() + self.cancel_grace
        self._unresponsive_reported = False
        self._console("info", "Cancelling…")

    # ------------------------------------------------------ message pump
    def process_messages(self, timeout: Optional[float] = 0.0, max_messages: int = 10_000) -> int:
        """Handle queued worker messages on the owner thread."""
        handled = 0
        block = timeout is not None and timeout > 0
        while handled < max_messages:
            try:
                if block and handled == 0:
                    proc, header, blobs = self._inbox.get(timeout=timeout)
                else:
                    proc, header, blobs = self._inbox.get_nowait()
            except queue.Empty:
                break
            handled += 1
            try:
                self._handle(proc, header, blobs)
            except Exception as exc:  # pragma: no cover - defensive
                import traceback

                self._console("error", "internal engine error: %s\n%s" % (exc, traceback.format_exc()))
        self._check_cancel()
        self._flush_events()
        if self._results_changed:
            keys = self._results_changed
            self._results_changed = set()
            self._cf_dirty = True
            self.wb.notify_results(keys)
        self._maybe_eval_formats()
        if handled:
            self._status()
        return handled

    # ---------------------------------------------- conditional formatting
    def _formats_can_run(self) -> bool:
        return (self._cf_dirty and self._cf_req is None and self.trusted and self.runtime_running
                and self.initialized and not self._initializing and not self.busy)

    def _maybe_eval_formats(self) -> None:
        """Ask the session to evaluate the rules (after calculation settled)."""
        if not self._formats_can_run():
            return
        self._cf_dirty = False
        rules = {s.id: [dict(r) for r in s.cond_formats] for s in self.wb.sheets if s.cond_formats}
        for s in self.wb.sheets:
            if not s.cond_formats and s.cf_styles:
                self.wb.put_cf_styles(s.id, {})
        if not rules:
            self.cf_errors = {}
            return
        self._cf_req = next(self._cf_counter)
        self.session.send({"type": P.EVAL_FORMATS, "req": self._cf_req, "rules": rules})

    def refresh_formats(self) -> None:
        """Re-evaluate conditional formatting (e.g. after editing the rules)."""
        self._cf_dirty = True
        self.notify()

    def _on_formats(self, h: dict) -> None:
        from pysheet.core.condformat import RuleError, clean_style

        if h.get("req") != self._cf_req:
            return
        self._cf_req = None
        if h.get("cancelled") or h.get("styles") is None:
            return
        errors = dict(h.get("errors") or {})
        for rid, msg in errors.items():
            if self.cf_errors.get(rid) != msg:
                self._console("error", "Conditional formatting rule failed: %s" % msg)
        self.cf_errors = errors
        computed = h.get("styles") or {}
        for sheet in self.wb.sheets:
            styles = {}
            for r, c, st in computed.get(sheet.id, []):
                try:
                    clean = clean_style(st, strict=False)
                except RuleError:
                    continue
                if clean:
                    styles[(int(r), int(c))] = clean
            self.wb.put_cf_styles(sheet.id, styles)

    def wait_idle(self, timeout: float = 30.0) -> bool:
        """Process messages until no work is outstanding (tests / headless)."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.process_messages(timeout=0.05)
            if not self.busy and not self._initializing and self._inbox.empty() and not self._formats_can_run():
                if not (self.can_calculate and (self.auto_recalc or self._force_recalc) and self._dispatchable()):
                    return True
        return False

    def _check_cancel(self) -> None:
        if self._cancel_deadline is None:
            return
        if not self.busy:
            self._cancel_deadline = None
            return
        if time.monotonic() > self._cancel_deadline and not self._unresponsive_reported:
            self._unresponsive_reported = True
            self._emit(CancelUnresponsiveEvent(self.cancel_grace))

    def _handle(self, proc: WorkerProcess, h: dict, blobs: list) -> None:
        t = h.get("type")
        is_session = proc is self.session
        is_pool = proc in self._pool.workers
        if not is_session and not is_pool:
            return  # message from a process we already abandoned
        source = "session" if is_session else "worker %d" % (self._pool.workers.index(proc) + 1)
        if t == P.COMPLETIONS:
            cb = self._completion_callbacks.pop(h.get("req_id"), None)
            if cb is not None:
                cb(h.get("prefix", ""), [tuple(x) for x in h.get("items", [])])
        elif t == P.RESULT:
            self._on_result(h, blobs, from_pool=is_pool, proc=proc)
        elif t == P.NEEDS:
            self._on_needs(h, proc)
        elif t == P.BATCH_DONE:
            self._on_batch_done(h, proc, is_pool)
        elif t == P.STREAM:
            self._emit(ConsoleEvent(h.get("name", "stdout"), h.get("text", ""), source, h.get("exec_id")))
        elif t == "stderr":
            self._emit(ConsoleEvent("stderr", h.get("text", ""), source + " (native)"))
        elif t == P.PROGRESS:
            key = tuple(h["key"]) if h.get("key") else None
            self._emit(ProgressEvent(h.get("exec_id"), key, h.get("fraction"), h.get("message", "")))
        elif t == P.RUN_DONE:
            if is_session:
                self._on_run_done(h)
            elif h.get("error"):
                self._console("error", "[%s] definitions failed: %s" % (source, h["error"]))
        elif t == P.SCRIPT_DONE:
            self._on_script_done(h, blobs)
        elif t == P.READY:
            self.runtime_info = h if is_session else self.runtime_info
            if is_session:
                self._emit(RuntimeEvent("ready", "Python %s ready" % h.get("python"), h))
        elif t == P.IMAGE:
            self._on_image(h, blobs)
        elif t == P.FORMATS:
            self._on_formats(h)
        elif t == P.LOG:
            self._console("error" if h.get("level") == "error" else "info", "[%s] %s" % (source, h.get("message")))
            if h.get("traceback"):
                self._console("error", h["traceback"])
        elif t == "_exit":
            self._on_exit(proc, h, is_session)

    def _on_exit(self, proc: WorkerProcess, h: dict, is_session: bool) -> None:
        if is_session:
            self.session = None
            for w in self._pool.workers:
                w._on_exit = lambda *a: None
                w.kill()
            self._pool = _Pool()
            self._after_runtime_loss()
            msg = "The Python session exited unexpectedly (code %s)." % h.get("code")
            if h.get("tail"):
                msg += "\n" + h["tail"].strip()[-4000:]
            self._console("error", msg)
            self._emit(RuntimeEvent("crashed", msg))
        else:
            key = self._pool.busy.pop(proc, None)
            self._pool.workers.remove(proc)
            if key is not None:
                self.inflight.pop(key, None)
                self._set_state(key, CalcState.PENDING)
            self._console("error", "A parallel worker exited (code %s)." % h.get("code"))
            self.schedule()

    def _decode(self, tree: Any, blobs: list) -> Any:
        try:
            return decode_value(tree, blobs)
        except ValueDecodeError as exc:
            return OpaqueValue("?", "<value could not be transferred: %s>" % exc)

    def _on_result(self, h: dict, blobs: list, from_pool: bool, proc: WorkerProcess) -> None:
        key = tuple(h["key"])
        gen = h.get("gen")
        cur = self.inflight.get(key)
        if gen is None or gen != self.gen.get(key) or key not in self.pending:
            return  # stale
        if cur is not None and cur[1] == gen:
            self.inflight.pop(key, None)
        seq0 = self._dispatch_seq.pop(key, None)
        deps_cells = [tuple(k) for k in h.get("deps", [])]
        deps_ranges = [tuple(r) for r in h.get("range_deps", [])]
        if seq0 is not None and self._changed_since(seq0, deps_cells, deps_ranges):
            self.graph.set(key, deps_cells, deps_ranges, h.get("names", []))
            self._prune_change_log()
            self._mark_dirty([key])  # computed from outdated inputs
            return
        self._prune_change_log()
        cell = self.wb.cell(key)
        if cell is None or cell.kind is not CellType.FORMULA:
            self.pending.discard(key)
            return
        if h.get("gone"):
            self.pending.discard(key)
            return
        self.graph.set(key, deps_cells, deps_ranges, h.get("names", []))
        error = h.get("error")
        if error is not None:
            self._annotate_missing_module(error)
            self.wb.put_result(key, None, error, CalcState.ERROR)
        else:
            self.wb.put_result(key, self._decode(h.get("value"), blobs), None, CalcState.FRESH)
        self.pending.discard(key)
        self._refresh_ok.discard(key)
        self._results_changed.add(key)
        ch = chart_of(cell)
        img = cell.value
        if ch and error is None and getattr(img, "width", None) is not None and (img.width, img.height) != (ch["width"], ch["height"]):
            self.render_chart(key, ch["width"], ch["height"])  # options changed while it was calculating
        # Spill bookkeeping
        sheet = self.wb.sheet(key[0])
        old_region = sheet.spill_regions.get((key[1], key[2]))
        spill = h.get("spill")
        if spill:
            region = tuple(spill["region"])
            grid = self._decode(spill["values"], blobs)
            if not isinstance(grid, list):
                grid = None
                region = None
        else:
            region, grid = None, None
        if old_region is not None or region is not None:
            self.wb.put_spill(key, region, grid)
            touched = set()
            if old_region:
                touched |= _region_keys(key[0], old_region)
            if region:
                touched |= _region_keys(key[0], region)
            touched.discard(key)
            self._results_changed |= touched
            readers = set()
            for k in touched:
                readers |= self.graph.readers_of(k)
            readers.discard(key)
            self._mark_dirty([r for r in readers if r not in self.pending])
        # Mirror pool results into the session (and other pool workers).
        if from_pool:
            op = {"op": "result", "key": list(key), "gen": gen, "value": h.get("value"), "error": error, "spill": spill}
            if self.session is not None:
                self.session.send({"type": P.APPLY, "ops": [op]}, blobs)
            for w in self._pool.workers:
                if w is not proc:
                    w.send({"type": P.APPLY, "ops": [op]}, blobs)
        elif self._pool.workers:
            op = {"op": "result", "key": list(key), "gen": gen, "value": h.get("value"), "error": error, "spill": spill}
            for w in self._pool.workers:
                w.send({"type": P.APPLY, "ops": [op]}, blobs)
        # Wake formulas waiting on this one.
        woken = [k for k, missing in self.waiting.items() if missing == key]
        for k in woken:
            del self.waiting[k]
        if woken:
            self.schedule()

    def _annotate_missing_module(self, error: dict) -> None:
        m = _MODULE_RE.search(error.get("message") or "")
        if not m:
            return
        module = m.group(1)
        hint = missing_package_hint(module, self.env or self.environment())
        error["hint"] = hint
        if module not in self._hinted_modules:
            self._hinted_modules.add(module)
            self._console("error", hint)

    def _on_needs(self, h: dict, proc: WorkerProcess) -> None:
        key = tuple(h["key"])
        missing = tuple(h["missing"])
        if h.get("gen") != self.gen.get(key) or key not in self.pending:
            return
        self.inflight.pop(key, None)
        if missing not in self.pending:
            self.schedule()  # dependency finished meanwhile: just retry
            return
        # Cycle through waiting chain?
        chain = [key]
        x = missing
        while x in self.waiting and x not in chain:
            chain.append(x)
            x = self.waiting[x]
        if x in chain or x == key:
            labels = " → ".join(format_cell(k[1], k[2]) for k in chain + [chain[0]])
            for k in chain:
                self.waiting.pop(k, None)
                self.pending.discard(k)
                self.inflight.pop(k, None)
                self.wb.put_result(k, None, {"kind": P.ERR_CYCLE, "message": "Circular reference: " + labels,
                                             "traceback": None, "origin": list(k)}, CalcState.ERROR)
                self._results_changed.add(k)
            return
        self.waiting[key] = missing
        self._set_state(key, CalcState.PENDING)

    def _on_batch_done(self, h: dict, proc: WorkerProcess, is_pool: bool) -> None:
        if is_pool:
            key = self._pool.busy.pop(proc, None)
            if key is not None and self.inflight.get(key, ("",))[0] == "pool":
                # Result never arrived (cancelled / needs) – leave pending.
                self.inflight.pop(key, None)
        else:
            if h.get("batch_id") == self._batch_inflight:
                self._batch_inflight = None
            self._outstanding.pop("calc-%s" % h.get("batch_id"), None)
            self._history_finish("calc-%s" % h.get("batch_id"), "cancelled" if h.get("cancelled") else "ok")
            for k, (target, g) in list(self.inflight.items()):
                if target == "session":
                    self.inflight.pop(k, None)
                    if k in self.pending:
                        self._set_state(k, CalcState.PENDING)
        if h.get("cancelled"):
            self._console("info", "Calculation cancelled.")
            # Cancelled formulas carry a 'cancelled' error; do not immediately restart them.
            self._force_recalc = False
            return
        self.schedule()

    def _on_run_done(self, h: dict) -> None:
        exec_id = h.get("exec_id")
        self._outstanding.pop(exec_id, None)
        self._handler_count = int(h.get("handlers") or 0)
        self._history_finish(exec_id, "error" if h.get("error") else "ok", h.get("error") or "")
        scope, target = self._runs.pop(exec_id, (h.get("scope"), h.get("sheet_id") or h.get("name")))
        if h.get("error"):
            label = {"global": "global definitions", "sheet": "sheet definitions", "module": "module %s" % target}.get(scope, scope)
            self._console("error", "Error in %s: %s" % (label, h["error"]))
            if h.get("traceback"):
                self._console("error", h["traceback"])
        self._emit(RunDoneEvent(exec_id, scope, target, h.get("error"), h.get("traceback"), h.get("changed", [])))
        if exec_id in self._initializing:
            self._initializing.discard(exec_id)
            if not self._initializing:
                self._console("info", "Definitions initialised.")
                self._finish_initialize()
            return
        self._def_version += 1
        users = self.graph.users_of_names(h.get("changed", []))
        if scope == P.SCOPE_SHEET:
            users = {k for k in users if k[0] == target}
        if users:
            self._force_recalc = True
        self._mark_dirty(users)
        self.schedule()

    def _on_script_done(self, h: dict, blobs: list) -> None:
        exec_id = h.get("exec_id")
        self._outstanding.pop(exec_id, None)
        if h.get("handlers") is not None:
            self._handler_count = int(h["handlers"])
        sent_at = self._event_sent_at.pop(exec_id, None)
        if sent_at is not None:
            if not h.get("ran") and not h.get("error"):
                self.schedule()
                return  # change event with no matching handler: nothing to report
            self._history_start(exec_id, "event", h.get("label") or "on_change")
            self._history_by_id[exec_id].started = sent_at
        key = tuple(h["key"]) if h.get("key") else None
        applied = 0
        error = h.get("error")
        tb = h.get("traceback")
        rolled_back = h.get("rolled_back", 0)
        if error is None and h.get("edits"):
            applied, error = self._apply_script_edits(exec_id, h["edits"], blobs, h.get("label"))
            if error is not None:
                rolled_back = applied
                applied = 0
        label = h.get("label") or "Script"
        is_console = exec_id in self._console_ids
        self._console_ids.discard(exec_id)
        self._history_finish(exec_id, ("cancelled" if error and "cancelled" in error.lower() else "error") if error else "ok",
                             error or ("%d change%s" % (applied, "" if applied == 1 else "s") if applied else ""))
        if is_console:
            if error is not None:
                self._console("error", tb or error)
                if rolled_back:
                    self._console("info", "%d workbook change%s rolled back." % (rolled_back, "" if rolled_back == 1 else "s"))
            elif h.get("result") is not None:
                self._emit(ConsoleEvent("stdout", h["result"] + "\n", "console", exec_id))
            self._emit(ScriptDoneEvent(exec_id, key, error, tb, rolled_back, applied, h.get("result"), label))
            self.schedule()
            return
        if error is not None:
            self._console("error", "%s failed: %s" % (label, error))
            if tb:
                self._console("error", tb)
            if rolled_back:
                self._console("info", "%d workbook change%s rolled back. External side effects (files, Python objects) were not undone."
                              % (rolled_back, "" if rolled_back == 1 else "s"))
        elif h.get("result") is not None:
            self._console("stdout", "%s → %s" % (label, h["result"]))
        self._emit(ScriptDoneEvent(exec_id, key, error, tb, rolled_back, applied, h.get("result"), label))
        self.schedule()

    def _apply_script_edits(self, exec_id: str, edits: List[dict], blobs: list,
                            exec_label: Optional[str] = None) -> Tuple[int, Optional[str]]:
        pushed: List[C.Command] = []
        origin = "script:%s" % exec_id
        prefix = exec_label or "Script"
        touched: Set[Key] = set()
        try:
            for e in edits:
                op = e["op"]
                if op == "cell":
                    k = tuple(e["key"])
                    touched.add(k)
                    kind = e.get("kind")
                    if kind is None:
                        content = CellContent.blank()
                    elif kind == P.KIND_VALUE:
                        content = CellContent(CellType.VALUE, None, decode_value(e.get("value"), blobs))
                    else:
                        content = CellContent(CellType(kind), e.get("source"))
                    existing = self.wb.cell(k)
                    if existing is not None and existing.flags and content.flags is None:
                        flags = dict(existing.flags)
                        if content.kind is not CellType.VALUE:
                            flags.pop("control", None)
                        content.flags = flags or None
                    cmd = C.SetContents([(k, content)], label="%s: %s" % (prefix, format_cell(k[1], k[2])),
                                        exec_id=exec_id, origin=origin)
                elif op == "chart":
                    k = tuple(e["key"])
                    touched.add(k)
                    cmd = C.SetFlags([(k, {"chart": e.get("chart")})],
                                     label="%s: chart %s" % (prefix, format_cell(k[1], k[2])), exec_id=exec_id)
                elif op == "control":
                    k = tuple(e["key"])
                    touched.add(k)
                    existing = self.wb.cell(k)
                    flags = dict(existing.flags) if existing is not None and existing.flags else {}
                    if e.get("control"):
                        flags["control"] = e["control"]
                    else:
                        flags.pop("control", None)
                    content = CellContent(CellType.VALUE, None, decode_value(e.get("value"), blobs), flags or None)
                    what = describe_control(e["control"]) if e.get("control") else "remove control"
                    cmd = C.SetContents([(k, content)], label="%s: %s %s" % (prefix, what, format_cell(k[1], k[2])),
                                        exec_id=exec_id, origin=origin)
                elif op == "style":
                    k = tuple(e["key"])
                    touched.add(k)
                    cmd = C.SetStyle([k], e["props"], label="%s: format %s" % (prefix, format_cell(k[1], k[2])), exec_id=exec_id)
                elif op == "add_sheet":
                    cmd = C.AddSheet(Worksheet(e["id"], e["name"]), exec_id=exec_id)
                elif op == "rename_sheet":
                    cmd = C.RenameSheet(e["id"], e["name"], exec_id=exec_id)
                else:
                    raise ValueError("unknown script edit %r" % op)
                cmd.exec_label = prefix
                self.undo.push(cmd)
                pushed.append(cmd)
        except Exception as exc:
            # Roll back what was applied, then resynchronise the session mirror.
            self.undo.rollback(len(pushed))
            self._sync_cells(touched, content=True)
            return len(pushed), "could not apply script changes: %s" % exc
        return len(pushed), None


def _region_keys(sheet_id: str, region: Tuple[int, int, int, int]) -> Set[Key]:
    return {(sheet_id, r, c) for r in range(region[0], region[2] + 1) for c in range(region[1], region[3] + 1)}
