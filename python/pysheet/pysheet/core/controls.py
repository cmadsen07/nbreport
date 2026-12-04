"""Application-side helpers for cell controls (see :mod:`pysheet.kernel.controls`)."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from pysheet.kernel.addressing import AddressError
from pysheet.kernel.controls import (
    CONTROL_TYPES,
    ControlError,
    default_value,
    has_code,
    normalize_control,
    snap_slider,
)

from .cell import Cell

__all__ = ["CONTROL_TYPES", "ControlError", "default_value", "has_code", "normalize_control", "snap_slider",
           "control_of", "value_key", "control_value", "dropdown_options", "describe"]
from .workbook import Key, Workbook


def control_of(cell: Optional[Cell]) -> Optional[Dict[str, Any]]:
    if cell is None or not cell.flags:
        return None
    ctl = cell.flags.get("control")
    return ctl if isinstance(ctl, dict) else None


def value_key(wb: Workbook, key: Key, control: Dict[str, Any]) -> Optional[Key]:
    """Cell holding the control's value (its own cell or the linked cell)."""
    if control.get("type") == "button":
        return None
    link = control.get("link")
    if not link:
        return key
    try:
        return wb.key(link, key[0])
    except (KeyError, AddressError):
        return None


def control_value(wb: Workbook, key: Key, control: Dict[str, Any]) -> Any:
    vk = value_key(wb, key, control)
    if vk is None:
        return None
    try:
        sheet = wb.sheet(vk[0])
    except KeyError:
        return None
    return sheet.display_value(vk[1], vk[2])[1]


def dropdown_options(wb: Workbook, key: Key, control: Dict[str, Any]) -> List[Any]:
    if control.get("options_ref"):
        try:
            sheet, ref = wb.resolve(control["options_ref"], key[0])
        except (KeyError, AddressError):
            return []
        out = []
        for r in range(ref.r1, ref.r2 + 1):
            for c in range(ref.c1, ref.c2 + 1):
                has, v = sheet.display_value(r, c)
                if has and v is not None and v != "":
                    out.append(v)
                if len(out) >= 1000:
                    return out
        return out
    return list(control.get("options") or [])


def describe(control: Dict[str, Any]) -> str:
    t = control["type"]
    label = control.get("label") or ""
    return "%s%s" % (t.capitalize(), (" '%s'" % label) if label else "")
