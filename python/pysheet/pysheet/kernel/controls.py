"""Cell control specifications (shared by the application and the kernel).

A control lives in a cell (stored in the cell's ``flags["control"]``)::

    {"type": "button",   "label": "Import", "callback": "import_data"}
    {"type": "checkbox", "label": "Enable", "link": "B3", "code": "print(event.value)"}
    {"type": "dropdown", "options": ["LNA", "PA"], "link": None, "callback": None}
    {"type": "dropdown", "options_ref": "Lists!A1:A5"}
    {"type": "slider",   "min": 0, "max": 10, "step": 0.5, "link": "C1"}

* ``callback`` – name of a function in the sheet/global namespace or an
  embedded module (``"module.func"``); it is called with an ``event``
  argument when it accepts one.
* ``code``     – inline Python run as a script body with ``event`` defined.
* ``link``     – cell that holds the control's value (default: the control's
  own cell).  Not used by buttons.
"""

from __future__ import annotations

import math
import re
from typing import Any, Dict, Optional

from .addressing import AddressError, parse_ref

CONTROL_TYPES = ("button", "checkbox", "dropdown", "slider")
_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)*$")
MAX_OPTIONS = 1000


class ControlError(ValueError):
    pass


def _ref(value: Any, what: str, single: bool) -> Optional[str]:
    if value in (None, ""):
        return None
    if not isinstance(value, str):
        raise ControlError("%s must be a cell reference string" % what)
    try:
        r = parse_ref(value)
    except AddressError as exc:
        raise ControlError("%s: %s" % (what, exc)) from None
    if single and not r.is_single:
        raise ControlError("%s must be a single cell" % what)
    return value.strip()


def _number(value: Any, what: str) -> float:
    if isinstance(value, bool):
        raise ControlError("%s must be a number" % what)
    try:
        out = float(value)
    except (TypeError, ValueError):
        raise ControlError("%s must be a number" % what) from None
    if not math.isfinite(out):
        raise ControlError("%s must be finite" % what)
    return int(out) if out.is_integer() and isinstance(value, int) else out


def normalize_control(spec: Any) -> Dict[str, Any]:
    """Validate and clean a control specification (raises ControlError)."""
    if not isinstance(spec, dict):
        raise ControlError("control specification must be a dict")
    ctype = spec.get("type")
    if ctype not in CONTROL_TYPES:
        raise ControlError("control type must be one of %s" % ", ".join(CONTROL_TYPES))
    out: Dict[str, Any] = {"type": ctype}
    label = spec.get("label")
    if label is not None:
        if not isinstance(label, str):
            label = str(label)
        out["label"] = label[:200]
    callback = spec.get("callback")
    code = spec.get("code")
    if callback not in (None, ""):
        if not isinstance(callback, str) or not _NAME_RE.match(callback.strip()):
            raise ControlError("callback must be a function name such as 'import_data' or 'module.func'")
        out["callback"] = callback.strip()
    if code not in (None, ""):
        if not isinstance(code, str):
            raise ControlError("code must be a string")
        if "callback" in out:
            raise ControlError("use either a callback function or inline code, not both")
        out["code"] = code
    if ctype != "button":
        link = _ref(spec.get("link"), "link", single=True)
        if link:
            out["link"] = link
    if ctype == "dropdown":
        options = spec.get("options")
        options_ref = _ref(spec.get("options_ref"), "options_ref", single=False)
        if options is not None and options_ref:
            raise ControlError("use either an option list or an options range, not both")
        if options_ref:
            out["options_ref"] = options_ref
        else:
            if options is None:
                options = []
            if not isinstance(options, (list, tuple)):
                raise ControlError("options must be a list")
            if len(options) > MAX_OPTIONS:
                raise ControlError("too many options (max %d)" % MAX_OPTIONS)
            clean = []
            for o in options:
                if o is None or isinstance(o, (bool, int, float, str)):
                    clean.append(o)
                else:
                    raise ControlError("options must be numbers, strings or booleans")
            out["options"] = clean
    if ctype == "slider":
        lo = _number(spec.get("min", 0), "min")
        hi = _number(spec.get("max", 100), "max")
        step = _number(spec.get("step", 1), "step")
        if not lo < hi:
            raise ControlError("slider min must be less than max")
        if step <= 0:
            raise ControlError("slider step must be positive")
        out.update({"min": lo, "max": hi, "step": step})
    return out


def has_code(control: Optional[Dict[str, Any]]) -> bool:
    return bool(control) and bool(control.get("callback") or control.get("code"))


def snap_slider(control: Dict[str, Any], value: Any) -> Any:
    lo, hi, step = control["min"], control["max"], control["step"]
    try:
        v = float(value)
    except (TypeError, ValueError):
        v = lo
    if not math.isfinite(v):
        v = lo
    v = min(max(v, lo), hi)
    n = round((v - lo) / step)
    v = min(hi, lo + n * step)
    if all(float(x).is_integer() for x in (lo, step)):
        return int(round(v))
    decimals = max(0, -int(math.floor(math.log10(step)))) + 2 if step < 1 else 6
    return round(v, decimals)


def default_value(control: Dict[str, Any]) -> Any:
    t = control["type"]
    if t == "checkbox":
        return False
    if t == "slider":
        return snap_slider(control, control["min"])
    if t == "dropdown":
        opts = control.get("options") or []
        return opts[0] if opts else None
    return None
