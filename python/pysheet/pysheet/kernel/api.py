"""The workbook API available to formulas, scripts and definitions.

Reading
    ``cell("A1")``, ``cell("Sheet2!B3")``      -> value (dependency recorded)
    ``cells("A1:B10")``                         -> 1-D list for a single row or
                                                 column, otherwise list of rows
    ``sheet["A1"]``                             -> :class:`CellProxy`
    ``sheet["A1:B10"]``                         -> :class:`RangeProxy`
    ``workbook["Sheet2"]["A1"]``                -> :class:`CellProxy`

Writing (Script cells and callbacks only)
    ``sheet["A1"] = 5``, ``sheet["A1"].value = 5``, ``sheet["A1"].formula = "..."``
    ``sheet["B2:B101"] = values``, ``sheet["A1"].style.bold = True``

A :class:`CellProxy` returned as the final expression of a formula is
unwrapped to its value; arithmetic on proxies operates on their value.
"""

from __future__ import annotations

import operator
from typing import Any, List, Optional

from .addressing import format_cell, format_range, parse_ref
from .errors import ReferenceNotFound, SpillError

_session = None  # set by Session.__init__


def _s():
    if _session is None:  # pragma: no cover - only outside a kernel
        raise RuntimeError("the workbook API is only available inside a PySheet kernel")
    return _session


# ---------------------------------------------------------------------------
# Functions
# ---------------------------------------------------------------------------


def cell(ref: str) -> Any:
    """Return the value of a single cell, e.g. ``cell("A1")``."""
    s = _s()
    sid, r1, c1, r2, c2 = s.resolve_ref(ref)
    if (r1, c1) != (r2, c2):
        raise ReferenceNotFound("cell() expects a single cell, got range %r; use cells()" % ref)
    return s.read_cell((sid, r1, c1))


def cells(ref: str) -> List[Any]:
    """Return range values: a flat list for one row/column, else a list of rows."""
    s = _s()
    sid, r1, c1, r2, c2 = s.resolve_ref(ref)
    grid = s.read_range(sid, r1, c1, r2, c2)
    if r1 == r2:
        return grid[0]
    if c1 == c2:
        return [row[0] for row in grid]
    return grid


class Spill:
    """Marks a formula result to be spilled into adjacent cells."""

    __slots__ = ("value", "header", "index")

    def __init__(self, value: Any, header: bool = False, index: bool = False):
        self.value = value
        self.header = header
        self.index = index

    def to_grid(self) -> List[List[Any]]:
        v = self.value
        root = type(v).__module__.partition(".")[0]
        if root == "pandas":
            import pandas as pd

            if isinstance(v, pd.Series):
                v = v.to_frame()
            if isinstance(v, pd.DataFrame):
                rows = []
                if self.header:
                    head = [str(c) for c in v.columns]
                    rows.append(([v.index.name] if self.index else []) + head)
                for idx, rec in zip(v.index, v.itertuples(index=False, name=None)):
                    rows.append(([idx] if self.index else []) + [_scalar(x) for x in rec])
                return rows or [[None]]
        if root == "numpy":
            import numpy as np

            if isinstance(v, np.ndarray):
                if v.ndim == 0:
                    return [[_scalar(v[()])]]
                if v.ndim == 1:
                    return [[_scalar(x)] for x in v.tolist()] or [[None]]
                if v.ndim == 2:
                    return [[_scalar(x) for x in row] for row in v.tolist()] or [[None]]
                raise SpillError("cannot spill an array with %d dimensions" % v.ndim)
        if isinstance(v, (list, tuple)):
            if not v:
                return [[None]]
            if all(isinstance(r, (list, tuple)) for r in v):
                width = max(len(r) for r in v)
                return [list(r) + [None] * (width - len(r)) for r in v]
            return [[x] for x in v]
        if isinstance(v, dict):
            return [[k, x] for k, x in v.items()] or [[None]]
        return [[v]]


def _scalar(x: Any) -> Any:
    item = getattr(x, "item", None)
    if item is not None and type(x).__module__.partition(".")[0] == "numpy":
        try:
            return x.item()
        except Exception:
            return x
    return x


def spill(value: Any, header: bool = False, index: bool = False) -> Spill:
    """Spill a list / 2-D list / ndarray / DataFrame into neighbouring cells."""
    return Spill(value, header=header, index=index)


