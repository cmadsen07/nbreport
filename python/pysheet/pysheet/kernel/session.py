"""The authoritative Python session.

A :class:`Session` owns

* a *mirror* of the workbook (cell sources, input values, computed results),
* the persistent global, per-sheet and embedded-module namespaces,
* the evaluation of formula batches, scripts and definition code.

It is transport-agnostic: messages are passed to :meth:`handle` and outgoing
messages go through the ``send`` callable supplied by the host (the worker
process main loop, or a test harness).  Formula results computed here are
real Python objects; the application receives encoded copies (or opaque
placeholders for objects that cannot be transferred).
"""

from __future__ import annotations

import builtins
import importlib.abc
import importlib.util
import re
import sys
import time
import types
import uuid
from typing import Any, Callable, Dict, Iterable, List, Optional, Set, Tuple

from pyshared.kernel import plotting

from . import api, protocol as P
from .addressing import AddressError, format_cell, parse_ref, quote_sheet_name
from pyshared.kernel.codeexec import (
    CellSyntaxError,
    compile_cell,
    compile_definitions,
    format_user_traceback,
    short_error,
)
from .errors import (
    CellReferenceError,
    CycleSignal,
    NeedsDependency,
    ReferenceNotFound,
    SpillError,
    WorkbookWriteError,
)
from pyshared.kernel.values import OpaqueValue, UnsupportedValueError, decode_value, encode_value

Key = Tuple[str, int, int]
SendFn = Callable[[Dict[str, Any], List[bytes]], None]

_EMPTY_STYLE: Dict[str, Any] = {}


class MCell:
    """Mirror cell."""

    __slots__ = ("kind", "source", "value", "error", "computed", "style", "control", "chart")

    def __init__(self, kind: str, source: Optional[str] = None, value: Any = None,
                 error: Optional[dict] = None, computed: bool = False, style: Optional[dict] = None,
                 control: Optional[dict] = None, chart: Optional[dict] = None):
        self.kind = kind
        self.source = source
        self.value = value
        self.error = error
        self.computed = computed
        self.style = style
        self.control = control
        self.chart = chart

    def copy(self) -> "MCell":
        return MCell(self.kind, self.source, self.value, self.error, self.computed,
                     dict(self.style) if self.style else None, dict(self.control) if self.control else None,
                     dict(self.chart) if self.chart else None)


class SheetNamespace(dict):
    """Per-sheet namespace that falls back to the global namespace."""

    def __init__(self, parent: dict):
        super().__init__()
        self._parent = parent

    def __missing__(self, key):
        return self._parent[key]

    def __repr__(self):  # avoid dumping huge namespaces in tracebacks
        return "<sheet namespace (%d names)>" % len(self)


class MSheet:
    __slots__ = ("id", "name", "cells", "ns", "styles")

    def __init__(self, sid: str, name: str, global_ns: dict):
        self.id = sid
        self.name = name
        self.cells: Dict[Tuple[int, int], MCell] = {}
        self.ns = SheetNamespace(global_ns)
        self.ns["__builtins__"] = builtins
        self.ns["__name__"] = "__sheet__"
        self.ns["sheet"] = api.SheetProxy(sid)


def _uses_name(source: str, name: str) -> bool:
    """Does *source* read the variable *name*?"""
    import ast

    try:
        tree = ast.parse(source)
    except SyntaxError:
        return False
    return any(isinstance(n, ast.Name) and n.id == name for n in ast.walk(tree))


class ExecContext:
    __slots__ = ("kind", "sheet_id", "key", "cell_deps", "range_deps", "exec_id", "journal", "edits", "blobs")

    def __init__(self, kind: str, sheet_id: Optional[str], key: Optional[Key] = None, exec_id: Optional[str] = None):
        self.kind = kind  # formula | script | definitions
        self.sheet_id = sheet_id
        self.key = key
        self.cell_deps: Set[Key] = set()
        self.range_deps: Set[Tuple[str, int, int, int, int]] = set()
        self.exec_id = exec_id
        self.journal: List[Tuple[str, Any]] = []
        self.edits: List[dict] = []
        self.blobs: List[bytes] = []


