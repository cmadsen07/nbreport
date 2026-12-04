"""The attribute syntax ``{#id .class key=value key="quoted value"}``.

Used after headings, code fence info strings, display equations, images and
directive names.  Parsing is strict: a brace group that is not entirely
valid attribute syntax is not an attribute block (it stays text).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

# Block ids: labels such as "fig:gain" or hidden ids such as "_b7f3a1".
ID_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_:.\-]{0,99}")
LABEL_PREFIXES = ("sec", "fig", "tbl", "eq", "code")
_KEY_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_\-]{0,63}")
_CLASS_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_\-]{0,63}")
_BARE_VALUE_RE = re.compile(r'[^\s"{}=]+')


def valid_id(value: str) -> bool:
    """True if *value* can be an id/label: letters, digits and _ : . - (ID_RE), not ending in . : or -."""
    return bool(value) and ID_RE.fullmatch(value) is not None and value[-1] not in ".:-"


def is_label(value: Optional[str]) -> bool:
    """A user-facing label (``fig:gain``) as opposed to a hidden id (``_b7f3``)."""
    return bool(value) and valid_id(value) and value.split(":", 1)[0] in LABEL_PREFIXES and ":" in value


@dataclass
class Attrs:
    """Parsed {#id .class key=value} attributes: the id (label), the classes and the key=value pairs."""
    id: Optional[str] = None
    classes: List[str] = field(default_factory=list)
    values: Dict[str, str] = field(default_factory=dict)

    def is_empty(self) -> bool:
        """True if there is no id, class or value."""
        return not (self.id or self.classes or self.values)


def parse_attrs(text: str) -> Optional[Attrs]:
    """Parse the inside of ``{...}`` (without the braces); None if it is not valid attribute syntax."""
    out = Attrs()
    i, n = 0, len(text)
    seen_any = False
    while True:
        while i < n and text[i] in " \t":
            i += 1
        if i >= n:
            break
        seen_any = True
        c = text[i]
        if c == "#":
            m = ID_RE.match(text, i + 1)
            if not m or out.id is not None or not valid_id(m.group(0)):
                return None
            out.id = m.group(0)
            i = m.end()
        elif c == ".":
            m = _CLASS_RE.match(text, i + 1)
            if not m:
                return None
            out.classes.append(m.group(0))
            i = m.end()
        else:
            m = _KEY_RE.match(text, i)
            if not m or m.end() >= n or text[m.end()] != "=":
                return None
            key = m.group(0)
            j = m.end() + 1
            if j < n and text[j] == '"':
                value, j = _quoted(text, j)
                if value is None:
                    return None
            else:
                vm = _BARE_VALUE_RE.match(text, j)
                if not vm:
                    return None
                value, j = vm.group(0), vm.end()
            if key in out.values:
                return None
            out.values[key] = value
            i = j
        if i < n and text[i] not in " \t":
            return None
    return out if seen_any else None


def _quoted(text: str, i: int) -> Tuple[Optional[str], int]:
    """Read a double-quoted value starting at text[i] == '"'; backslash escapes \\ and \"."""
    out = []
    i += 1
    while i < len(text):
        c = text[i]
        if c == "\\" and i + 1 < len(text) and text[i + 1] in '"\\':
            out.append(text[i + 1])
            i += 2
        elif c == '"':
            return "".join(out), i + 1
        else:
            out.append(c)
            i += 1
    return None, i


def format_value(value: str) -> str:
    """An attribute value for writing back: bare if it is safe (width=70%), else double-quoted with escapes."""
    if value and _BARE_VALUE_RE.fullmatch(value) and "\\" not in value:
        return value
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def format_attrs(id: Optional[str] = None, classes: Optional[List[str]] = None,
                 values: Optional[Dict[str, str]] = None) -> str:
    """``{#id .cls key=value}``; empty string when there is nothing to write."""
    parts = []
    if id:
        parts.append("#" + id)
    for c in classes or []:
        parts.append("." + c)
    for k, v in (values or {}).items():
        if v is None:
            continue
        parts.append("%s=%s" % (k, format_value(str(v))))
    return "{" + " ".join(parts) + "}" if parts else ""


_TRAILING_RE = re.compile(r"(?:^|(?<=[ \t]))\{([^{}\n]*)\}[ \t]*$")


def split_trailing_attrs(text: str) -> Tuple[str, Optional[Attrs]]:
    """Split ``"Title {#sec:x}"`` into ``("Title", Attrs)``.

    The brace group must be preceded by whitespace (or be the whole text) and
    not be escaped; otherwise the text is returned unchanged.
    """
    m = _TRAILING_RE.search(text)
    if not m:
        return text, None
    start = m.start()
    # an odd number of backslashes before "{" escapes it
    k, slashes = start - 1, 0
    while k >= 0 and text[k] == "\\":
        slashes += 1
        k -= 1
    if slashes % 2:
        return text, None
    attrs = parse_attrs(m.group(1))
    if attrs is None:
        return text, None
    return text[:start].rstrip(" \t"), attrs