def read_table(path: str, **options) -> List[List[Any]]:
    """Read a CSV/delimited text file into a list of typed rows (no workbook change).

    Relative paths are relative to the workbook's folder.  Options: see
    ``pyshared.kernel.csvio`` (delimiter, decimal, thousands, skip_rows, header,
    encoding, column_types, date_format, max_rows).
    """
    return _s().read_table(path, options)


def on_change(ref: str, handler=None):
    """Run *handler(event)* when the user changes cells in *ref*.

    Usable as a call ``on_change("A1:A10", fn)`` or a decorator
    ``@on_change("Inputs!B2")``.  Edits made by scripts, callbacks, the
    console, undo/redo and formula recalculation do not trigger handlers.
    """
    if handler is None:
        def decorator(fn):
            _s().register_change_handler(ref, fn)
            return fn

        return decorator
    _s().register_change_handler(ref, handler)
    return handler


class Event:
    """Passed to control callbacks and on_change handlers.

    * ``kind``      – 'button', 'checkbox', 'dropdown', 'slider' or 'change'
    * ``cell``      – CellProxy of the control (or first changed cell)
    * ``value`` / ``old_value``
    * ``changes``   – list of (CellProxy, old, new) for change events
    * ``control``   – the control specification dict (controls only)
    """

    __slots__ = ("kind", "cell", "value", "old_value", "changes", "control")

    def __init__(self, kind, cell, value=None, old_value=None, changes=None, control=None):
        self.kind = kind
        self.cell = cell
        self.value = value
        self.old_value = old_value
        self.changes = changes or []
        self.control = control

    @property
    def sheet(self):
        return self.cell.sheet if self.cell is not None else None

    @property
    def cells(self):
        return [c for c, _, _ in self.changes] or ([self.cell] if self.cell is not None else [])

    def __repr__(self):
        return "<Event %s %s value=%r>" % (self.kind, self.cell.address if self.cell else "", self.value)


def progress(fraction: Optional[float] = None, message: str = "") -> None:
    """Report progress (0..1) of a long-running calculation or script."""
    _s().report_progress(fraction, message)


# ---------------------------------------------------------------------------
# Proxies
# ---------------------------------------------------------------------------


def _binop(op, reflected=False):
    def method(self, other):
        a = self.value
        b = other.value if isinstance(other, (CellProxy, RangeProxy)) else other
        return op(b, a) if reflected else op(a, b)

    return method


def _unop(op):
    def method(self):
        return op(self.value)

    return method


class _ValueOps:
    """Arithmetic / comparison delegation to ``.value``."""

    __slots__ = ()

    for _name, _op in (
        ("add", operator.add), ("sub", operator.sub), ("mul", operator.mul),
        ("truediv", operator.truediv), ("floordiv", operator.floordiv), ("mod", operator.mod),
        ("pow", operator.pow), ("matmul", operator.matmul), ("and", operator.and_),
        ("or", operator.or_), ("xor", operator.xor), ("lshift", operator.lshift), ("rshift", operator.rshift),
    ):
        locals()["__%s__" % _name] = _binop(_op)
        locals()["__r%s__" % _name] = _binop(_op, reflected=True)
    for _name, _op in (("lt", operator.lt), ("le", operator.le), ("gt", operator.gt), ("ge", operator.ge)):
        locals()["__%s__" % _name] = _binop(_op)
    for _name, _op in (("neg", operator.neg), ("pos", operator.pos), ("abs", operator.abs), ("invert", operator.invert)):
        locals()["__%s__" % _name] = _unop(_op)
    del _name, _op

    def __float__(self):
        return float(self.value)

    def __int__(self):
        return int(self.value)

    def __index__(self):
        return operator.index(self.value)

    def __bool__(self):
        return bool(self.value)

    def __iter__(self):
        return iter(self.value)

    def __len__(self):
        return len(self.value)

    def __array__(self, dtype=None, copy=None):
        import numpy as np

        return np.asarray(self.value, dtype=dtype)


