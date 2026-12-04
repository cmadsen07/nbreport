"""Conditional formatting rules.

A rule formats the cells of a range when its Python code says so::

    {"id": "cf1a2b", "range": "B2:B20", "code": "value > 3",
     "style": {"background": "#f4c7c3", "color": "#a50e0e"}, "stop": False, "blanks": False}

The code runs in the workbook's Python session (it is executable content:
the workbook must be trusted) with these names:

``value``    the cell's value (``None`` for blank cells, which are skipped
             unless ``blanks`` is true)
``row``, ``col``  1-based position; ``address`` e.g. ``"B2"``
``error``    True if the cell is a formula with an error

plus everything a formula can use (``cell()``, definitions, ``np`` if
imported...).  The last expression decides: a true value applies the rule's
style; a dict applies that style itself (computed colours, e.g. a colour
scale); false / ``None`` leaves the cell alone.  Rules cannot change the
workbook.

Rules are listed in priority order: for each property the first matching
rule wins; ``stop`` stops later rules for cells where this rule matched.
The computed formatting is display-only (never saved); exports use what is
currently shown.
"""

from __future__ import annotations

import re
import uuid
from typing import Any, Dict, List, Optional, Tuple

from pysheet.kernel.addressing import AddressError, parse_ref

from . import events as ev
from .commands import Command
from .styles import Style

STYLE_PROPS = ("background", "color", "bold", "italic", "underline", "number_format")
MAX_RULES = 200
MAX_CODE = 20000
MAX_CELLS = 200_000  # per rule

_COLOR = re.compile(r"#[0-9a-fA-F]{6}")


class RuleError(ValueError):
    pass


def clean_style(style: Any, strict: bool = True) -> Dict[str, Any]:
    """Validate a conditional style (also used for dicts returned by rules)."""
    if not isinstance(style, dict):
        raise RuleError("a style must be a dict")
    out: Dict[str, Any] = {}
    for key, value in style.items():
        if key not in STYLE_PROPS:
            if strict:
                raise RuleError("unknown style property %r (allowed: %s)" % (key, ", ".join(STYLE_PROPS)))
            continue
        if value is None:
            continue
        if key in ("background", "color"):
            if not (isinstance(value, str) and _COLOR.fullmatch(value)):
                raise RuleError("%s must be a colour like '#ff0000', not %r" % (key, value))
            value = value.lower()
        elif key in ("bold", "italic", "underline"):
            value = bool(value)
        elif key == "number_format":
            if not isinstance(value, str) or len(value) > 100:
                raise RuleError("number_format must be a short string")
        out[key] = value
    return out


def check_range(text: str) -> str:
    """A rule range on its own sheet, e.g. 'B2:B20' or 'C5'."""
    if not isinstance(text, str) or not text.strip():
        raise RuleError("the rule needs a range, e.g. B2:B20")
    text = text.strip().replace("$", "").upper()
    if "!" in text:
        raise RuleError("a rule applies to its own sheet; leave out the sheet name")
    try:
        ref = parse_ref(text)
    except AddressError as exc:
        raise RuleError(str(exc)) from None
    if (ref.r2 - ref.r1 + 1) * (ref.c2 - ref.c1 + 1) > MAX_CELLS:
        raise RuleError("the range is too large (max. %d cells per rule)" % MAX_CELLS)
    return text


