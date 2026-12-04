"""Inline field syntax ``{=expr}`` / ``{=expr:format}``.

The expression ends at the first ``}`` outside brackets and string literals;
the format spec starts at the first ``:`` outside brackets and strings (the
same rule as f-strings, so ``lambda`` needs parentheses).
"""

from __future__ import annotations

from typing import Optional, Tuple

_OPEN = "([{"
_CLOSE = ")]}"


def scan_field(src: str, pos: int) -> Optional[Tuple[str, Optional[str], int]]:
    """Scan a field starting at ``src[pos:pos+2] == "{="``.

    Returns ``(expr, format, end)`` with *end* just after the closing brace,
    or None if there is no complete field (unbalanced, newline, empty).
    """
    if not src.startswith("{=", pos):
        return None
    i = pos + 2
    n = len(src)
    depth = 0
    colon = -1
    quote = None
    while i < n:
        c = src[i]
        if c == "\n":
            return None
        if quote:
            if c == "\\":
                i += 2
                continue
            if src.startswith(quote, i):
                i += len(quote)
                quote = None
                continue
            i += 1
            continue
        if c in "'\"":
            quote = c * 3 if src.startswith(c * 3, i) else c
            i += len(quote)
            continue
        if colon < 0:
            if c in _OPEN:
                depth += 1
            elif c in _CLOSE:
                if depth == 0:
                    if c != "}":
                        return None
                    break
                depth -= 1
            elif c == ":" and depth == 0 and not src.startswith(":=", i):
                colon = i
        elif c in "{}":
            if c == "}":
                break
            return None  # nested replacement fields in format specs are not supported
        i += 1
    else:
        return None
    if colon >= 0:
        expr, fmt = src[pos + 2:colon], src[colon + 1:i]
    else:
        expr, fmt = src[pos + 2:i], None
    if not expr.strip():
        return None
    return expr, fmt, i + 1


def format_field(expr: str, fmt: Optional[str]) -> str:
    """The Markdown of a field: {=expr} or {=expr:fmt}."""
    return "{=" + expr + (":" + fmt if fmt is not None else "") + "}"


def field_ok(expr: str, fmt: Optional[str]) -> bool:
    """True if the field can be written and read back unchanged."""
    text = format_field(expr, fmt)
    got = scan_field(text, 0)
    return got is not None and got == (expr, fmt, len(text))
