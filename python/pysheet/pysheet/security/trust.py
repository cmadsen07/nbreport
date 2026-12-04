"""Trusted-workbook store.

A workbook is trusted when the SHA-256 fingerprint of its *executable
content* (global/sheet/module code and every formula/script source) matches
a fingerprint the user has trusted.  Any change to executable content made
outside this application therefore requires trust again; edits made by the
user in a trusted session are re-trusted automatically on save.

Trust is **not a sandbox**: trusted code runs with the user's OS permissions.
The store itself is :mod:`pyshared.security.trust`.
"""

from __future__ import annotations

import os
from typing import Optional

from pyshared.security import trust as _trust
from pyshared.security.trust import fingerprint  # noqa: F401  (workbooks are Trustable)

from pysheet.core.workbook import Workbook


class TrustStore(_trust.TrustStore):
    """PySheet's trust store (``<user data>/trust.json``)."""

    def __init__(self, path: Optional[str] = None):
        if path is None:
            from pysheet.app.paths import user_data_dir

            path = os.path.join(user_data_dir(), "trust.json")
        super().__init__(path, id_key="workbook_id")


def summarize(wb: Workbook) -> dict:
    """What would run if the workbook were trusted (for the trust prompt)."""
    from pysheet.core.cell import CellType

    out = {"global_lines": len([l for l in wb.global_code.splitlines() if l.strip()]),
           "modules": list(wb.modules.keys()), "sheet_code": [], "formulas": 0, "scripts": 0, "callbacks": 0,
           "imports": set(), "samples": []}
    import re

    def scan(src):
        for m in re.finditer(r"^\s*(?:from\s+([\w.]+)\s+import|import\s+([\w., ]+))", src or "", re.M):
            for name in (m.group(1) or m.group(2) or "").split(","):
                name = name.strip().split(" ")[0].split(".")[0]
                if name:
                    out["imports"].add(name)

    scan(wb.global_code)
    if wb.global_code.strip():
        out["samples"].append(("Global code", wb.global_code))
    for name, src in wb.modules.items():
        scan(src)
        out["samples"].append(("Module " + name, src))
    for sheet in wb.sheets:
        if sheet.code.strip():
            out["sheet_code"].append(sheet.name)
            scan(sheet.code)
            out["samples"].append(("Sheet code " + sheet.name, sheet.code))
        for (r, c), cell in sheet.cells.items():
            if cell.kind is CellType.FORMULA:
                out["formulas"] += 1
                scan(cell.source)
            elif cell.kind is CellType.SCRIPT:
                out["scripts"] += 1
                scan(cell.source)
                out["samples"].append(("Script %s" % sheet.name, cell.source or ""))
            ctl = cell.flags.get("control") if cell.flags else None
            if isinstance(ctl, dict) and (ctl.get("callback") or ctl.get("code")):
                out["callbacks"] += 1
                if ctl.get("code"):
                    scan(ctl["code"])
                    out["samples"].append(("Control callback %s" % sheet.name, ctl["code"]))
    out["imports"] = sorted(out["imports"])
    return out