class StyleProxy:
    """Read/write access to a cell's style properties."""

    PROPS = (
        "font_family", "font_size", "bold", "italic", "underline", "color", "background",
        "h_align", "v_align", "number_format", "wrap", "border_top", "border_bottom", "border_left", "border_right",
    )

    __slots__ = ("_key",)

    def __init__(self, key):
        object.__setattr__(self, "_key", key)

    def __getattr__(self, name):
        if name not in StyleProxy.PROPS:
            raise AttributeError(name)
        return _s().get_style(self._key).get(name)

    def __setattr__(self, name, value):
        if name not in StyleProxy.PROPS:
            raise AttributeError("unknown style property %r" % name)
        _s().set_style(self._key, {name: value})

    def update(self, **props):
        unknown = set(props) - set(StyleProxy.PROPS)
        if unknown:
            raise AttributeError("unknown style properties: %s" % ", ".join(sorted(unknown)))
        _s().set_style(self._key, props)

    def as_dict(self):
        return dict(_s().get_style(self._key))

    def __repr__(self):
        return "<Style %s %r>" % (format_cell(self._key[1], self._key[2]), self.as_dict())


class CellProxy(_ValueOps):
    __slots__ = ("_key",)

    def __init__(self, key):
        object.__setattr__(self, "_key", key)

    @property
    def address(self) -> str:
        return format_cell(self._key[1], self._key[2])

    @property
    def row(self) -> int:
        """0-based row index."""
        return self._key[1]

    @property
    def col(self) -> int:
        """0-based column index."""
        return self._key[2]

    @property
    def sheet(self) -> "SheetProxy":
        return SheetProxy(self._key[0])

    @property
    def value(self) -> Any:
        return _s().read_cell(self._key)

    @value.setter
    def value(self, v: Any) -> None:
        _s().write_value(self._key, v)

    @property
    def formula(self) -> Optional[str]:
        return _s().cell_source(self._key, "formula")

    @formula.setter
    def formula(self, source: str) -> None:
        _s().write_source(self._key, "formula", source)

    @property
    def type(self) -> str:
        return _s().cell_kind(self._key)

    @property
    def error(self) -> Optional[str]:
        return _s().cell_error_message(self._key)

    @property
    def style(self) -> StyleProxy:
        return StyleProxy(self._key)

    @property
    def control(self):
        """The control specification of this cell (dict) or None."""
        return _s().cell_control(self._key)

    @property
    def chart(self):
        """Chart presentation options of this cell (dict) or None."""
        return _s().cell_chart(self._key)

    def set_type(self, kind: str, source: str) -> None:
        """Set a typed cell: kind in 'formula', 'script', 'latex'."""
        _s().write_source(self._key, kind, source)

    def clear(self) -> None:
        _s().clear_cell(self._key)

    def __eq__(self, other):
        b = other.value if isinstance(other, (CellProxy, RangeProxy)) else other
        return self.value == b

    def __ne__(self, other):
        return not self.__eq__(other)

    __hash__ = None

    def __repr__(self):
        return "<Cell %s!%s>" % (_s().sheet_name(self._key[0]), self.address)


class RangeProxy(_ValueOps):
    __slots__ = ("_sid", "_r1", "_c1", "_r2", "_c2")

    def __init__(self, sid, r1, c1, r2, c2):
        object.__setattr__(self, "_sid", sid)
        object.__setattr__(self, "_r1", r1)
        object.__setattr__(self, "_c1", c1)
        object.__setattr__(self, "_r2", r2)
        object.__setattr__(self, "_c2", c2)

    @property
    def address(self) -> str:
        return format_range(self._r1, self._c1, self._r2, self._c2)

    @property
    def shape(self):
        return (self._r2 - self._r1 + 1, self._c2 - self._c1 + 1)

    @property
    def values(self) -> List[Any]:
        grid = _s().read_range(self._sid, self._r1, self._c1, self._r2, self._c2)
        if self._r1 == self._r2:
            return grid[0]
        if self._c1 == self._c2:
            return [row[0] for row in grid]
        return grid

    @values.setter
    def values(self, data: Any) -> None:
        _s().write_range(self._sid, self._r1, self._c1, self._r2, self._c2, data)

    @property
    def value(self) -> List[Any]:
        return self.values

    @value.setter
    def value(self, data: Any) -> None:
        self.values = data

    def grid(self) -> List[List[Any]]:
        """Always a list of rows."""
        return _s().read_range(self._sid, self._r1, self._c1, self._r2, self._c2)

    def cells(self):
        for r in range(self._r1, self._r2 + 1):
            for c in range(self._c1, self._c2 + 1):
                yield CellProxy((self._sid, r, c))

    def clear(self) -> None:
        for cp in self.cells():
            cp.clear()

    def to_numpy(self):
        import numpy as np

        return np.asarray(self.values)

    def to_dataframe(self, header: bool = True):
        import pandas as pd

        grid = self.grid()
        if header and grid:
            return pd.DataFrame(grid[1:], columns=grid[0])
        return pd.DataFrame(grid)

    @property
    def style(self):
        return _RangeStyle(self)

    __hash__ = None

    def __repr__(self):
        return "<Range %s!%s>" % (_s().sheet_name(self._sid), self.address)


