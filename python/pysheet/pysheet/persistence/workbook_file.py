"""Native ``.pysheet`` workbook file (ZIP container).

Layout::

    manifest.json                 format id, format version, ids, timestamps
    workbook.json                 sheet order, styles, module list
    sheets/<sheet-id>.json        cells (sources, input values, styles), merges, sizes, background pictures
    data/<sheet-id>/<n>.bin       binary payloads for input values (npy / bytes)
    python/global.py              global definitions
    python/sheets/<sheet-id>.py   per-sheet definitions
    python/modules/<name>.py      embedded modules
    cache/results.json            last formula results, errors, spills, freshness
    cache/blobs/<n>.bin           binary payloads for cached results
    settings/workbook.json        workbook-specific calculation settings

Loading never executes code and never unpickles.  Member names are matched
against an allow-list, sizes are bounded, and JSON is schema-checked.
Saving writes a temporary archive next to the target, validates it by
reading it back, then atomically replaces the target.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import zipfile
from typing import Any, Dict, List

from pysheet import __version__
from pysheet.core.cell import CalcState, Cell, CellType
from pysheet.core.styles import StyleTable
from pysheet.core.workbook import FORMAT_VERSION, DEFAULT_SETTINGS, Workbook, validate_module_name, validate_sheet_name
from pysheet.core.worksheet import Worksheet
from pysheet.kernel.controls import ControlError, normalize_control
from pyshared.kernel.plotting import ChartError, normalize_chart
from pysheet.core.charts import normalize_comment, normalize_textbox
from pysheet.core.condformat import RuleError, normalize_rules
from pyshared.kernel.values import ValueDecodeError, decode_value, encode_value
from pysheet.core.backgrounds import MAX_BACKGROUNDS, BackgroundError, from_record as bg_from_record, to_record as bg_record

from pyshared.persistence import container as _container
from pyshared.persistence.container import (  # noqa: F401  (limits re-exported)
    MAX_JSON_SIZE,
    MAX_MEMBER_SIZE,
    MAX_MEMBERS,
    MAX_RATIO,
    MAX_TOTAL_SIZE,
    ContainerError,
    json_bytes as _json_bytes,
)

from .migrations import migrate

FORMAT_ID = "pysheet-workbook"
EXTENSION = ".pysheet"

_ID = r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}"
_ALLOWED = [
    re.compile(r"^manifest\.json$"),
    re.compile(r"^workbook\.json$"),
    re.compile(r"^settings/workbook\.json$"),
    re.compile(r"^cache/results\.json$"),
    re.compile(r"^cache/blobs/\d{1,9}\.bin$"),
    re.compile(r"^sheets/%s\.json$" % _ID),
    re.compile(r"^data/%s/\d{1,9}\.bin$" % _ID),
    re.compile(r"^python/global\.py$"),
    re.compile(r"^python/sheets/%s\.py$" % _ID),
    re.compile(r"^python/modules/[A-Za-z_][A-Za-z0-9_.]{0,99}\.py$"),
]


class WorkbookFileError(ContainerError):
    """The file is not a valid workbook (corrupt, malicious or unsupported)."""


# ---------------------------------------------------------------------------
# Save
# ---------------------------------------------------------------------------


def _check_id(value: str, what: str) -> str:
    if not re.fullmatch(_ID, value or ""):
        raise WorkbookFileError("invalid %s id %r" % (what, value))
    return value


def build_members(wb: Workbook) -> Dict[str, bytes]:
    """Serialise *wb* into archive members (name -> bytes)."""
    members: Dict[str, bytes] = {}
    now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    members["manifest.json"] = _json_bytes({
        "format": FORMAT_ID,
        "format_version": FORMAT_VERSION,
        "app_version": __version__,
        "workbook_id": _check_id(wb.id, "workbook"),
        "saved": now,
    })
    members["workbook.json"] = _json_bytes({
        "sheets": [{"id": _check_id(s.id, "sheet"), "name": s.name} for s in wb.sheets],
        "styles": wb.styles.to_list(),
        "modules": list(wb.modules.keys()),
    })
    members["settings/workbook.json"] = _json_bytes({k: wb.settings.get(k) for k in sorted(set(wb.settings) | set(DEFAULT_SETTINGS))})
    members["python/global.py"] = wb.global_code.encode("utf-8")
    for name, src in wb.modules.items():
        members["python/modules/%s.py" % validate_module_name(name)] = src.encode("utf-8")

    cache_blobs: List[bytes] = []
    cache_cells: List[dict] = []
    cache_spills: List[dict] = []
    for sheet in wb.sheets:
        blobs: List[bytes] = []
        cells = []
        for (r, c), cell in sorted(sheet.cells.items()):
            rec: Dict[str, Any] = {"r": r, "c": c}
            if cell.kind is not CellType.VALUE:
                rec["k"] = cell.kind.value
            if cell.source is not None:
                rec["s"] = cell.source
            if cell.kind is CellType.VALUE and cell.value is not None:
                rec["v"] = encode_value(cell.value, blobs)
            if cell.style_id:
                rec["st"] = cell.style_id
            if cell.flags:
                rec["f"] = cell.flags
            cells.append(rec)
            if cell.kind is CellType.FORMULA and (cell.value is not None or cell.error is not None):
                cache_cells.append({
                    "sheet": sheet.id, "r": r, "c": c,
                    "v": encode_value(cell.value, cache_blobs) if cell.error is None else None,
                    "e": cell.error,
                    "fresh": cell.state in (CalcState.FRESH, CalcState.ERROR),
                })
        for (ar, ac), region in sorted(sheet.spill_regions.items()):
            grid = [[None] * (region[3] - region[1] + 1) for _ in range(region[2] - region[0] + 1)]
            anchor_cell = sheet.cells.get((ar, ac))
            grid[0][0] = anchor_cell.value if anchor_cell is not None else None
            for (r, c), owner in sheet.spill_owner.items():
                if owner == (ar, ac):
                    grid[r - region[0]][c - region[1]] = sheet.spill_values.get((r, c))
            cache_spills.append({"sheet": sheet.id, "anchor": [ar, ac], "region": list(region),
                                 "values": encode_value(grid, cache_blobs)})
        members["sheets/%s.json" % sheet.id] = _json_bytes({
            "id": sheet.id,
            "name": sheet.name,
            "cells": cells,
            "merges": [list(m) for m in sheet.merges],
            "conditional_formats": [dict(r) for r in sheet.cond_formats],
            "col_widths": {str(k): v for k, v in sorted(sheet.col_widths.items())},
            "row_heights": {str(k): v for k, v in sorted(sheet.row_heights.items())},
            "backgrounds": [bg_record(p, encode_value(p.image, blobs)) for p in sheet.backgrounds],
            "blobs": len(blobs),
        })
        for i, b in enumerate(blobs):
            members["data/%s/%d.bin" % (sheet.id, i)] = b
        if sheet.code:
            members["python/sheets/%s.py" % sheet.id] = sheet.code.encode("utf-8")
    members["cache/results.json"] = _json_bytes({"cells": cache_cells, "spills": cache_spills, "blobs": len(cache_blobs)})
    for i, b in enumerate(cache_blobs):
        members["cache/blobs/%d.bin" % i] = b
    return members


def save_workbook(wb: Workbook, path: str, keep_backup: bool = False) -> None:
    """Atomically write *wb* to *path*."""
    write_members(build_members(wb), path, keep_backup)


def write_members(members: Dict[str, bytes], path: str, keep_backup: bool = False) -> None:
    """Write already serialised members (see :func:`build_members`) to *path*:
    compress, write a temporary file, verify it by reading it back, swap it in.
    Touches no workbook object, so it can run on a background thread while
    the user keeps working.  See :func:`pyshared.persistence.container.write_members`."""
    _container.write_members(members, path, keep_backup, validate=lambda p: load_workbook(p),
                             error_cls=WorkbookFileError, what="workbook")


# ---------------------------------------------------------------------------
# Load
# ---------------------------------------------------------------------------


def _Archive(zf: zipfile.ZipFile) -> _container.Archive:
    return _container.Archive(zf, _ALLOWED, WorkbookFileError)


def _expect(cond: bool, message: str) -> None:
    if not cond:
        raise WorkbookFileError(message)


def _int(v: Any, what: str, lo: int = 0, hi: int = 10 ** 9) -> int:
    _expect(isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi, "invalid %s: %r" % (what, v))
    return v


def load_workbook(path: str) -> Workbook:
    try:
        with zipfile.ZipFile(path, "r") as zf:
            return _load(_Archive(zf))
    except zipfile.BadZipFile as exc:
        raise WorkbookFileError("not a PySheet workbook (bad archive): %s" % exc) from None
    except WorkbookFileError:
        raise
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise WorkbookFileError("invalid workbook content: %s: %s" % (type(exc).__name__, exc)) from None


def _load(ar: _Archive) -> Workbook:
    manifest = ar.json("manifest.json")
    _expect(isinstance(manifest, dict) and manifest.get("format") == FORMAT_ID, "not a PySheet workbook")
    version = manifest.get("format_version")
    _expect(isinstance(version, int), "missing format version")
    if version > FORMAT_VERSION:
        raise WorkbookFileError("this workbook was saved by a newer PySheet (format %d > %d)" % (version, FORMAT_VERSION))
    wbinfo = ar.json("workbook.json")
    settings = ar.json("settings/workbook.json") if ar.has("settings/workbook.json") else {}
    cache = ar.json("cache/results.json") if ar.has("cache/results.json") else {"cells": [], "spills": [], "blobs": 0}
    sheets_json = {}
    for s in wbinfo.get("sheets", []):
        sid = _check_id(s.get("id"), "sheet")
        sheets_json[sid] = ar.json("sheets/%s.json" % sid)
    tree = {"manifest": manifest, "workbook": wbinfo, "settings": settings, "cache": cache, "sheets": sheets_json}
    tree = migrate(tree, version)

    wb = Workbook(_check_id(manifest.get("workbook_id"), "workbook"), empty=True)
    wb._muted += 1
    try:
        try:
            wb.styles = StyleTable.from_list(tree["workbook"].get("styles") or [{}])
        except (ValueError, KeyError, TypeError) as exc:
            raise WorkbookFileError("invalid style table: %s" % exc) from None
        nstyles = len(wb.styles)
        if isinstance(tree["settings"], dict):
            for k, v in tree["settings"].items():
                if k in DEFAULT_SETTINGS:
                    wb.settings[k] = v
        wb.global_code = ar.text("python/global.py") if ar.has("python/global.py") else ""
        for name in tree["workbook"].get("modules", []):
            validate_module_name(name)
            wb.modules[name] = ar.text("python/modules/%s.py" % name)

        for entry in tree["workbook"].get("sheets", []):
            sid = entry["id"]
            data = tree["sheets"][sid]
            _expect(isinstance(data, dict) and data.get("id") == sid, "sheet %s: id mismatch" % sid)
            sheet = Worksheet(sid, validate_sheet_name(str(entry.get("name", ""))))
            nblobs = _int(data.get("blobs", 0), "blob count")
            blobs = [ar.read("data/%s/%d.bin" % (sid, i)) for i in range(nblobs)]
            for rec in data.get("cells", []):
                _expect(isinstance(rec, dict), "sheet %s: invalid cell record" % sid)
                r = _int(rec.get("r"), "row", 0, 1_048_575)
                c = _int(rec.get("c"), "column", 0, 16_383)
                kind = CellType(rec.get("k", "value"))
                source = rec.get("s")
                _expect(source is None or isinstance(source, str), "invalid source")
                try:
                    value = decode_value(rec["v"], blobs) if "v" in rec else None
                except ValueDecodeError as exc:
                    raise WorkbookFileError("sheet %s cell (%d,%d): %s" % (sid, r, c, exc)) from None
                style_id = _int(rec.get("st", 0), "style id", 0, nstyles - 1)
                flags = rec.get("f")
                _expect(flags is None or isinstance(flags, dict), "invalid flags")
                if flags and "chart" in flags:
                    try:
                        flags = dict(flags)
                        flags["chart"] = normalize_chart(flags["chart"])
                    except ChartError as exc:
                        raise WorkbookFileError("sheet %s cell (%d,%d): invalid chart options: %s" % (sid, r, c, exc)) from None
                for name, check in (("textbox", normalize_textbox), ("comment", normalize_comment)):
                    if flags and name in flags:
                        try:
                            flags = dict(flags)
                            flags[name] = check(flags[name])
                        except ChartError as exc:
                            raise WorkbookFileError("sheet %s cell (%d,%d): invalid %s: %s" % (sid, r, c, name, exc)) from None
                if flags and "control" in flags:
                    try:
                        flags = dict(flags)
                        flags["control"] = normalize_control(flags["control"])
                    except ControlError as exc:
                        raise WorkbookFileError("sheet %s cell (%d,%d): invalid control: %s" % (sid, r, c, exc)) from None
                state = CalcState.PENDING if kind is CellType.FORMULA else CalcState.NONE
                sheet.cells[(r, c)] = Cell(kind, source, value, None, style_id, state, flags)
            try:
                sheet.cond_formats = normalize_rules(data.get("conditional_formats") or [])
            except RuleError as exc:
                raise WorkbookFileError("sheet %s: invalid conditional formatting: %s" % (sid, exc)) from None
            for m in data.get("merges", []):
                _expect(isinstance(m, list) and len(m) == 4, "invalid merge")
                region = tuple(_int(x, "merge bound", 0, 1_048_575) for x in m)
                _expect(region[0] <= region[2] and region[1] <= region[3], "invalid merge bounds")
                sheet.merges.append(region)
            sheet.col_widths = {_int(int(k), "column"): _int(v, "width", 2, 2000) for k, v in data.get("col_widths", {}).items()}
            sheet.row_heights = {_int(int(k), "row"): _int(v, "height", 2, 2000) for k, v in data.get("row_heights", {}).items()}
            backgrounds = data.get("backgrounds") or []
            _expect(isinstance(backgrounds, list) and len(backgrounds) <= MAX_BACKGROUNDS,
                    "sheet %s: invalid background pictures" % sid)
            for i, rec in enumerate(backgrounds):
                try:
                    image = decode_value(rec.get("v"), blobs) if isinstance(rec, dict) else None
                    sheet.backgrounds.append(bg_from_record(rec, image))
                except (ValueDecodeError, BackgroundError) as exc:
                    raise WorkbookFileError("sheet %s: background picture %d: %s" % (sid, i + 1, exc)) from None
            if ar.has("python/sheets/%s.py" % sid):
                sheet.code = ar.text("python/sheets/%s.py" % sid)
            wb.sheets.append(sheet)
        _expect(len(wb.sheets) > 0, "workbook has no sheets")
        _expect(len({s.name.lower() for s in wb.sheets}) == len(wb.sheets), "duplicate sheet names")

        # Cached results
        nblobs = _int(tree["cache"].get("blobs", 0), "cache blob count")
        cblobs = [ar.read("cache/blobs/%d.bin" % i) for i in range(nblobs)]
        by_id = {s.id: s for s in wb.sheets}
        for rec in tree["cache"].get("cells", []):
            sheet = by_id.get(rec.get("sheet"))
            if sheet is None:
                continue
            cell = sheet.cells.get((rec.get("r"), rec.get("c")))
            if cell is None or cell.kind is not CellType.FORMULA:
                continue
            try:
                cell.value = decode_value(rec.get("v"), cblobs) if rec.get("v") is not None else None
            except ValueDecodeError:
                cell.value = None
            err = rec.get("e")
            cell.error = err if isinstance(err, dict) else None
            cell.state = CalcState.CACHED
        for rec in tree["cache"].get("spills", []):
            sheet = by_id.get(rec.get("sheet"))
            if sheet is None:
                continue
            anchor = tuple(rec.get("anchor", ()))
            region = tuple(rec.get("region", ()))
            if len(anchor) != 2 or len(region) != 4 or anchor not in sheet.cells:
                continue
            try:
                grid = decode_value(rec["values"], cblobs)
            except ValueDecodeError:
                continue
            sheet.set_spill(anchor, region, grid)
    finally:
        wb._muted -= 1
    return wb


def read_manifest(path: str) -> Dict[str, Any]:
    with zipfile.ZipFile(path, "r") as zf:
        return _Archive(zf).json("manifest.json")
