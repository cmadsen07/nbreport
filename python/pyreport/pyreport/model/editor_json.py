"""Document JSON <-> the editor's (TipTap) JSON.

The editor's schema is ours plus what TipTap needs: list items start with a
paragraph, figures always have a caption slot, containers are never empty,
and TipTap adds attributes of its own (cell spans, link targets, ...).
:func:`to_editor` adds what the editor needs, :func:`from_editor` removes it
and returns a normalised, valid document, so
``from_editor(to_editor(d)) == normalize(d)``.
"""

from __future__ import annotations

import copy
from typing import Any, Dict, List

from . import schema as S

Node = Dict[str, Any]

_CAPTIONED = ("figure", "gridFigure", "sheetFigure")
_CAPTIONED_TABLES = ("tableFigure", "measurementTable")


def editor_schema() -> Dict[str, Dict[str, Any]]:
    """Node type -> attribute defaults, sent to the editor so it keeps our attributes."""
    out = {}
    for name, spec in list(S.BLOCKS.items()) + list(S.INLINES.items()):
        if name != "text":
            out[name] = copy.deepcopy(spec)
    return out


# ----------------------------------------------------------------------- to the editor

def to_editor(d: Node) -> Node:
    d = S.normalize(d)
    out = _to(d)
    if not out.get("content"):
        out["content"] = [{"type": "paragraph"}]
    return out


def _to(n: Node) -> Node:
    t = n["type"]
    if t == "text":
        return copy.deepcopy(n)
    out: Node = {"type": t}
    if t in S.BLOCKS or t in S.INLINES:
        a = S.attrs_of(n)
        if a:
            out["attrs"] = a
    content = [_to(c) for c in n.get("content") or []]
    if t in ("listItem", "taskItem") and (not content or content[0]["type"] != "paragraph"):
        content = [{"type": "paragraph"}] + content
    elif t in _CAPTIONED and not content:
        content = [{"type": "caption"}]
    elif t in _CAPTIONED_TABLES and len(content) == 1:
        content.append({"type": "caption"})
    elif t in ("blockquote", "directive") and not content:
        content = [{"type": "paragraph"}]
    if content:
        out["content"] = content
    if n.get("marks"):
        # the editor has no highlight mark (==text== comes from notebooks): leave it out rather than
        # have the editor refuse the whole document
        marks = [m for m in copy.deepcopy(n["marks"]) if m.get("type") != "highlight"]
        if marks:
            out["marks"] = marks
    return out


# ----------------------------------------------------------------------- from the editor

def from_editor(j: Node) -> Node:
    """The editor's JSON as a normalised, valid document (raises SchemaError)."""
    if not isinstance(j, dict) or j.get("type") != "doc":
        raise S.SchemaError("not an editor document")
    d = {"type": "doc", "content": [_from(c) for c in j.get("content") or []]}
    d = S.normalize(d)
    S.validate(d)
    return d


def _marks(marks: List[Node]) -> List[Node]:
    out = []
    for m in marks or []:
        kind = m.get("type")
        if kind not in S.MARKS:
            continue  # editor-only marks have no place in the document
        if kind == "link":
            a = m.get("attrs") or {}
            out.append({"type": "link", "attrs": {"href": a.get("href") or "", "title": a.get("title") or None}})
        else:
            out.append({"type": kind})
    return out


def _from(n: Node, parent: str = "") -> Node:
    t = n.get("type")
    if t == "text":
        out = {"type": "text", "text": n.get("text", "")}
        marks = _marks(n.get("marks"))
        if marks:
            out["marks"] = marks
        return out
    spec = S.BLOCKS.get(t, S.INLINES.get(t))
    if spec is None:
        raise S.SchemaError("the editor produced an unknown node %r" % t)
    out: Node = {"type": t}
    raw = n.get("attrs") or {}
    attrs = {}
    for k, default in spec.items():
        if k in raw:
            # TipTap writes null for attributes it has no value for (image alt, code language)
            if t == "image" and k == "width" and not isinstance(raw[k], str):
                continue  # TipTap's own image width (pixels, from resizing), not PyReport's "1cm" / "50%"
            attrs[k] = copy.deepcopy(default if raw[k] is None else raw[k])
    if attrs:
        out["attrs"] = attrs
    if t == "table":
        out["content"] = [_row(r, i) for i, r in enumerate(n.get("content") or [])]
        return out
    content = [_from(c, t) for c in n.get("content") or []]
    if content:
        out["content"] = content
    if n.get("marks") and t in S.INLINES:
        marks = _marks(n["marks"])
        if marks:
            out["marks"] = marks
    return out


def _row(row: Node, index: int) -> Node:
    """The first row holds header cells, the others plain cells; one paragraph per cell, no line breaks."""
    cells = []
    for cell in row.get("content") or []:
        kind = "tableHeader" if index == 0 else "tableCell"
        inlines: List[Node] = []
        for k, para in enumerate(cell.get("content") or []):
            if k:
                inlines.append({"type": "text", "text": " "})
            for c in para.get("content") or []:
                inlines.append({"type": "text", "text": " "} if c.get("type") == "hardBreak" else _from(c, "paragraph"))
        para = {"type": "paragraph"}
        if inlines:
            para["content"] = inlines
        align = (cell.get("attrs") or {}).get("align")
        cells.append({"type": kind, "attrs": {"align": align if align in S.ALIGNS else None}, "content": [para]})
    return {"type": "tableRow", "content": cells}