class _RangeStyle:
    __slots__ = ("_rng",)

    def __init__(self, rng):
        object.__setattr__(self, "_rng", rng)

    def __setattr__(self, name, value):
        self.update(**{name: value})

    def update(self, **props):
        for cp in self._rng.cells():
            cp.style.update(**props)


class SheetProxy:
    __slots__ = ("_sid",)

    def __init__(self, sid: str):
        self._sid = sid

    @property
    def id(self) -> str:
        return self._sid

    @property
    def name(self) -> str:
        return _s().sheet_name(self._sid)

    @name.setter
    def name(self, new_name: str) -> None:
        _s().rename_sheet(self._sid, new_name)

    def _parse(self, ref: str):
        r = parse_ref(ref)
        if r.sheet is not None:
            raise ReferenceNotFound("use workbook[%r][...] for references on other sheets" % r.sheet)
        return r

    def __getitem__(self, ref: str):
        r = self._parse(ref)
        if r.is_single:
            return CellProxy((self._sid, r.r1, r.c1))
        return RangeProxy(self._sid, r.r1, r.c1, r.r2, r.c2)

    def __setitem__(self, ref: str, value: Any) -> None:
        r = self._parse(ref)
        if r.is_single:
            _s().write_value((self._sid, r.r1, r.c1), value)
        else:
            _s().write_range(self._sid, r.r1, r.c1, r.r2, r.c2, value)

    def cell(self, row: int, col: int) -> CellProxy:
        """0-based row/column access."""
        return CellProxy((self._sid, int(row), int(col)))

    # -- controls (Script cells and callbacks only) ----------------------
    @staticmethod
    def _callback_spec(callback) -> dict:
        if callback is None:
            return {}
        if isinstance(callback, str):
            return {"callback": callback}
        if callable(callback):
            name = getattr(callback, "__qualname__", "")
            module = getattr(callback, "__module__", "")
            if "<" in name or "." in name and not module:
                raise ValueError("callback must be a module-level function (or pass its name / inline code=...)")
            prefix = "" if module in ("__workbook__", "__sheet__", None) else module + "."
            return {"callback": prefix + name}
        raise TypeError("callback must be a function or its name")

    def _cell_key(self, ref: str):
        r = self._parse(ref)
        if not r.is_single:
            raise ReferenceNotFound("controls are placed in a single cell, got %r" % ref)
        return (self._sid, r.r1, r.c1)

    def add_button(self, ref: str, text: str = "Button", callback=None, code: Optional[str] = None) -> CellProxy:
        spec = {"type": "button", "label": text, "code": code}
        spec.update(self._callback_spec(callback))
        _s().write_control(self._cell_key(ref), spec)
        return self[ref]

    def add_checkbox(self, ref: str, label: str = "", value: bool = False, link: Optional[str] = None,
                     callback=None, code: Optional[str] = None) -> CellProxy:
        spec = {"type": "checkbox", "label": label, "link": link, "code": code}
        spec.update(self._callback_spec(callback))
        _s().write_control(self._cell_key(ref), spec, bool(value), set_value=link is None)
        return self[ref]

    def add_dropdown(self, ref: str, options=None, value=None, options_ref: Optional[str] = None,
                     link: Optional[str] = None, callback=None, code: Optional[str] = None) -> CellProxy:
        spec = {"type": "dropdown", "options": list(options) if options is not None else None,
                "options_ref": options_ref, "link": link, "code": code}
        spec.update(self._callback_spec(callback))
        if value is None and options:
            value = list(options)[0]
        _s().write_control(self._cell_key(ref), spec, value, set_value=link is None and value is not None)
        return self[ref]

    def add_slider(self, ref: str, min: float = 0, max: float = 100, step: float = 1, value=None,
                   link: Optional[str] = None, callback=None, code: Optional[str] = None) -> CellProxy:
        spec = {"type": "slider", "min": min, "max": max, "step": step, "link": link, "code": code}
        spec.update(self._callback_spec(callback))
        if value is not None and link is None:
            from .controls import normalize_control, snap_slider

            value = snap_slider(normalize_control(spec), value)
        _s().write_control(self._cell_key(ref), spec, value, set_value=value is not None and link is None)
        return self[ref]

    def add_chart(self, ref: str, source: str, anchor: Optional[str] = None, width: int = 480, height: int = 320,
                  refresh: str = "auto", placement: str = "sheet", title: Optional[str] = None) -> CellProxy:
        """Create a chart: a formula cell (*source* must return a figure) shown
        as a picture whose top-left corner sits at *anchor* (default: the cell)."""
        key = self._cell_key(ref)
        anchor_key = self._cell_key(anchor) if anchor else key
        _s().write_source(key, "formula", source)
        spec = {"width": width, "height": height, "refresh": refresh, "placement": placement,
                "anchor": [anchor_key[1], anchor_key[2]]}
        if title:
            spec["title"] = title
        _s().write_chart(key, spec)
        return self[ref]

    def import_csv(self, path: str, at: str = "A1", **options):
        """Write a CSV/delimited file's values starting at *at*; returns (rows, columns)."""
        rows = _s().read_table(path, options)
        if not rows:
            return (0, 0)
        width = max(len(r) for r in rows)
        grid = [list(r) + [None] * (width - len(r)) for r in rows]
        r = self._parse(at)
        _s().write_range(self._sid, r.r1, r.c1, r.r1 + len(grid) - 1, r.c1 + width - 1, grid)
        return (len(grid), width)

    def remove_chart(self, ref: str) -> None:
        """Remove chart presentation (the formula cell stays)."""
        _s().write_chart(self._cell_key(ref), None)

    def remove_control(self, ref: str) -> None:
        _s().write_control(self._cell_key(ref), None)

    def used_range(self) -> Optional[RangeProxy]:
        bounds = _s().used_bounds(self._sid)
        return None if bounds is None else RangeProxy(self._sid, *bounds)

    def __eq__(self, other):
        return isinstance(other, SheetProxy) and other._sid == self._sid

    def __hash__(self):
        return hash(self._sid)

    def __repr__(self):
        return "<Sheet %r>" % self.name