def normalize_rule(rule: Any) -> Dict[str, Any]:
    if not isinstance(rule, dict):
        raise RuleError("a rule must be a dict")
    code = rule.get("code")
    if not isinstance(code, str) or not code.strip():
        raise RuleError("the rule needs a condition, e.g. value > 3")
    if len(code) > MAX_CODE:
        raise RuleError("the rule's code is too long")
    rid = rule.get("id")
    if not (isinstance(rid, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,40}", rid)):
        rid = "cf" + uuid.uuid4().hex[:10]
    out = {"id": rid, "range": check_range(rule.get("range")), "code": code,
           "style": clean_style(rule.get("style") or {}), "stop": bool(rule.get("stop")),
           "blanks": bool(rule.get("blanks"))}
    if isinstance(rule.get("name"), str) and rule["name"].strip():
        out["name"] = rule["name"].strip()[:100]
    return out


def normalize_rules(rules: Any) -> List[Dict[str, Any]]:
    if rules is None:
        return []
    if not isinstance(rules, list):
        raise RuleError("conditional formats must be a list")
    if len(rules) > MAX_RULES:
        raise RuleError("too many conditional formatting rules on one sheet (max. %d)" % MAX_RULES)
    out = [normalize_rule(r) for r in rules]
    ids = [r["id"] for r in out]
    if len(set(ids)) != len(ids):
        raise RuleError("duplicate rule ids")
    return out


def describe(rule: Dict[str, Any]) -> str:
    code = " ".join(rule["code"].split())
    return rule.get("name") or (code if len(code) <= 60 else code[:57] + "…")


class SetConditionalFormats(Command):
    """Replace a sheet's rule list (add, edit, delete, reorder are all this)."""

    def __init__(self, sheet_id: str, rules: List[Dict[str, Any]], label: str = "Conditional formatting"):
        self.label = label
        self.sheet_id = sheet_id
        self.new = normalize_rules(rules)
        self.old: Optional[List[Dict[str, Any]]] = None

    def do(self, wb) -> None:
        sheet = wb.sheet(self.sheet_id)
        if self.old is None:
            self.old = [dict(r) for r in sheet.cond_formats]
        sheet.cond_formats = [dict(r) for r in self.new]
        wb.emit(ev.CondFormatsChanged(self.sheet_id))

    def undo(self, wb) -> None:
        wb.sheet(self.sheet_id).cond_formats = [dict(r) for r in self.old or []]
        wb.emit(ev.CondFormatsChanged(self.sheet_id))


# ------------------------------------------------------------ display
_DERIVED: Dict[Tuple[int, tuple], Style] = {}


def effective_style(wb, sheet_id: str, r: int, c: int, base: Optional[Style] = None,
                    base_id: Optional[int] = None) -> Style:
    """The cell's style with the currently computed conditional formatting."""
    sheet = wb.sheet(sheet_id)
    if base is None:
        cell = sheet.cells.get((r, c))
        base_id = cell.style_id if cell is not None else 0
        base = wb.styles.get(base_id)
    extra = sheet.cf_styles.get((r, c)) if sheet.cf_styles else None
    if not extra:
        return base
    key = (base_id if base_id is not None else id(base), tuple(sorted(extra.items())))
    hit = _DERIVED.get(key)
    if hit is None or base_id is None:
        from dataclasses import replace

        hit = replace(base, **extra)
        if base_id is not None:
            if len(_DERIVED) > 5000:
                _DERIVED.clear()
            _DERIVED[key] = hit
    return hit


# --------------------------------------------------- structural edits
def rewrite_rules(rules: List[Dict[str, Any]], transform, sheet_name: str) -> Tuple[List[Dict[str, Any]], int]:
    """Apply a reference transform (see core.refs) to rule ranges and code.
    Rules whose whole range was deleted are dropped."""
    from .refs import REF_ERROR, RefLiteral, parse_ref_text, rewrite_source

    out = []
    changed = 0
    for rule in rules:
        rule = dict(rule)
        try:
            ref = parse_ref_text(rule["range"])
        except AddressError:
            out.append(rule)
            continue
        new = transform(RefLiteral(0, 0, '"', rule["range"], ref))
        if new == REF_ERROR:
            changed += 1
            continue  # its cells are gone
        if new is not None and new != rule["range"] and "!" not in new:
            # (moved to another sheet: the rule stays where it is)
            rule["range"] = new
            changed += 1
        rule["code"], n = rewrite_source(rule["code"], transform)
        changed += n
        out.append(rule)
    return out, changed
