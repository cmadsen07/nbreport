"""Measurement tables: column roles, values with units, verdicts (SPEC §8).

A measurement table is a ``measurementTable`` block holding a table.  Its
``extra`` attributes say what each column is::

    roles="label unit min nom max measured result note"   one role per column ("-" for a free column)
    tested_by="..." date="..." equipment="..."           sign-off (protocol mode)

The ``result`` column is never typed: PASS when min <= measured <= max (each
bound optional), FAIL otherwise, empty while nothing is measured.  Measured
cells may hold fields (``{=expr}``); their last values count.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

from . import schema as S

ROLES = ("label", "unit", "min", "nom", "max", "measured", "result", "note", "-")
ROLE_NAMES = {"label": "Parameter", "unit": "Unit", "min": "Min", "nom": "Nominal", "max": "Max",
              "measured": "Measured", "result": "Result", "note": "Note", "-": "(free)"}
DEFAULT_ROLES = ["label", "unit", "min", "nom", "max", "measured", "result"]
SIGNOFF = (("tested_by", "Tested by"), ("date", "Date"), ("equipment", "Equipment"))
# header names that suggest a role (when a table has no roles yet, or a DataFrame is shown)
_GUESS = {"label": ("parameter", "name", "test", "item", "quantity"), "unit": ("unit", "units"),
          "min": ("min", "minimum", "lower", "low", "lsl"), "nom": ("nom", "nominal", "typ", "typical", "target"),
          "max": ("max", "maximum", "upper", "high", "usl"),
          "measured": ("measured", "value", "result value", "actual", "meas"),
          "result": ("result", "verdict", "pass/fail", "status"), "note": ("note", "notes", "comment", "remarks")}

from pyreport.kernel.data import parse_number  # noqa: E402,F401  (one implementation, kernel-safe)


def guess_roles(headers: List[str]) -> List[str]:
    """Guess each column's role in a measurement table from its header: min/lower/LSL -> min, max/upper/USL -> max,
    measured/value/actual -> measured, result/verdict -> result, unit, label ...; "-" for none. A role is used
    once; the first column becomes the label if nothing else is.
    """
    roles = []
    for h in headers:
        k = " ".join(str(h).lower().replace("(", " ").replace(")", " ").split())
        found = "-"
        for role, names in _GUESS.items():
            if k in names or k.split(" ")[0] in names:
                found = role
                break
        roles.append(found if found not in roles or found == "-" else "-")
    if "label" not in roles and roles and roles[0] == "-":
        roles[0] = "label"
    return roles


def roles_of(block: S.Node, ncols: int) -> List[str]:
    """Roles of a measurement table's columns (stored, else guessed from the header)."""
    a = S.attrs_of(block)
    stored = str((a.get("extra") or {}).get("roles") or "").split()
    if stored:
        roles = [r if r in ROLES else "-" for r in stored][:ncols]
        return roles + ["-"] * (ncols - len(roles))
    table = (block.get("content") or [{}])[0]
    return guess_roles(header_texts(table))[:ncols] + ["-"] * max(0, ncols - len(header_texts(table)))


def _cell_text(cell: S.Node, field_value) -> str:
    """The text of a table cell, with fields evaluated by *field_value* and inline math as its LaTeX."""
    para = (cell.get("content") or [{}])[0]
    out = []
    for n in para.get("content") or []:
        if n["type"] == "text":
            out.append(n["text"])
        elif n["type"] == "field":
            v = field_value(n)
            out.append(v if v is not None else "")
        elif n["type"] == "mathInline":
            out.append(S.attrs_of(n)["latex"])
    return "".join(out).strip()


def header_texts(table: S.Node) -> List[str]:
    """The texts of a table's first row (its header)."""
    rows = table.get("content") or []
    if not rows:
        return []
    return [_cell_text(c, lambda n: None) for c in rows[0].get("content") or []]


def table_values(block: S.Node, field_value=lambda n: None) -> Tuple[List[str], List[List[str]]]:
    """(header, body rows) as text; fields replaced by their values."""
    table = (block.get("content") or [{}])[0]
    rows = table.get("content") or []
    header = [_cell_text(c, field_value) for c in (rows[0].get("content") if rows else [])]
    body = [[_cell_text(c, field_value) for c in r.get("content") or []] for r in rows[1:]]
    return header, body


def verdict_of(row: Dict[str, str]) -> str:
    """"pass", "fail" or "" for one row given {role: text}."""
    measured = parse_number(row.get("measured"))
    if measured is None:
        return ""
    lo, hi = parse_number(row.get("min")), parse_number(row.get("max"))
    if lo is None and hi is None:
        return ""
    if lo is not None and measured < lo:
        return "fail"
    if hi is not None and measured > hi:
        return "fail"
    return "pass"


def evaluate(block: S.Node, field_value=lambda n: None) -> Dict[str, Any]:
    """Verdicts of a measurement table: {roles, rows: ["pass"|"fail"|""], passed, failed, total, verdict, summary}."""
    header, body = table_values(block, field_value)
    roles = roles_of(block, len(header))
    rows = []
    for r in body:
        named = {role: (r[k] if k < len(r) else "") for k, role in enumerate(roles) if role != "-"}
        rows.append(verdict_of(named))
    passed, failed = rows.count("pass"), rows.count("fail")
    checkable = sum(1 for r in body if any(roles[k] in ("min", "max") and k < len(r) and parse_number(r[k]) is not None
                                           for k in range(len(roles))))
    if failed:
        verdict = "fail"
    elif checkable and passed == checkable:
        verdict = "pass"
    else:
        verdict = "incomplete" if checkable else ""
    if checkable:
        summary = "%d of %d pass" % (passed, checkable) + (", %d fail" % failed if failed else "") + \
                  ("" if passed + failed == checkable else ", %d not measured" % (checkable - passed - failed))
    else:
        summary = ""
    return {"roles": roles, "rows": rows, "passed": passed, "failed": failed, "total": checkable,
            "verdict": verdict, "summary": summary}


def overall(results: List[Dict[str, Any]]) -> str:
    """The document's verdict over all measurement tables."""
    vs = [r["verdict"] for r in results if r["verdict"]]
    if not vs:
        return ""
    if "fail" in vs:
        return "FAIL"
    if all(v == "pass" for v in vs):
        return "PASS"
    return "INCOMPLETE"


def new_table(roles: List[str], rows: int) -> S.Node:
    """A measurement table block with the given column roles and empty rows."""
    head = [{"type": "tableHeader", "attrs": {"align": "right" if r in ("min", "nom", "max", "measured") else None},
             "content": [{"type": "paragraph", "content": [S.text(ROLE_NAMES[r] if r != "-" else "Column")]}]}
            for r in roles]
    body = [{"type": "tableRow", "content": [
        {"type": "tableCell", "attrs": {"align": "right" if r in ("min", "nom", "max", "measured") else None},
         "content": [{"type": "paragraph"}]} for r in roles]} for _ in range(max(1, rows))]
    return {"type": "measurementTable",
            "attrs": {"id": None, "mode": "record", "extra": {"roles": " ".join(roles)}},
            "content": [{"type": "table", "content": [{"type": "tableRow", "content": head}] + body},
                        {"type": "caption"}]}
