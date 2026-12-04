"""Importing delimited text files into a workbook (one undoable step)."""

from __future__ import annotations

import os
from typing import Any, Dict, List, Optional, Tuple

from pyshared.kernel.csvio import CsvError, load_table

from . import commands as C
from .cell import CellContent, CellType
from .workbook import Workbook, new_id
from .worksheet import Worksheet

__all__ = ["CsvError", "import_rows", "import_file", "MAX_IMPORT_CELLS"]

MAX_IMPORT_CELLS = 5_000_000


def _sheet_name_for(wb: Workbook, path: str) -> str:
    base = os.path.splitext(os.path.basename(path))[0] or "Import"
    base = "".join(ch for ch in base if ch not in "[]:*?/\\").strip()[:80] or "Import"
    name = base
    i = 2
    while wb.has_sheet_name(name):
        name = "%s (%d)" % (base, i)
        i += 1
    return name


def import_rows(wb: Workbook, rows: List[List[Any]], destination: Dict[str, Any], label: str = "Import") -> Tuple[C.Command, str]:
    """Build the command that writes *rows*.

    destination: {"new_sheet": "name"} or {"sheet_id": id, "row": r, "col": c}
    Returns (command, sheet id).
    """
    cells = sum(len(r) for r in rows)
    if cells > MAX_IMPORT_CELLS:
        raise CsvError("too much data: %d cells (limit %d). Keep large data as a DataFrame in Python instead "
                       "(pandas.read_csv in a formula)." % (cells, MAX_IMPORT_CELLS))
    cmds: List[C.Command] = []
    if destination.get("new_sheet"):
        sheet = Worksheet(new_id("s"), destination["new_sheet"])
        cmds.append(C.AddSheet(sheet))
        sid, r0, c0 = sheet.id, 0, 0
    else:
        sid, r0, c0 = destination["sheet_id"], int(destination.get("row", 0)), int(destination.get("col", 0))
    changes = []
    for i, row in enumerate(rows):
        for j, v in enumerate(row):
            if v is None and not destination.get("overwrite_blanks", True):
                continue
            changes.append(((sid, r0 + i, c0 + j), CellContent(CellType.VALUE, None, v)))
    cmds.append(C.SetContents(changes, label))
    return (cmds[0] if len(cmds) == 1 else C.Macro(label, cmds)), sid


def import_file(wb: Workbook, path: str, options: Optional[Dict[str, Any]] = None,
                destination: Optional[Dict[str, Any]] = None) -> Tuple[C.Command, str, Dict[str, Any], Tuple[int, int]]:
    rows, eff = load_table(path, options)
    dest = dict(destination or {})
    if not dest:
        dest = {"new_sheet": _sheet_name_for(wb, path)}
    elif dest.get("new_sheet") is True:
        dest["new_sheet"] = _sheet_name_for(wb, path)
    cmd, sid = import_rows(wb, rows, dest, "Import %s" % os.path.basename(path))
    return cmd, sid, eff, (len(rows), max((len(r) for r in rows), default=0))