class _CurrentSheet:
    """``sheet`` in the global namespace: the sheet of the running cell."""

    __slots__ = ()

    def _target(self) -> SheetProxy:
        return SheetProxy(_s().current_sheet_id())

    def __getitem__(self, ref):
        return self._target()[ref]

    def __setitem__(self, ref, value):
        self._target()[ref] = value

    def __getattr__(self, name):
        return getattr(self._target(), name)

    def __repr__(self):
        return repr(self._target())


class WorkbookProxy:
    __slots__ = ()

    def __getitem__(self, name: str) -> SheetProxy:
        return SheetProxy(_s().sheet_id(name))

    def __contains__(self, name: str) -> bool:
        try:
            _s().sheet_id(name)
            return True
        except ReferenceNotFound:
            return False

    def __iter__(self):
        return iter(self.sheets)

    @property
    def sheets(self) -> List[SheetProxy]:
        return [SheetProxy(sid) for sid in _s().sheet_order()]

    def add_sheet(self, name: str) -> SheetProxy:
        return SheetProxy(_s().add_sheet(name))

    def import_csv(self, path: str, sheet: Optional[str] = None, at: str = "A1", **options) -> SheetProxy:
        """Import a CSV/delimited file into *sheet* (created when missing;
        default: a new sheet named after the file).  Returns the sheet."""
        import os

        name = sheet or os.path.splitext(os.path.basename(path))[0] or "Import"
        if name in self:
            target = self[name]
        else:
            target = self.add_sheet(name)
        target.import_csv(path, at=at, **options)
        return target

    def __repr__(self):
        return "<Workbook %s>" % [s.name for s in self.sheets]


workbook = WorkbookProxy()
current_sheet = _CurrentSheet()

API_NAMES = {
    "cell": cell,
    "cells": cells,
    "spill": spill,
    "progress": progress,
    "on_change": on_change,
    "read_table": read_table,
    "workbook": workbook,
    "sheet": current_sheet,
}


def unwrap_result(value: Any) -> Any:
    if isinstance(value, CellProxy):
        return value.value
    if isinstance(value, RangeProxy):
        return value.values
    return value
