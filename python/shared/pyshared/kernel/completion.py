"""Code completion against the live session namespaces.

Runs on the worker's reader thread so completions stay responsive while a
long calculation occupies the main thread.  It therefore never *calls* user
code deliberately: attribute chains are resolved with
``inspect.getattr_static`` (no properties / ``__getattr__`` execution) and
namespaces are snapshotted before iteration.
"""

from __future__ import annotations

import builtins
import inspect
import keyword
import re
import types
from typing import Any, Dict, Iterable, List, Tuple

_TAIL = re.compile(r"([A-Za-z_][A-Za-z0-9_]*(?:\s*\.\s*[A-Za-z_][A-Za-z0-9_]*)*)\s*\.\s*([A-Za-z_0-9]*)$|([A-Za-z_][A-Za-z0-9_]*)$")
_MISSING = object()
MAX_ITEMS = 300


def _snapshot(ns: Any) -> Dict[str, Any]:
    for _ in range(5):
        try:
            return dict(dict.items(ns)) if isinstance(ns, dict) else {k: getattr(ns, k, None) for k in dir(ns)}
        except RuntimeError:  # changed size during iteration
            continue
    return {}


def kind_of(obj: Any) -> str:
    if isinstance(obj, types.ModuleType):
        return "module"
    if inspect.isclass(obj):
        return "class"
    if callable(obj):
        return "function"
    return "variable"


def _lookup(name: str, namespaces: List[Dict[str, Any]]) -> Any:
    for ns in namespaces:
        if name in ns:
            return ns[name]
    return getattr(builtins, name, _MISSING)


def _attribute_names(obj: Any) -> Iterable[str]:
    names = set()
    try:
        names.update(dir(type(obj)))
    except Exception:
        pass
    try:
        d = inspect.getattr_static(obj, "__dict__", None)
        if isinstance(d, dict):
            names.update(k for k in list(d.keys()) if isinstance(k, str))
    except Exception:
        pass
    if isinstance(obj, types.ModuleType) or inspect.isclass(obj):
        try:
            names.update(dir(obj))
        except Exception:
            pass
    return names


def complete(text: str, namespaces: List[Dict[str, Any]]) -> Tuple[str, List[Tuple[str, str]]]:
    """Return ``(prefix, [(name, kind), ...])`` for the code before the cursor."""
    namespaces = [_snapshot(ns) for ns in namespaces]
    m = _TAIL.search(text)
    if not m:
        return "", []
    if m.group(3) is not None and m.group(1) is None:
        prefix = m.group(3)
        before = text[: m.start(3)].rstrip()
        if before.endswith("."):
            return prefix, []  # e.g. "(x).attr": not resolvable statically
        items: Dict[str, str] = {}
        for ns in namespaces:
            for k, v in ns.items():
                if isinstance(k, str) and k.startswith(prefix) and not k.startswith("__"):
                    items.setdefault(k, kind_of(v))
        for k in dir(builtins):
            if k.startswith(prefix) and not k.startswith("_"):
                items.setdefault(k, kind_of(getattr(builtins, k)))
        for k in keyword.kwlist:
            if k.startswith(prefix):
                items.setdefault(k, "keyword")
        return prefix, _limit(items, prefix)
    chain = [p.strip() for p in m.group(1).split(".")]
    prefix = m.group(2) or ""
    obj = _lookup(chain[0], namespaces)
    for part in chain[1:]:
        if obj is _MISSING:
            break
        try:
            obj = inspect.getattr_static(obj, part)
        except AttributeError:
            obj = _MISSING
        if isinstance(obj, (staticmethod, classmethod)):
            obj = obj.__func__
        elif isinstance(obj, property):
            obj = _MISSING  # value unknown without running code
    if obj is _MISSING:
        return prefix, []
    items = {}
    for name in _attribute_names(obj):
        if not name.startswith(prefix):
            continue
        if name.startswith("_") and not prefix.startswith("_"):
            continue
        try:
            value = inspect.getattr_static(obj, name)
        except AttributeError:
            value = None
        if isinstance(value, property):
            kind = "property"
        elif isinstance(value, (staticmethod, classmethod)):
            kind = "function"
        else:
            kind = kind_of(value)
        items[name] = kind
    return prefix, _limit(items, prefix)


def _limit(items: Dict[str, str], prefix: str) -> List[Tuple[str, str]]:
    ordered = sorted(items.items(), key=lambda kv: (kv[0].startswith("_"), kv[0].lower()))
    return ordered[:MAX_ITEMS]