class _EmbeddedModuleFinder(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    """Serves workbook-embedded modules by name."""

    def __init__(self, session: "Session"):
        self.session = session

    def find_spec(self, fullname, path=None, target=None):
        if fullname in self.session.module_sources:
            return importlib.util.spec_from_loader(fullname, self, origin="<module:%s>" % fullname)
        return None

    def create_module(self, spec):
        return None

    def exec_module(self, module):
        source = self.session.module_sources[module.__name__]
        module.__file__ = "<module:%s>" % module.__name__
        code = compile_definitions(source, module.__file__)
        exec(code, module.__dict__)


class Session:
    def __init__(self, send: SendFn, role: str = "session"):
        self._send = send
        self.role = role
        self.sheets: Dict[str, MSheet] = {}
        self.order: List[str] = []
        self.global_ns: Dict[str, Any] = {"__builtins__": builtins, "__name__": "__workbook__"}
        self.global_ns.update(api.API_NAMES)
        self.module_sources: Dict[str, str] = {}
        self.spill_owner: Dict[Key, Key] = {}
        self.spill_values: Dict[Key, Any] = {}
        self.spill_regions: Dict[Key, Tuple[int, int, int, int]] = {}
        self.pending: Set[Key] = set()
        self.computed_gen: Dict[Key, int] = {}
        # on_change registrations: (sid, r1, c1, r2, c2, module, qualname) -> handler
        self.change_handlers: Dict[tuple, Any] = {}
        self.base_dir: Optional[str] = None
        self.batch: Dict[Key, int] = {}
        self.batch_done: Set[Key] = set()
        self.deferred: Set[Key] = set()
        self.stack: List[Key] = []
        self.ctx_stack: List[ExecContext] = []
        self.current_exec_id: Optional[str] = None
        # Nesting depth of user code (a formula can trigger evaluation of the
        # cells it reads); see the ``running_user_code`` property.
        self._user_depth = 0
        self.on_user_code_exit: Optional[Callable[[], None]] = None
        # Set (from the protocol reader thread) when the application asked to
        # cancel; checked between cells so a whole batch stops.
        self.cancel_requested = False
        self._finder = _EmbeddedModuleFinder(self)
        sys.meta_path.insert(0, self._finder)
        sys.modules["pysheet_api"] = self._api_module()
        api._session = self

    # ------------------------------------------------------------------ util
    @property
    def running_user_code(self) -> bool:
        return self._user_depth > 0

    @running_user_code.setter
    def running_user_code(self, flag: bool) -> None:
        if flag:
            if self._user_depth == 0 and self.cancel_requested:
                # Cancel arrived before this code started: do not start it.
                raise KeyboardInterrupt
            self._user_depth += 1
            return
        self._user_depth = max(0, self._user_depth - 1)
        if self._user_depth == 0 and self.on_user_code_exit is not None:
            self.on_user_code_exit()

    def _api_module(self) -> types.ModuleType:
        mod = types.ModuleType("pysheet_api", "PySheet workbook API")
        for name, obj in api.API_NAMES.items():
            setattr(mod, name, obj)
        mod.CellProxy = api.CellProxy
        mod.RangeProxy = api.RangeProxy
        mod.SheetProxy = api.SheetProxy
        mod.Event = api.Event
        mod.CellReferenceError = CellReferenceError
        mod.WorkbookWriteError = WorkbookWriteError
        return mod

    def progress_marker(self) -> int:
        """Changes whenever a formula of the current batch finishes (worker host interrupt bookkeeping)."""
        return len(self.batch_done)

    def send(self, header: Dict[str, Any], blobs: Optional[List[bytes]] = None) -> None:
        self._send(header, blobs or [])

    @property
    def ctx(self) -> Optional[ExecContext]:
        return self.ctx_stack[-1] if self.ctx_stack else None

    def key_label(self, key: Key) -> str:
        sheet = self.sheets.get(key[0])
        name = sheet.name if sheet else key[0]
        return "%s!%s" % (quote_sheet_name(name), format_cell(key[1], key[2]))

    # ------------------------------------------------------------- dispatch
    def handle(self, header: Dict[str, Any], blobs: List[bytes]) -> None:
        t = header["type"]
        if t == P.LOAD:
            self.load(header, blobs)
        elif t == P.APPLY:
            self.apply(header["ops"], blobs)
        elif t == P.EVALUATE:
            self.evaluate_batch(header, blobs)
        elif t == P.RUN_CODE:
            self.run_code(header)
        elif t == P.RUN_SCRIPT:
            self.run_script(header, blobs)
        elif t == P.RENDER:
            self.render_request(header)
        elif t == P.EVAL_FORMATS:
            self.eval_formats(header)
        else:
            self.send({"type": P.LOG, "level": "warning", "message": "unknown message %r" % t})

    # ------------------------------------------------ conditional formatting
    _CF_PROPS = ("background", "color", "bold", "italic", "underline", "number_format")
    _CF_COLOR = re.compile(r"#[0-9a-fA-F]{6}")

    def _cf_value(self, sheet, r: int, c: int):
        """(value, has_error, blank) as the grid shows it, without calculating."""
        cell = sheet.cells.get((r, c))
        if cell is None or (cell.kind == P.KIND_VALUE and cell.value is None and cell.source is None):
            key = (sheet.id, r, c)
            if key in self.spill_owner:
                return self.spill_values.get(key), False, False
            return None, False, True
        if cell.kind == P.KIND_FORMULA:
            if cell.error is not None:
                return None, True, False
            value = cell.value
        elif cell.kind == P.KIND_LATEX:
            value = cell.source
        elif cell.kind == P.KIND_SCRIPT:
            return None, False, True
        else:
            value = cell.value
        if isinstance(value, OpaqueValue):
            value = None
        return value, False, value is None

    def _cf_style(self, result, rule_style):
        if isinstance(result, dict):
            out = {}
            for k, v in result.items():
                if k not in self._CF_PROPS or v is None:
                    raise ValueError("unknown style property %r (allowed: %s)" % (k, ", ".join(self._CF_PROPS)))
                if k in ("background", "color"):
                    if not (isinstance(v, str) and self._CF_COLOR.fullmatch(v)):
                        raise ValueError("%s must be a colour like '#ff0000', not %r" % (k, v))
                    v = v.lower()
                elif k in ("bold", "italic", "underline"):
                    v = bool(v)
                elif not isinstance(v, str):
                    raise ValueError("number_format must be a string")
                out[k] = v
            return out
        try:
            hit = bool(result)
        except Exception:   # e.g. a numpy array: ambiguous truth value
            raise ValueError("the rule returned %s; return True/False or a style dict" % type(result).__name__)
        return dict(rule_style) if hit else None

    def eval_formats(self, header: Dict[str, Any]) -> None:
        """Evaluate conditional formatting rules on the current values.

        Rules run like formulas but read values as they are now (nothing is
        calculated) and may not change the workbook."""
        styles: Dict[str, List[list]] = {}
        errors: Dict[str, str] = {}
        exec_id = header.get("exec_id")
        self.current_exec_id = exec_id
        try:
            for sid, rules in (header.get("rules") or {}).items():
                sheet = self.sheets.get(sid)
                if sheet is None:
                    continue
                merged: Dict[Tuple[int, int], Dict[str, Any]] = {}
                stopped: Set[Tuple[int, int]] = set()
                rows = max([r for r, _ in sheet.cells] + [k[1] for k in self.spill_owner if k[0] == sid] + [-1]) + 1
                cols = max([c for _, c in sheet.cells] + [k[2] for k in self.spill_owner if k[0] == sid] + [-1]) + 1
                for rule in rules:
                    try:
                        ref = parse_ref(rule["range"])
                        compiled = compile_cell(rule["code"], "<format %s %s>" % (sheet.name, rule["range"]),
                                                ("value", "row", "col", "address", "error"))
                    except (AddressError, CellSyntaxError) as exc:
                        errors[rule["id"]] = "%s: %s" % (type(exc).__name__, getattr(exc, "msg", exc))
                        continue
                    if compiled.empty:
                        continue
                    r2, c2 = ref.r2, ref.c2
                    if not rule.get("blanks"):   # blank cells are skipped: no need to visit them
                        r2, c2 = min(r2, rows - 1), min(c2, cols - 1)
                    ctx = ExecContext("format", sid, None, exec_id)
                    self.ctx_stack.append(ctx)
                    fn = compiled.make_function(sheet.ns)
                    uses_error = _uses_name(rule["code"], "error")
                    failures = 0
                    first_error = None
                    try:
                        for r in range(ref.r1, r2 + 1):
                            for c in range(ref.c1, c2 + 1):
                                if (r, c) in stopped:
                                    continue
                                value, has_error, blank = self._cf_value(sheet, r, c)
                                if blank and not has_error and not rule.get("blanks"):
                                    continue
                                if has_error and not uses_error:
                                    continue   # error cells only concern rules that test `error`
                                self.running_user_code = True
                                try:
                                    result = fn(value, r + 1, c + 1, format_cell(r, c), has_error)
                                    style = self._cf_style(api.unwrap_result(result), rule.get("style") or {})
                                except KeyboardInterrupt:
                                    raise
                                except Exception as exc:
                                    failures += 1
                                    if first_error is None:
                                        first_error = "%s: %s: %s" % (format_cell(r, c), type(exc).__name__, exc)
                                    continue
                                finally:
                                    self.running_user_code = False
                                if not style:
                                    continue
                                target = merged.setdefault((r, c), {})
                                for k, v in style.items():
                                    target.setdefault(k, v)
                                if rule.get("stop"):
                                    stopped.add((r, c))
                    finally:
                        self.ctx_stack.pop()
                    if first_error is not None:
                        errors[rule["id"]] = first_error + ("" if failures == 1 else " (and %d more cells)" % (failures - 1))
                styles[sid] = [[r, c, st] for (r, c), st in merged.items() if st]
        except KeyboardInterrupt:
            self.send({"type": P.FORMATS, "req": header.get("req"), "styles": None, "errors": {}, "cancelled": True})
            return
        finally:
            self.current_exec_id = None
        self.send({"type": P.FORMATS, "req": header.get("req"), "styles": styles, "errors": errors})

    # ------------------------------------------------------- mirror updates
    def load(self, header: Dict[str, Any], blobs: List[bytes]) -> None:
        self.sheets.clear()
        self.order = []
        self.spill_owner.clear()
        self.spill_values.clear()
        self.spill_regions.clear()
        for sh in header["sheets"]:
            self._add_sheet(sh["id"], sh["name"])
        self.apply(header.get("ops", []), blobs)

    def _add_sheet(self, sid: str, name: str, index: Optional[int] = None) -> MSheet:
        sheet = MSheet(sid, name, self.global_ns)
        self.sheets[sid] = sheet
        if index is None:
            self.order.append(sid)
        else:
            self.order.insert(index, sid)
        return sheet

    def apply(self, ops: Iterable[dict], blobs: List[bytes]) -> None:
        for op in ops:
            kind = op["op"]
            if kind == "cell":
                sid, r, c = op["key"]
                sheet = self.sheets[sid]
                ck = op.get("kind")
                if ck is None:
                    sheet.cells.pop((r, c), None)
                    if (sid, r, c) in self.spill_regions:
                        self._clear_spill((sid, r, c))
                    continue
                if (sid, r, c) in self.spill_regions:
                    self._clear_spill((sid, r, c))
                value = decode_value(op["value"], blobs) if "value" in op else None
                cell = MCell(ck, op.get("source"), value, op.get("error"), computed=False, style=op.get("style"),
                             control=op.get("control"), chart=op.get("chart"))
                sheet.cells[(r, c)] = cell
            elif kind == "style":
                sid, r, c = op["key"]
                cell = self.sheets[sid].cells.get((r, c))
                if cell is not None:
                    cell.style = op.get("style")
                elif op.get("style"):
                    self.sheets[sid].cells[(r, c)] = MCell(P.KIND_VALUE, style=op.get("style"))
            elif kind == "result":
                # Result computed elsewhere (parallel worker / cache).
                key = tuple(op["key"])
                sid, r, c = key
                cell = self.sheets[sid].cells.get((r, c))
                if cell is not None and cell.kind == P.KIND_FORMULA:
                    cell.value = decode_value(op["value"], blobs) if op.get("value") is not None else None
                    cell.error = op.get("error")
                    cell.computed = True
                self._set_spill(key, op.get("spill"), blobs)
                self.pending.discard(key)
                if op.get("gen") is not None:
                    self.computed_gen[key] = int(op["gen"])
            elif kind == "add_sheet":
                if op["id"] in self.sheets:
                    self.sheets[op["id"]].name = op["name"]
                else:
                    self._add_sheet(op["id"], op["name"], op.get("index"))
            elif kind == "rename_sheet":
                self.sheets[op["id"]].name = op["name"]
            elif kind == "remove_sheet":
                sid = op["id"]
                self.sheets.pop(sid, None)
                self.order = [s for s in self.order if s != sid]
                for k in [k for k in self.spill_owner if k[0] == sid]:
                    self.spill_owner.pop(k, None)
                    self.spill_values.pop(k, None)
                for k in [k for k in self.spill_regions if k[0] == sid]:
                    self.spill_regions.pop(k, None)
            elif kind == "order":
                self.order = [s for s in op["order"] if s in self.sheets]
            elif kind == "flags":
                sid, r, c = op["key"]
                cell = self.sheets[sid].cells.get((r, c))
                if cell is not None:
                    cell.control = op.get("control")
                    cell.chart = op.get("chart")
            elif kind == "base_dir":
                self.base_dir = op.get("path")
            elif kind == "reset_events":
                self.change_handlers.clear()
            elif kind == "sys_path":
                self._set_module_paths(op.get("paths", []))
            elif kind == "sources":
                # Update stored definition sources without executing them.
                self.module_sources.update(op.get("modules", {}))
                for name in op.get("removed_modules", []):
                    self.module_sources.pop(name, None)
            else:
                raise ValueError("unknown apply op %r" % kind)

    def _set_spill(self, anchor: Key, spill: Optional[dict], blobs: List[bytes]) -> None:
        self._clear_spill(anchor)
        if not spill:
            return
        grid = decode_value(spill["values"], blobs)
        self._install_spill(anchor, grid)

    def _clear_spill(self, anchor: Key) -> None:
        region = self.spill_regions.pop(anchor, None)
        if region is None:
            return
        sid = anchor[0]
        for r in range(region[0], region[2] + 1):
            for c in range(region[1], region[3] + 1):
                k = (sid, r, c)
                if self.spill_owner.get(k) == anchor:
                    del self.spill_owner[k]
                    self.spill_values.pop(k, None)

    def _install_spill(self, anchor: Key, grid: List[List[Any]]) -> Tuple[int, int, int, int]:
        sid, r0, c0 = anchor
        h = len(grid)
        w = max(len(row) for row in grid)
        region = (r0, c0, r0 + h - 1, c0 + w - 1)
        self.spill_regions[anchor] = region
        for i, row in enumerate(grid):
            for j in range(w):
                if i == 0 and j == 0:
                    continue
                k = (sid, r0 + i, c0 + j)
                self.spill_owner[k] = anchor
                self.spill_values[k] = row[j] if j < len(row) else None
        return region

    # ---------------------------------------------------------- references
    def current_sheet_id(self) -> str:
        ctx = self.ctx
        if ctx is not None and ctx.sheet_id is not None:
            return ctx.sheet_id
        if not self.order:
            raise ReferenceNotFound("the workbook has no sheets")
        return self.order[0]

    def sheet_id(self, name: str) -> str:
        for sid in self.order:
            if self.sheets[sid].name == name:
                return sid
        lowered = name.lower()
        for sid in self.order:
            if self.sheets[sid].name.lower() == lowered:
                return sid
        raise ReferenceNotFound("no sheet named %r" % name)

    def sheet_name(self, sid: str) -> str:
        sheet = self.sheets.get(sid)
        if sheet is None:
            raise ReferenceNotFound("sheet %r no longer exists" % sid)
        return sheet.name

    def sheet_order(self) -> List[str]:
        return list(self.order)

    def resolve_ref(self, ref: str) -> Tuple[str, int, int, int, int]:
        try:
            r = parse_ref(ref)
        except AddressError as exc:
            raise ReferenceNotFound(str(exc)) from None
        sid = self.sheet_id(r.sheet) if r.sheet is not None else self.current_sheet_id()
        return sid, r.r1, r.c1, r.r2, r.c2

    # ---------------------------------------------------------------- reads
    def _record(self, key: Key) -> None:
        ctx = self.ctx
        if ctx is not None and ctx.kind == "formula":
            ctx.cell_deps.add(key)

    def _ensure_ready(self, key: Key) -> None:
        """Make sure a pending formula at *key* has been computed (or raise).

        Only formulas wait for pending inputs; scripts and definitions read
        the current mirror values.
        """
        ctx = self.ctx
        if ctx is None or ctx.kind != "formula":
            return
        if key in self.stack:
            idx = self.stack.index(key)
            raise CycleSignal(key, self.stack[idx:] + [key])
        if key not in self.pending:
            return
        if key in self.deferred:
            raise NeedsDependency(key)
        if key in self.batch and key not in self.batch_done:
            self._evaluate(key)
            return
        if key in self.batch_done:
            return
        raise NeedsDependency(key)

    def read_cell(self, key: Key) -> Any:
        sid, r, c = key
        sheet = self.sheets.get(sid)
        if sheet is None:
            raise ReferenceNotFound("sheet %r no longer exists" % sid)
        self._record(key)
        cell = sheet.cells.get((r, c))
        if cell is None or (cell.kind == P.KIND_VALUE and cell.value is None and cell.source is None):
            anchor = self.spill_owner.get(key)
            if anchor is not None:
                self._record(anchor)
                self._ensure_ready(anchor)
                if self.spill_owner.get(key) == anchor:
                    return self.spill_values.get(key)
            return None
        if cell.kind == P.KIND_FORMULA:
            self._ensure_ready(key)
            cell = sheet.cells.get((r, c), cell)
            if cell.error is not None:
                raise CellReferenceError(
                    "%s has an error: %s" % (self.key_label(key), cell.error.get("message", "")),
                    origin=tuple(cell.error.get("origin") or key),
                )
            if cell.value is None and not cell.computed and self.ctx is not None and self.ctx.kind == "script" and cell.source is not None and key in self._script_new_formulas():
                raise CellReferenceError("%s was assigned a formula in this script; it is calculated after the script finishes" % self.key_label(key))
            if isinstance(cell.value, OpaqueValue):
                raise CellReferenceError(
                    "%s holds a cached value that is not available in this session (%s); recalculate it first"
                    % (self.key_label(key), cell.value.type_name)
                )
            return cell.value
        if cell.kind == P.KIND_LATEX:
            return cell.source
        if cell.kind == P.KIND_SCRIPT:
            return None
        if isinstance(cell.value, OpaqueValue):
            raise CellReferenceError("%s holds a value that is not available in this session" % self.key_label(key))
        return cell.value

    def _script_new_formulas(self) -> Set[Key]:
        ctx = self.ctx
        out = set()
        if ctx is not None:
            for e in ctx.edits:
                if e["op"] == "cell" and e.get("kind") == P.KIND_FORMULA:
                    out.add(tuple(e["key"]))
        return out

    def read_range(self, sid: str, r1: int, c1: int, r2: int, c2: int) -> List[List[Any]]:
        sheet = self.sheets.get(sid)
        if sheet is None:
            raise ReferenceNotFound("sheet %r no longer exists" % sid)
        ctx = self.ctx
        if ctx is not None and ctx.kind == "formula":
            ctx.range_deps.add((sid, r1, c1, r2, c2))
        h, w = r2 - r1 + 1, c2 - c1 + 1
        if h * w > 50_000_000:
            raise ReferenceNotFound("range too large (%d cells)" % (h * w))
        grid: List[List[Any]] = [[None] * w for _ in range(h)]
        # Existing cells (iterate whichever is smaller: area or sheet).
        if h * w <= len(sheet.cells):
            coords = ((r, c) for r in range(r1, r2 + 1) for c in range(c1, c2 + 1) if (r, c) in sheet.cells)
        else:
            coords = [(r, c) for (r, c) in sheet.cells if r1 <= r <= r2 and c1 <= c <= c2]
        for r, c in list(coords):
            grid[r - r1][c - c1] = self._read_in_range((sid, r, c))
        # Spilled values.
        for k, anchor in list(self.spill_owner.items()):
            if k[0] == sid and r1 <= k[1] <= r2 and c1 <= k[2] <= c2 and (k[1], k[2]) not in sheet.cells:
                if ctx is not None and ctx.kind == "formula":
                    ctx.cell_deps.add(anchor)
                self._ensure_ready(anchor)
                if self.spill_owner.get(k) == anchor:
                    grid[k[1] - r1][k[2] - c1] = self.spill_values.get(k)
        return grid

    def _read_in_range(self, key: Key) -> Any:
        # Like read_cell but without recording an individual dependency
        # (the range dependency covers it).
        ctx = self.ctx
        if ctx is not None and ctx.kind == "formula":
            had = key in ctx.cell_deps
            value = self.read_cell(key)
            if not had:
                ctx.cell_deps.discard(key)
            return value
        return self.read_cell(key)

    def used_bounds(self, sid: str) -> Optional[Tuple[int, int, int, int]]:
        sheet = self.sheets[sid]
        keys = [rc for rc, cell in sheet.cells.items() if cell.kind != P.KIND_VALUE or cell.value is not None]
        keys += [(k[1], k[2]) for k in self.spill_owner if k[0] == sid]
        if not keys:
            return None
        rows = [k[0] for k in keys]
        cols = [k[1] for k in keys]
        return min(rows), min(cols), max(rows), max(cols)

    def cell_kind(self, key: Key) -> str:
        cell = self.sheets[key[0]].cells.get((key[1], key[2]))
        return cell.kind if cell else "empty"

    def cell_source(self, key: Key, kind: str) -> Optional[str]:
        cell = self.sheets[key[0]].cells.get((key[1], key[2]))
        if cell is None or cell.kind != kind:
            return None
        return cell.source

    def cell_error_message(self, key: Key) -> Optional[str]:
        cell = self.sheets[key[0]].cells.get((key[1], key[2]))
        if cell is None or cell.error is None:
            return None
        return cell.error.get("message")

    def resolve_path(self, path: str) -> str:
        """Relative file paths are relative to the workbook's folder."""
        import os

        path = os.path.expanduser(str(path))
        if not os.path.isabs(path) and self.base_dir:
            path = os.path.join(self.base_dir, path)
        return os.path.abspath(path)

    def read_table(self, path: str, options: Dict[str, Any]):
        from pyshared.kernel.csvio import load_table

        rows, _ = load_table(self.resolve_path(path), options)
        return rows

    def cell_control(self, key: Key) -> Optional[dict]:
        cell = self.sheets[key[0]].cells.get((key[1], key[2]))
        return dict(cell.control) if cell is not None and cell.control else None

    def get_style(self, key: Key) -> Dict[str, Any]:
        cell = self.sheets[key[0]].cells.get((key[1], key[2]))
        return dict(cell.style) if cell is not None and cell.style else {}

    # --------------------------------------------------------------- writes
    def _writer(self, what: str) -> ExecContext:
        ctx = self.ctx
        if ctx is None or ctx.kind != "script":
            where = ctx.kind if ctx is not None else "this context"
            raise WorkbookWriteError(
                "%s is not allowed from %s; workbook writes are only allowed in Script cells and button callbacks"
                % (what, "a formula" if where == "formula" else where)
            )
        return ctx

    def _journal_cell(self, ctx: ExecContext, key: Key) -> None:
        sheet = self.sheets[key[0]]
        old = sheet.cells.get((key[1], key[2]))
        ctx.journal.append(("cell", (key, old.copy() if old is not None else None)))

    def write_value(self, key: Key, value: Any) -> None:
        ctx = self._writer("writing cell values")
        if key[0] not in self.sheets:
            raise ReferenceNotFound("sheet %r no longer exists" % key[0])
        value = api.unwrap_result(value)
        try:
            tree = encode_value(value, ctx.blobs, strict=True)
        except UnsupportedValueError as exc:
            raise WorkbookWriteError(
                "%s: cannot store %s in a Value cell (supported: built-in values, "
                "NumPy arrays, Pandas objects). Keep it in a Python variable or "
                "return it from a formula instead." % (self.key_label(key), exc)
            ) from None
        self._journal_cell(ctx, key)
        sheet = self.sheets[key[0]]
        old = sheet.cells.get((key[1], key[2]))
        style = old.style if old is not None else None
        if value is None and not style and not (old is not None and old.control):
            sheet.cells.pop((key[1], key[2]), None)
            ctx.edits.append({"op": "cell", "key": list(key), "kind": None})
        else:
            sheet.cells[(key[1], key[2])] = MCell(P.KIND_VALUE, None, value, None, True, style,
                                                  old.control if old is not None else None)
            ctx.edits.append({"op": "cell", "key": list(key), "kind": P.KIND_VALUE, "value": tree})

    def write_source(self, key: Key, kind: str, source: str) -> None:
        ctx = self._writer("writing cell code")
        if kind not in (P.KIND_FORMULA, P.KIND_SCRIPT, P.KIND_LATEX):
            raise ValueError("kind must be 'formula', 'script' or 'latex'")
        if not isinstance(source, str):
            raise TypeError("source must be a string")
        if kind in (P.KIND_FORMULA, P.KIND_SCRIPT):
            try:
                compile_cell(source, "<check>")
            except CellSyntaxError as exc:
                raise WorkbookWriteError("%s: syntax error in %s: %s" % (self.key_label(key), kind, exc)) from None
        self._journal_cell(ctx, key)
        sheet = self.sheets[key[0]]
        old = sheet.cells.get((key[1], key[2]))
        sheet.cells[(key[1], key[2])] = MCell(kind, source, None, None, False, old.style if old else None)
        ctx.edits.append({"op": "cell", "key": list(key), "kind": kind, "source": source})

    def clear_cell(self, key: Key) -> None:
        ctx = self._writer("clearing cells")
        self._journal_cell(ctx, key)
        self.sheets[key[0]].cells.pop((key[1], key[2]), None)
        ctx.edits.append({"op": "cell", "key": list(key), "kind": None})

    def write_range(self, sid: str, r1: int, c1: int, r2: int, c2: int, data: Any) -> None:
        self._writer("writing ranges")
        h, w = r2 - r1 + 1, c2 - c1 + 1
        grid = _to_grid(data, h, w)
        for i in range(h):
            for j in range(w):
                self.write_value((sid, r1 + i, c1 + j), grid[i][j])

    def set_style(self, key: Key, props: Dict[str, Any]) -> None:
        ctx = self._writer("changing styles")
        self._journal_cell(ctx, key)
        sheet = self.sheets[key[0]]
        cell = sheet.cells.get((key[1], key[2]))
        if cell is None:
            cell = MCell(P.KIND_VALUE)
            sheet.cells[(key[1], key[2])] = cell
        style = dict(cell.style or {})
        for k, v in props.items():
            if v is None:
                style.pop(k, None)
            else:
                style[k] = v
        cell.style = style or None
        ctx.edits.append({"op": "style", "key": list(key), "props": {k: v for k, v in props.items()}})

    def add_sheet(self, name: str) -> str:
        ctx = self._writer("adding sheets")
        name = str(name).strip()
        if not name:
            raise ValueError("sheet name must not be empty")
        if any(s.name.lower() == name.lower() for s in self.sheets.values()):
            raise ValueError("a sheet named %r already exists" % name)
        sid = "s-" + uuid.uuid4().hex[:12]
        self._add_sheet(sid, name)
        ctx.journal.append(("add_sheet", sid))
        ctx.edits.append({"op": "add_sheet", "id": sid, "name": name})
        return sid

    def rename_sheet(self, sid: str, name: str) -> None:
        ctx = self._writer("renaming sheets")
        name = str(name).strip()
        if not name:
            raise ValueError("sheet name must not be empty")
        if any(s.name.lower() == name.lower() and s.id != sid for s in self.sheets.values()):
            raise ValueError("a sheet named %r already exists" % name)
        ctx.journal.append(("rename_sheet", (sid, self.sheets[sid].name)))
        self.sheets[sid].name = name
        ctx.edits.append({"op": "rename_sheet", "id": sid, "name": name})

    def _rollback(self, ctx: ExecContext) -> int:
        n = 0
        for kind, payload in reversed(ctx.journal):
            n += 1
            if kind == "cell":
                key, old = payload
                sheet = self.sheets.get(key[0])
                if sheet is None:
                    continue
                if old is None:
                    sheet.cells.pop((key[1], key[2]), None)
                else:
                    sheet.cells[(key[1], key[2])] = old
            elif kind == "add_sheet":
                self.sheets.pop(payload, None)
                self.order = [s for s in self.order if s != payload]
            elif kind == "rename_sheet":
                sid, old_name = payload
                if sid in self.sheets:
                    self.sheets[sid].name = old_name
        return len(ctx.edits)

    # ------------------------------------------------------------ progress
    def report_progress(self, fraction: Optional[float], message: str) -> None:
        ctx = self.ctx
        self.send({
            "type": P.PROGRESS,
            "exec_id": self.current_exec_id,
            "key": list(ctx.key) if ctx is not None and ctx.key else None,
            "fraction": None if fraction is None else max(0.0, min(1.0, float(fraction))),
            "message": str(message)[:500],
        })

    # ----------------------------------------------------------- formulas
    def evaluate_batch(self, header: Dict[str, Any], blobs: List[bytes]) -> None:
        batch_id = header.get("batch_id")
        self.current_exec_id = header.get("exec_id")
        self.batch = {tuple(k): int(g) for k, g in header["items"]}
        if "pending" in header:
            # [sheet, row, col, gen]: pending unless already computed at that generation
            self.pending = {
                (p[0], p[1], p[2]) for p in header["pending"]
                if self.computed_gen.get((p[0], p[1], p[2])) != p[3]
            }
        self.pending |= set(self.batch)
        self.batch_done = set()
        self.deferred = set()
        cancelled = False
        try:
            for key in list(self.batch):
                if self.cancel_requested:
                    cancelled = True
                    break
                if key in self.batch_done or key in self.deferred:
                    continue
                try:
                    self._evaluate(key)
                except KeyboardInterrupt:
                    cancelled = True
                    break
                except (NeedsDependency, CycleSignal):  # pragma: no cover - handled in _evaluate
                    pass
        except KeyboardInterrupt:
            # An interrupt that landed outside user code (between cells).
            cancelled = True
        finally:
            # The reply must reach the application even if a stray interrupt
            # arrives while it is being sent, or the engine waits forever.
            for _attempt in range(5):
                try:
                    self._finish_batch(batch_id, cancelled)
                    break
                except KeyboardInterrupt:
                    cancelled = True

    def _finish_batch(self, batch_id: Any, cancelled: bool) -> None:
        if cancelled:
            remaining = [k for k in self.batch if k not in self.batch_done and k not in self.deferred]
            for key in remaining:
                self._send_error(key, P.ERR_CANCELLED, "Calculation cancelled", None)
        self.send({"type": P.BATCH_DONE, "batch_id": batch_id, "cancelled": cancelled})
        self.batch = {}
        self.batch_done = set()
        self.deferred = set()
        self.stack = []
        self.ctx_stack = []
        self.current_exec_id = None

    def _send_error(self, key: Key, kind: str, message: str, tb: Optional[str], origin: Optional[Key] = None,
                    ctx: Optional[ExecContext] = None, extra: Optional[dict] = None, names=()) -> None:
        sid, r, c = key
        sheet = self.sheets.get(sid)
        error = {"kind": kind, "message": message, "traceback": tb, "origin": list(origin) if origin else None}
        if extra:
            error.update(extra)
        if sheet is not None:
            cell = sheet.cells.get((r, c))
            if cell is not None:
                cell.error = error
                cell.value = None
                cell.computed = True
        self._clear_spill(key)
        self.batch_done.add(key)
        self.pending.discard(key)
        if key in self.batch:
            self.computed_gen[key] = self.batch[key]
        self.send({
            "type": P.RESULT,
            "key": list(key),
            "gen": self.batch.get(key),
            "error": error,
            "value": None,
            "deps": [list(k) for k in sorted(ctx.cell_deps)] if ctx else [],
            "range_deps": [list(rg) for rg in sorted(ctx.range_deps)] if ctx else [],
            "spill": None,
            "names": sorted(names),
        })

    def _evaluate(self, key: Key) -> None:
        sid, r, c = key
        sheet = self.sheets.get(sid)
        cell = sheet.cells.get((r, c)) if sheet else None
        if cell is None or cell.kind != P.KIND_FORMULA:
            self.batch_done.add(key)
            self.pending.discard(key)
            self.send({"type": P.RESULT, "key": list(key), "gen": self.batch.get(key), "value": None,
                       "error": None, "deps": [], "range_deps": [], "spill": None, "names": [], "gone": True})
            return
        filename = "<%s>" % self.key_label(key)
        ctx = ExecContext("formula", sid, key, self.current_exec_id)
        try:
            compiled = compile_cell(cell.source or "", filename)
        except CellSyntaxError as exc:
            self._send_error(key, P.ERR_EXCEPTION, "SyntaxError: %s (line %s)" % (exc.msg, exc.lineno),
                             "SyntaxError: %s\n  %s, line %s\n" % (exc.msg, filename, exc.lineno), ctx=ctx)
            return
        self.stack.append(key)
        self.ctx_stack.append(ctx)
        started = time.perf_counter()
        error = None
        result = None
        try:
            if compiled.empty:
                result = None
            else:
                fn = compiled.make_function(sheet.ns)
                self.running_user_code = True
                try:
                    result = fn()
                finally:
                    self.running_user_code = False
                result = api.unwrap_result(result)
        except CycleSignal as sig:
            self.stack.pop()
            self.ctx_stack.pop()
            path_labels = [self.key_label(k) for k in sig.path]
            message = "Circular reference: " + " → ".join(path_labels)
            self._send_error(key, P.ERR_CYCLE, message, None, ctx=ctx, extra={"cycle": [list(k) for k in sig.path]}, names=compiled.names)
            if key != sig.target and key in sig.path:
                raise
            if key not in sig.path:  # pragma: no cover - defensive
                raise
            return
        except NeedsDependency as sig:
            self.stack.pop()
            self.ctx_stack.pop()
            self.deferred.add(key)
            self.send({"type": P.NEEDS, "key": list(key), "gen": self.batch.get(key), "missing": list(sig.key)})
            if self.stack:
                raise NeedsDependency(key)
            return
        except KeyboardInterrupt:
            self.stack.pop()
            self.ctx_stack.pop()
            self._send_error(key, P.ERR_CANCELLED, "Calculation cancelled", None, ctx=ctx, names=compiled.names)
            raise
        except CellReferenceError as exc:
            error = (P.ERR_REF, str(exc), format_user_traceback(exc), exc.origin)
        except Exception as exc:
            error = (P.ERR_EXCEPTION, short_error(exc), format_user_traceback(exc), None)
        except SystemExit as exc:
            error = (P.ERR_EXCEPTION, "SystemExit(%s) raised by formula" % (exc.code,), None, None)
        self.stack.pop()
        self.ctx_stack.pop()
        if error is not None:
            kind, message, tb, origin = error
            self._send_error(key, kind, message, tb, origin=origin or (key if kind == P.ERR_EXCEPTION else None), ctx=ctx,
                             names=compiled.names)
            return
        self._complete(key, cell, ctx, result, compiled.names, time.perf_counter() - started)

    def _complete(self, key: Key, cell: MCell, ctx: ExecContext, result: Any, names, elapsed: float) -> None:
        blobs: List[bytes] = []
        spill_msg = None
        self._clear_spill(key)
        if isinstance(result, api.Spill):
            try:
                grid = result.to_grid()
            except Exception as exc:
                self._send_error(key, P.ERR_SPILL, "Cannot spill: %s" % short_error(exc), format_user_traceback(exc), ctx=ctx, names=names)
                return
            collision = self._spill_collision(key, grid)
            h = len(grid)
            w = max(len(row) for row in grid)
            region = (key[1], key[2], key[1] + h - 1, key[2] + w - 1)
            ctx.range_deps.add((key[0],) + region)
            if collision is not None:
                self._send_error(
                    key, P.ERR_SPILL,
                    "#SPILL: %s is not empty (needed for a %d×%d result)" % (self.key_label(collision), h, w),
                    None, ctx=ctx, extra={"region": list(region)}, names=names)
                return
            self._install_spill(key, grid)
            result_value = grid[0][0]
            spill_msg = {"region": list(region), "values": encode_value(grid, blobs)}
        else:
            result_value = result
        send_value = result_value
        if spill_msg is None and plotting.renderable(result_value):
            chart = cell.chart or {}
            try:
                image = plotting.render(result_value, chart.get("width"), chart.get("height"))
            except Exception as exc:
                self._send_error(key, P.ERR_EXCEPTION, "Rendering failed: %s" % short_error(exc),
                                 format_user_traceback(exc), origin=key, ctx=ctx, names=names)
                return
            if image is not None:
                send_value = image
        cell.value = result_value
        cell.error = None
        cell.computed = True
        self.batch_done.add(key)
        self.pending.discard(key)
        if key in self.batch:
            self.computed_gen[key] = self.batch[key]
        self.send({
            "type": P.RESULT,
            "key": list(key),
            "gen": self.batch.get(key),
            "value": encode_value(send_value, blobs),
            "error": None,
            "deps": [list(k) for k in sorted(ctx.cell_deps)],
            "range_deps": [list(rg) for rg in sorted(ctx.range_deps)],
            "spill": spill_msg,
            "names": sorted(names),
            "elapsed": elapsed,
        }, blobs)

    def render_request(self, header: Dict[str, Any]) -> None:
        """Re-render a cell's live figure (resize / zoom) without re-running its code."""
        key = tuple(header["key"])
        sheet = self.sheets.get(key[0])
        cell = sheet.cells.get((key[1], key[2])) if sheet else None
        reply = {"type": P.IMAGE, "key": list(key), "gen": header.get("gen"), "req": header.get("req")}
        blobs: List[bytes] = []
        if cell is None or cell.kind != P.KIND_FORMULA or not cell.computed or not plotting.renderable(cell.value):
            reply["error"] = "the figure is not available in this session; recalculate the cell"
            self.send(reply)
            return
        try:
            self.running_user_code = True
            try:
                image = plotting.render(cell.value, header.get("width"), header.get("height"),
                                        float(header.get("scale") or plotting.DEFAULT_SCALE),
                                        header.get("limits"), bool(header.get("reset")))
            finally:
                self.running_user_code = False
        except BaseException as exc:
            reply["error"] = short_error(exc)
            self.send(reply)
            return
        reply["value"] = encode_value(image, blobs)
        self.send(reply, blobs)

    def cell_chart(self, key: Key) -> Optional[dict]:
        cell = self.sheets[key[0]].cells.get((key[1], key[2]))
        return dict(cell.chart) if cell is not None and cell.chart else None

    def write_chart(self, key: Key, chart: Optional[dict]) -> None:
        ctx = self._writer("changing charts")
        if chart is not None:
            try:
                chart = plotting.normalize_chart(chart)
            except plotting.ChartError as exc:
                raise WorkbookWriteError("%s: %s" % (self.key_label(key), exc)) from None
        cell = self.sheets[key[0]].cells.get((key[1], key[2]))
        if cell is None or cell.kind != P.KIND_FORMULA:
            raise WorkbookWriteError("%s: a chart needs a formula cell that returns a figure" % self.key_label(key))
        self._journal_cell(ctx, key)
        cell.chart = chart
        ctx.edits.append({"op": "chart", "key": list(key), "chart": chart})

    def _spill_collision(self, anchor: Key, grid: List[List[Any]]) -> Optional[Key]:
        sid, r0, c0 = anchor
        sheet = self.sheets[sid]
        h = len(grid)
        w = max(len(row) for row in grid)
        for i in range(h):
            for j in range(w):
                if i == 0 and j == 0:
                    continue
                k = (sid, r0 + i, c0 + j)
                cell = sheet.cells.get((k[1], k[2]))
                if cell is not None and (cell.kind != P.KIND_VALUE or cell.value is not None or cell.control):
                    return k
                owner = self.spill_owner.get(k)
                if owner is not None and owner != anchor:
                    return k
        return None

    # --------------------------------------------------------- definitions
    def _user_names(self, ns: dict) -> Dict[str, int]:
        return {k: id(v) for k, v in ns.items() if not k.startswith("__") and k not in api.API_NAMES and k != "sheet"}

    def run_code(self, header: Dict[str, Any]) -> None:
        exec_id = header.get("exec_id")
        scope = header["scope"]
        self.current_exec_id = exec_id
        changed: Set[str] = set()
        error = None
        tb = None
        try:
            if scope == P.SCOPE_MODULE:
                changed = self._run_module(header["name"], header["source"])
            else:
                if scope == P.SCOPE_GLOBAL:
                    ns = self.global_ns
                    sid = None
                    filename = "<global>"
                else:
                    sid = header["sheet_id"]
                    ns = self.sheets[sid].ns
                    filename = "<sheet %s>" % self.sheets[sid].name
                before = self._user_names(ns)
                ctx = ExecContext("definitions", sid, None, exec_id)
                self.ctx_stack.append(ctx)
                try:
                    code = compile_definitions(header["source"], filename)
                    self.running_user_code = True
                    try:
                        exec(code, ns)
                    finally:
                        self.running_user_code = False
                finally:
                    self.ctx_stack.pop()
                    after = self._user_names(ns)
                    changed = {k for k in set(before) | set(after) if before.get(k) != after.get(k)}
        except KeyboardInterrupt:
            error = "Execution cancelled"
        except SyntaxError as exc:
            error = "SyntaxError: %s (line %s)" % (exc.msg, exc.lineno)
            tb = format_user_traceback(exc)
        except BaseException as exc:  # includes SystemExit from user code
            error = short_error(exc)
            tb = format_user_traceback(exc)
        self.current_exec_id = None
        self.send({
            "type": P.RUN_DONE,
            "exec_id": exec_id,
            "scope": scope,
            "sheet_id": header.get("sheet_id"),
            "name": header.get("name"),
            "changed": sorted(changed),
            "handlers": len(self.change_handlers),
            "error": error,
            "traceback": tb,
        })

    def _run_module(self, name: str, source: str) -> Set[str]:
        self.module_sources[name] = source
        old = sys.modules.pop(name, None)
        changed = {name}
        try:
            self.running_user_code = True
            try:
                module = importlib.import_module(name)
            finally:
                self.running_user_code = False
        except BaseException:
            if old is not None:
                sys.modules[name] = old
            raise
        namespaces = [self.global_ns] + [s.ns for s in self.sheets.values()]
        for ns in namespaces:
            for k, v in list(dict.items(ns)):
                if v is old and old is not None:
                    changed.add(k)
                elif getattr(v, "__module__", None) == name:
                    changed.add(k)
        del module
        return changed

    def _run_console_code(self, source: str, filename: str, ns: dict) -> Any:
        """Interactive execution: module-level code in the sheet namespace,
        the value of a trailing expression is returned (and stored as ``_``)."""
        import ast

        from pyshared.kernel.codeexec import register_source

        register_source(filename, source)
        module = ast.parse(source, filename=filename, mode="exec")
        last = None
        if module.body and isinstance(module.body[-1], ast.Expr):
            last = module.body.pop()
        self.running_user_code = True
        try:
            if module.body:
                exec(compile(module, filename, "exec", dont_inherit=True), ns)
            if last is None:
                return None
            value = eval(compile(ast.Expression(last.value), filename, "eval", dont_inherit=True), ns)
        finally:
            self.running_user_code = False
        if value is not None:
            ns["_"] = value
        return value

    def _set_module_paths(self, paths: List[str]) -> None:
        """Make external module folders importable; forget modules loaded
        from them so the next Run imports the current files."""
        import os

        old = getattr(self, "_module_paths", [])
        for p in old:
            while p in sys.path:
                sys.path.remove(p)
        new = [os.path.abspath(p) for p in paths if isinstance(p, str) and p]
        for p in reversed(new):
            sys.path.insert(0, p)
        roots = [os.path.normcase(p) + os.sep for p in set(old) | set(new)]
        for name, mod in list(sys.modules.items()):
            f = getattr(mod, "__file__", None)
            if isinstance(f, str) and any(os.path.normcase(os.path.abspath(f)).startswith(r) for r in roots):
                sys.modules.pop(name, None)
        self._module_paths = new

    def completions(self, header: Dict[str, Any]) -> Dict[str, Any]:
        """Thread-safe-ish completion (called from the reader thread)."""
        from pyshared.kernel.completion import complete

        sid = header.get("sheet_id")
        sheet = self.sheets.get(sid) if sid else None
        namespaces = ([sheet.ns] if sheet is not None else []) + [self.global_ns]
        try:
            prefix, items = complete(header.get("text", ""), namespaces)
        except Exception:
            prefix, items = "", []
        return {"type": "completions", "req_id": header.get("req_id"), "prefix": prefix,
                "items": [[n, k] for n, k in items]}

    def reset_namespaces(self) -> None:
        """Forget all user definitions (used when the session is restarted)."""
        self.global_ns.clear()
        self.global_ns.update({"__builtins__": builtins, "__name__": "__workbook__"})
        self.global_ns.update(api.API_NAMES)
        for sheet in self.sheets.values():
            sheet.ns = SheetNamespace(self.global_ns)
            sheet.ns["__builtins__"] = builtins
            sheet.ns["sheet"] = api.SheetProxy(sheet.id)
        for name in list(self.module_sources):
            sys.modules.pop(name, None)

    # -------------------------------------------------------------- scripts
    def run_script(self, header: Dict[str, Any], blobs: Optional[List[bytes]] = None) -> None:
        exec_id = header.get("exec_id")
        self.current_exec_id = exec_id
        mode = header.get("mode")
        if mode in ("call", "events"):
            self._run_callback(header, blobs or [])
            self.current_exec_id = None
            return
        if header.get("key") is not None:
            key = tuple(header["key"])
            sid = key[0]
            sheet = self.sheets.get(sid)
            cell = sheet.cells.get((key[1], key[2])) if sheet else None
            if cell is None or cell.kind != P.KIND_SCRIPT:
                self._script_done(exec_id, None, "not a Script cell: %s" % self.key_label(key), None, 0, [])
                return
            source = cell.source or ""
            filename = "<script %s>" % self.key_label(key)
        else:
            key = None
            sid = header.get("sheet_id") or self.current_sheet_id()
            source = header["source"]
            filename = header.get("filename") or "<callback>"
        ctx = ExecContext("script", sid, key, exec_id)
        self.ctx_stack.append(ctx)
        error = None
        tb = None
        result_repr = None
        try:
            if header.get("mode") == "console":
                result = self._run_console_code(source, filename, self.sheets[sid].ns)
                if result is not None:
                    from pyshared.kernel.values import bounded_repr

                    result_repr = bounded_repr(api.unwrap_result(result), 20000)
            else:
                compiled = compile_cell(source, filename)
                if not compiled.empty:
                    fn = compiled.make_function(self.sheets[sid].ns)
                    self.running_user_code = True
                    try:
                        result = fn()
                    finally:
                        self.running_user_code = False
                    if result is not None:
                        from pyshared.kernel.values import bounded_repr

                        result_repr = bounded_repr(api.unwrap_result(result), 2000)
        except KeyboardInterrupt:
            error = "Script cancelled"
        except (CellSyntaxError, SyntaxError) as exc:
            error = "SyntaxError: %s (line %s)" % (exc.msg, exc.lineno)
            tb = format_user_traceback(exc) if not isinstance(exc, CellSyntaxError) else None
        except BaseException as exc:
            error = short_error(exc)
            tb = format_user_traceback(exc)
        finally:
            self.ctx_stack.pop()
        if error is not None:
            rolled_back = self._rollback(ctx)
            self._script_done(exec_id, key, error, tb, rolled_back, [], header=header)
        else:
            self._script_done(exec_id, key, None, None, 0, ctx.edits, ctx.blobs, result_repr, header=header)
        self.current_exec_id = None

    def _script_done(self, exec_id, key, error, tb, rolled_back, edits, blobs=None, result_repr=None, header=None):
        self.send({
            "type": P.SCRIPT_DONE,
            "exec_id": exec_id,
            "key": list(key) if key else None,
            "error": error,
            "traceback": tb,
            "rolled_back": rolled_back,
            "edits": edits,
            "result": result_repr,
            "label": (header or {}).get("label"),
            "handlers": len(self.change_handlers),
            "ran": (header or {}).get("ran"),
        }, blobs or [])

    # ------------------------------------------------------------ callbacks
    def _resolve_callable(self, name: str, ns: dict) -> Any:
        parts = name.split(".")
        try:
            obj = ns[parts[0]]
        except KeyError:
            obj = getattr(builtins, parts[0], None)
            if obj is None:
                if parts[0] in self.module_sources:
                    obj = importlib.import_module(parts[0])
                else:
                    raise NameError("callback %r is not defined (define it in the workbook code and press Run)" % name) from None
        for p in parts[1:]:
            obj = getattr(obj, p)
        if not callable(obj):
            raise TypeError("callback %r is not callable" % name)
        return obj

    @staticmethod
    def _call_with_event(fn: Any, event: Any) -> Any:
        import inspect

        try:
            sig = inspect.signature(fn)
        except (TypeError, ValueError):
            return fn(event)
        params = [p for p in sig.parameters.values()
                  if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD, p.VAR_POSITIONAL)]
        required = [p for p in params if p.default is p.empty and p.kind != p.VAR_POSITIONAL]
        if len(required) > 1:
            raise TypeError("callback %s must take at most one argument (the event)" % getattr(fn, "__name__", fn))
        return fn(event) if params else fn()

    def _make_event(self, data: Dict[str, Any], blobs: List[bytes]) -> "api.Event":
        key = tuple(data["key"]) if data.get("key") else None
        changes = []
        for k, old, new in data.get("changes", []):
            changes.append((api.CellProxy(tuple(k)), decode_value(old, blobs), decode_value(new, blobs)))
        return api.Event(
            kind=data.get("kind", "callback"),
            cell=api.CellProxy(key) if key else (changes[0][0] if changes else None),
            value=decode_value(data.get("value"), blobs) if "value" in data else (changes[0][2] if changes else None),
            old_value=decode_value(data.get("old_value"), blobs) if "old_value" in data else (changes[0][1] if changes else None),
            changes=changes,
            control=data.get("control"),
        )

    def _run_callback(self, header: Dict[str, Any], blobs: List[bytes]) -> None:
        """Button/control callbacks (mode 'call') and on_change handlers (mode 'events').

        Everything runs in one script context: workbook writes are allowed and
        are rolled back together if any handler raises."""
        exec_id = header.get("exec_id")
        mode = header["mode"]
        sid = header.get("sheet_id") or self.current_sheet_id()
        if sid not in self.sheets:
            self._script_done(exec_id, None, "sheet no longer exists", None, 0, [], header=header)
            return
        ns = self.sheets[sid].ns
        ctx = ExecContext("script", sid, None, exec_id)
        self.ctx_stack.append(ctx)
        error = tb = None
        ran = []
        try:
            if mode == "call":
                call = header["call"]
                event = self._make_event(call.get("event", {}), blobs)
                if event.cell is not None:
                    ctx.sheet_id = event.cell._key[0]
                    ns = self.sheets[ctx.sheet_id].ns
                self.running_user_code = True
                try:
                    if call.get("code"):
                        compiled = compile_cell(call["code"], header.get("filename") or "<callback>", ("event",))
                        if not compiled.empty:
                            compiled.make_function(ns)(event)
                    elif call.get("callback"):
                        self._call_with_event(self._resolve_callable(call["callback"], ns), event)
                finally:
                    self.running_user_code = False
                ran.append(call.get("callback") or "inline code")
            else:
                changes = [(tuple(k), old, new) for k, old, new in header.get("changes", [])]
                for reg, handler in list(self.change_handlers.items()):
                    hsid, r1, c1, r2, c2 = reg[:5]
                    hits = [c for c in changes if c[0][0] == hsid and r1 <= c[0][1] <= r2 and c1 <= c[0][2] <= c2]
                    if not hits:
                        continue
                    event = self._make_event({"kind": "change", "changes": [[list(k), o, n] for k, o, n in hits]}, blobs)
                    ctx.sheet_id = hsid
                    self.running_user_code = True
                    try:
                        self._call_with_event(handler, event)
                    finally:
                        self.running_user_code = False
                    ran.append(getattr(handler, "__qualname__", repr(handler)))
        except KeyboardInterrupt:
            error = "Callback cancelled"
        except (CellSyntaxError, SyntaxError) as exc:
            error = "SyntaxError: %s (line %s)" % (exc.msg, exc.lineno)
        except BaseException as exc:
            error = short_error(exc)
            tb = format_user_traceback(exc)
        finally:
            self.ctx_stack.pop()
        hdr = dict(header)
        hdr["label"] = header.get("label") or ("on_change: " + ", ".join(ran) if ran else "on_change")
        hdr["ran"] = ran
        if error is not None:
            rolled_back = self._rollback(ctx)
            self._script_done(exec_id, None, error, tb, rolled_back, [], header=hdr)
        else:
            self._script_done(exec_id, None, None, None, 0, ctx.edits, ctx.blobs, None, header=hdr)
        self._last_ran = ran

    def register_change_handler(self, ref: str, handler: Any) -> None:
        if not callable(handler):
            raise TypeError("on_change handler must be callable")
        sid, r1, c1, r2, c2 = self.resolve_ref(ref)
        key = (sid, r1, c1, r2, c2, getattr(handler, "__module__", None), getattr(handler, "__qualname__", repr(handler)))
        self.change_handlers[key] = handler

    # -------------------------------------------------------------- controls
    def write_control(self, key: Key, control: Optional[dict], value: Any = None, set_value: bool = False) -> None:
        from .controls import ControlError, default_value, normalize_control

        ctx = self._writer("adding controls")
        if key[0] not in self.sheets:
            raise ReferenceNotFound("sheet %r no longer exists" % key[0])
        if control is not None:
            try:
                control = normalize_control(control)
            except ControlError as exc:
                raise WorkbookWriteError("%s: %s" % (self.key_label(key), exc)) from None
        self._journal_cell(ctx, key)
        sheet = self.sheets[key[0]]
        old = sheet.cells.get((key[1], key[2]))
        style = old.style if old is not None else None
        if old is not None and old.kind == P.KIND_VALUE:
            current = old.value
        else:
            current = None
        if set_value:
            current = value
        elif control is not None and current is None and not control.get("link"):
            current = default_value(control)
        tree = encode_value(current, ctx.blobs, strict=True)
        if control is None and current is None and not style:
            sheet.cells.pop((key[1], key[2]), None)
        else:
            sheet.cells[(key[1], key[2])] = MCell(P.KIND_VALUE, None, current, None, True, style, control)
        ctx.edits.append({"op": "control", "key": list(key), "control": control, "value": tree})


def _to_grid(data: Any, h: int, w: int) -> List[List[Any]]:
    """Coerce assignment data to an h x w grid (scalars broadcast)."""
    root = type(data).__module__.partition(".")[0]
    if root == "pandas":
        import pandas as pd

        if isinstance(data, pd.DataFrame):
            data = data.values.tolist()
        elif isinstance(data, pd.Series):
            data = data.tolist()
    if root == "numpy":
        data = data.tolist()
    if isinstance(data, (str, bytes)) or not isinstance(data, (list, tuple)):
        return [[data] * w for _ in range(h)]
    rows = list(data)
    if rows and all(isinstance(r, (list, tuple)) for r in rows):
        grid = [list(r) for r in rows]
    elif h == 1:
        grid = [rows]
    elif w == 1:
        grid = [[x] for x in rows]
    else:
        raise ValueError("cannot assign a flat sequence of %d items to a %dx%d range" % (len(rows), h, w))
    if len(grid) != h or any(len(r) != w for r in grid):
        got = "%dx%d" % (len(grid), max((len(r) for r in grid), default=0))
        raise ValueError("shape mismatch: range is %dx%d but data is %s" % (h, w, got))
    return grid


__all__ = ["Session", "MCell", "SheetNamespace", "SpillError"]
