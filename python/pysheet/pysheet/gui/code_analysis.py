"""Qt-free source analysis used by the code editor: folding regions,
outline (function navigation), defined names and traceback locations."""

from __future__ import annotations

import builtins
import keyword
import re
from typing import Dict, List, NamedTuple, Optional, Sequence, Tuple

_DEF_RE = re.compile(r"^(\s*)(async\s+def|def|class)\s+([A-Za-z_][A-Za-z0-9_]*)")
_ASSIGN_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\s*(?::[^=]*)?=(?!=)")
_IMPORT_RE = re.compile(r"^\s*(?:from\s+\S+\s+)?import\s+(.+)$")
_TB_RE = re.compile(r'File "<([^>]+)>", line (\d+)')

API_NAMES = ("cell", "cells", "sheet", "workbook", "spill", "progress")


def _indent(line: str) -> int:
    if not line.strip():
        return -1
    leading = line[: len(line) - len(line.lstrip(" \t"))]
    return len(leading.replace("\t", "    "))


def _code_part(line: str) -> str:
    """Line without a trailing comment (string-aware enough for folding)."""
    out = []
    quote = None
    i = 0
    while i < len(line):
        ch = line[i]
        if quote:
            if ch == "\\":
                out.append(line[i:i + 2])
                i += 2
                continue
            if ch == quote:
                quote = None
        elif ch in "'\"":
            quote = ch
        elif ch == "#":
            break
        out.append(ch)
        i += 1
    return "".join(out).rstrip()


def fold_regions(lines: Sequence[str]) -> Dict[int, int]:
    """Map header line -> last line of its indented body (0-based, inclusive).

    A header is a line ending with ':' followed by a more indented line.
    Trailing blank lines are not folded.
    """
    indents = [_indent(l) for l in lines]
    regions: Dict[int, int] = {}
    n = len(lines)
    for i, line in enumerate(lines):
        if indents[i] < 0 or not _code_part(line).endswith(":"):
            continue
        j = i + 1
        while j < n and indents[j] < 0:
            j += 1
        if j >= n or indents[j] <= indents[i]:
            continue
        end = j
        k = j
        while k < n and (indents[k] < 0 or indents[k] > indents[i]):
            if indents[k] >= 0:
                end = k
            k += 1
        regions[i] = end
    return regions


class OutlineItem(NamedTuple):
    line: int        # 0-based
    name: str        # qualified, e.g. "Probe.sweep"
    kind: str        # def | class
    depth: int


def outline(lines: Sequence[str]) -> List[OutlineItem]:
    items: List[OutlineItem] = []
    stack: List[Tuple[int, str]] = []  # (indent, name) of enclosing classes/defs
    for i, line in enumerate(lines):
        m = _DEF_RE.match(line)
        if not m:
            continue
        ind = len(m.group(1).replace("\t", "    "))
        while stack and stack[-1][0] >= ind:
            stack.pop()
        name = m.group(3)
        qual = ".".join([s[1] for s in stack] + [name])
        kind = "class" if m.group(2) == "class" else "def"
        items.append(OutlineItem(i, qual, kind, len(stack)))
        stack.append((ind, name))
    return items


def defined_names(text: str) -> List[str]:
    """Top-level-ish names defined in *text* (functions, classes, assignments, imports)."""
    names = set()
    for line in text.splitlines():
        m = _DEF_RE.match(line)
        if m:
            names.add(m.group(3))
            continue
        stripped = line.strip()
        m = _ASSIGN_RE.match(stripped)
        if m:
            names.add(m.group(1))
            continue
        m = _IMPORT_RE.match(line)
        if m:
            for part in m.group(1).split(","):
                part = part.strip().strip("()")
                if not part or part == "*":
                    continue
                alias = part.split(" as ")[-1].strip()
                names.add(alias.split(".")[0])
    return sorted(n for n in names if n.isidentifier())


def static_completions(prefix: str, extra_names: Sequence[str] = ()) -> List[Tuple[str, str]]:
    """Names from the code itself first, then the workbook API, keywords, builtins."""
    groups: List[List[Tuple[str, str]]] = [[], [], [], []]
    seen = set()

    def add(group: int, name: str, kind: str) -> None:
        if name.startswith(prefix) and name not in seen:
            seen.add(name)
            groups[group].append((name, kind))

    for n in extra_names:
        add(0, n, "variable")
    for n in API_NAMES:
        add(1, n, "function")
    for n in keyword.kwlist:
        add(2, n, "keyword")
    for n in dir(builtins):
        if not n.startswith("_"):
            add(3, n, "function" if callable(getattr(builtins, n)) else "variable")
    out: List[Tuple[str, str]] = []
    for g in groups:
        out.extend(sorted(g, key=lambda kv: kv[0].lower()))
    return out


class CodeLocation(NamedTuple):
    kind: str            # global | sheet | module | cell | script | console | other
    target: Optional[str]  # sheet name / module name / "Sheet!A1"
    line: int            # 1-based


def parse_location(filename: str, line: int) -> CodeLocation:
    """Interpret the pseudo file names the kernel uses for workbook code."""
    if filename == "global":
        return CodeLocation("global", None, line)
    if filename.startswith("sheet "):
        return CodeLocation("sheet", filename[6:], line)
    if filename.startswith("module:"):
        return CodeLocation("module", filename[7:], line)
    if filename.startswith("script "):
        return CodeLocation("script", filename[7:], line)
    if filename == "console":
        return CodeLocation("console", None, line)
    if "!" in filename:
        return CodeLocation("cell", filename, line)
    return CodeLocation("other", filename, line)


def find_location(text: str) -> Optional[CodeLocation]:
    """Last workbook-code location mentioned in a line of traceback text."""
    matches = list(_TB_RE.finditer(text))
    if not matches:
        return None
    m = matches[-1]
    return parse_location(m.group(1), int(m.group(2)))
