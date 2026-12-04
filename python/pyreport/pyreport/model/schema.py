"""Node and mark types of a PyReport document (ProseMirror-style JSON).

A document is ``{"type": "doc", "content": [block, ...]}``.  Every node is a
dict with ``type`` and, where relevant, ``attrs``, ``content``, ``marks`` and
(text nodes only) ``text``.  The names follow TipTap's where TipTap has the
node, so the editor (M2) can use the JSON as is.

:func:`normalize` maps any valid document to the one Markdown represents,
e.g. adjacent text with the same marks is merged, empty paragraphs are
dropped and whitespace at the edges of emphasis moves outside it.  The
round-trip guarantee is ``parse(serialize(d)) == normalize(d)``.
"""

from __future__ import annotations

import copy
import re
from typing import Any, Dict, Iterable, List, Optional

from markdown_it.common.normalize_url import normalizeLink

from .attrs import valid_id

_BAD_PROTO = re.compile(r"^(vbscript|javascript|data):", re.I)
_GOOD_DATA = re.compile(r"^data:image/(gif|png|jpeg|webp);", re.I)


def link_ok(url: str) -> bool:
    """Link and image targets the parser accepts (scripts and non-image data: URLs are refused)."""
    url = url.strip()
    return bool(_GOOD_DATA.match(url)) if _BAD_PROTO.match(url) else True


def normalize_url(url: str) -> str:
    """The form Markdown parsing produces (percent-encoded, punycode host names)."""
    return normalizeLink(url)

Node = Dict[str, Any]

SHOW_VALUES = ("code+output", "output", "code", "none")  # show=None (not set): the template profile decides
SHEET_AS = ("table", "image")
MEASUREMENT_MODES = ("record", "protocol")
CROSSREF_FORMS = ("default", "page", "number")
ALIGNS = (None, "left", "center", "right")

# mark types, in canonical order (outermost first)
MARKS = ("bold", "italic", "underline", "strike", "highlight", "link", "code")  # links inside emphasis: Markdown forbids brackets inside link text
EMPHASIS = ("bold", "italic", "underline", "strike", "highlight")
_MARK_RANK = {m: i for i, m in enumerate(MARKS)}

# attrs: name -> default.  Attributes not listed are invalid.
BLOCKS: Dict[str, Dict[str, Any]] = {
    "paragraph": {},
    "heading": {"level": 1, "id": None},
    "blockquote": {},
    "bulletList": {"tight": True},
    "orderedList": {"start": 1, "tight": True},
    "taskList": {"tight": True},
    "listItem": {},
    "taskItem": {"checked": False},
    "horizontalRule": {},
    "codeBlock": {"id": None, "language": "", "show": None, "caption": None, "extra": {}},
    "table": {},
    "tableRow": {},
    "tableHeader": {"align": None},
    "tableCell": {"align": None},
    "tableFigure": {"id": None},
    "caption": {},
    "mathBlock": {"id": None, "latex": ""},
    "figure": {"id": None, "src": "", "alt": "", "width": None},
    "gridFigure": {"id": None, "cols": 2, "images": []},
    "sheetFigure": {"id": None, "src": "", "range": None, "as": "table", "extra": {}},
    "measurementTable": {"id": None, "mode": "record", "extra": {}},
    "toc": {},
    "bibliography": {},
    "pageBreak": {},
    "directive": {"name": "", "id": None, "classes": [], "values": {}},
}
INLINES: Dict[str, Dict[str, Any]] = {
    "text": {},
    "hardBreak": {},
    "image": {"src": "", "alt": "", "title": None, "width": None},
    "mathInline": {"latex": ""},
    "citation": {"items": [], "inText": False},
    "crossRef": {"target": "", "form": "default"},
    "field": {"expr": "", "format": None},
}
MARK_ATTRS: Dict[str, Dict[str, Any]] = {m: {} for m in MARKS}
MARK_ATTRS["link"] = {"href": "", "title": None}

INLINE_PARENTS = ("paragraph", "heading", "caption")
# blocks whose content is block nodes
CONTAINERS = ("blockquote", "listItem", "taskItem", "directive")
# blocks with an id used by the numbering and by stored outputs
ID_BLOCKS = ("heading", "codeBlock", "tableFigure", "mathBlock", "figure", "gridFigure", "sheetFigure",
             "measurementTable", "directive")
# blocks that always get an id (hidden if not labelled) because data outside the
# document text is stored under it: code outputs, sheet renders, measurement records
DATA_BLOCKS = ("codeBlock", "sheetFigure", "measurementTable")


class SchemaError(ValueError):
    """A document (or node) doesn't follow the schema: unknown node type or attribute, bad id, wrong nesting."""
    pass


def inline_math_ok(latex: str) -> bool:
    """Inline math that ``$...$`` can hold: one line, no edge spaces, ``$`` escaped, no trailing backslash."""
    if not latex or latex != latex.strip() or "\n" in latex:
        return False
    i = 0
    while i < len(latex):
        if latex[i] == "\\":
            if i + 1 >= len(latex):
                return False
            i += 2
            continue
        if latex[i] == "$":
            return False
        i += 1
    return True


# ----------------------------------------------------------------------- helpers

def text(value: str, marks: Optional[List[Node]] = None) -> Node:
    """A text node, with marks (bold, italic, code, link, highlight ...) if given."""
    node: Node = {"type": "text", "text": value}
    if marks:
        node["marks"] = marks
    return node


def mark(kind: str, **attrs: Any) -> Node:
    """A mark ({"type": "bold"} or {"type": "link", "attrs": {...}})."""
    m: Node = {"type": kind}
    if attrs:
        m["attrs"] = attrs
    return m


def node(kind: str, content: Optional[List[Node]] = None, **attrs: Any) -> Node:
    """A block or inline node of type *kind* with its default attributes (from BLOCKS/INLINES) updated by *attrs*;
    SchemaError for an unknown type or attribute.
    """
    spec = BLOCKS.get(kind, INLINES.get(kind))
    if spec is None:
        raise SchemaError("unknown node type %r" % kind)
    n: Node = {"type": kind}
    full = {k: copy.deepcopy(v) for k, v in spec.items()}
    for k, v in attrs.items():
        if k not in spec:
            raise SchemaError("%s has no attribute %r" % (kind, k))
        full[k] = v
    if full:
        n["attrs"] = full
    if content is not None:
        n["content"] = content
    return n


def doc(content: List[Node]) -> Node:
    """A document node holding *content* (the top-level blocks)."""
    return {"type": "doc", "content": content}


def attrs_of(n: Node) -> Dict[str, Any]:
    """A node's attributes with the schema defaults filled in."""
    spec = BLOCKS.get(n["type"], INLINES.get(n["type"], {}))
    out = {k: copy.deepcopy(v) for k, v in spec.items()}
    out.update(n.get("attrs") or {})
    return out


def walk(n: Node) -> Iterable[Node]:
    """The node and all nodes inside it, depth first (e.g. to find every citation or picture)."""
    yield n
    for c in n.get("content") or []:
        yield from walk(c)


# ----------------------------------------------------------------------- validation

def validate(d: Node) -> None:
    """Raise :class:`SchemaError` if *d* is not a valid document."""
    if not isinstance(d, dict) or d.get("type") != "doc":
        raise SchemaError("not a document")
    _check_keys(d, ("type", "content"))
    for b in d.get("content") or []:
        _block(b, "doc")


def _check_keys(n: Node, allowed) -> None:
    """SchemaError if a node has keys other than *allowed*."""
    extra = set(n) - set(allowed)
    if extra:
        raise SchemaError("%s: unexpected keys %s" % (n.get("type"), sorted(extra)))


def _check_attrs(n: Node, spec: Dict[str, Any]) -> Dict[str, Any]:
    """Check a node's attributes against its schema entry (no unknown ones, a valid id) and return them with
    defaults filled in.
    """
    a = n.get("attrs") or {}
    if not isinstance(a, dict):
        raise SchemaError("%s: attrs must be an object" % n["type"])
    unknown = set(a) - set(spec)
    if unknown:
        raise SchemaError("%s: unknown attributes %s" % (n["type"], sorted(unknown)))
    full = dict(spec)
    full.update(a)
    if "id" in full and full["id"] is not None and not (isinstance(full["id"], str) and valid_id(full["id"])):
        raise SchemaError("%s: invalid id %r" % (n["type"], full["id"]))
    return full


def _str(v: Any, what: str, allow_none: bool = False) -> None:
    """SchemaError unless *v* is text (or None when allowed)."""
    if v is None and allow_none:
        return
    if not isinstance(v, str):
        raise SchemaError("%s must be text" % what)


def _block(n: Node, parent: str) -> None:
    """Validate one block node and, recursively, what it contains: headings 1-6, the right children for lists,
    tables, directives, figures, code blocks, math ...; *parent* is used in the error message.
    """
    if not isinstance(n, dict) or n.get("type") not in BLOCKS:
        raise SchemaError("unknown block %r in %s" % (n.get("type") if isinstance(n, dict) else n, parent))
    t = n["type"]
    _check_keys(n, ("type", "attrs", "content"))
    a = _check_attrs(n, BLOCKS[t])
    content = n.get("content") or []
    if not isinstance(content, list):
        raise SchemaError("%s: content must be a list" % t)
    if t in INLINE_PARENTS:
        if t == "heading" and not (isinstance(a["level"], int) and 1 <= a["level"] <= 6):
            raise SchemaError("heading level must be 1-6")
        _inlines(content, t)
    elif t in CONTAINERS:
        if t == "directive":
            _str(a["name"], "directive name")
            if not a["name"]:
                raise SchemaError("directive needs a name")
        if t == "taskItem" and not isinstance(a["checked"], bool):
            raise SchemaError("taskItem.checked must be true or false")
        for c in content:
            _block(c, t)
    elif t in ("bulletList", "orderedList", "taskList"):
        item = "taskItem" if t == "taskList" else "listItem"
        if not content:
            raise SchemaError("%s needs items" % t)
        for c in content:
            if c.get("type") != item:
                raise SchemaError("%s may only contain %s" % (t, item))
            _block(c, t)
        if t == "orderedList" and not (isinstance(a["start"], int) and 0 <= a["start"] <= 999_999_999):
            raise SchemaError("orderedList.start must be 0-999999999")
    elif t == "table":
        if not content:
            raise SchemaError("table needs rows")
        width = None
        for i, row in enumerate(content):
            if row.get("type") != "tableRow":
                raise SchemaError("table may only contain tableRow")
            _check_keys(row, ("type", "attrs", "content"))
            cells = row.get("content") or []
            if not cells:
                raise SchemaError("tableRow needs cells")
            want = "tableHeader" if i == 0 else "tableCell"
            for cell in cells:
                if cell.get("type") != want:
                    raise SchemaError("row %d must contain %s cells" % (i, want))
                _check_keys(cell, ("type", "attrs", "content"))
                ca = _check_attrs(cell, BLOCKS[want])
                if ca["align"] not in ALIGNS:
                    raise SchemaError("invalid cell alignment %r" % ca["align"])
                paras = cell.get("content") or []
                if len(paras) != 1 or paras[0].get("type") != "paragraph":
                    raise SchemaError("a table cell holds exactly one paragraph")
                _check_keys(paras[0], ("type", "attrs", "content"))
                _inlines(paras[0].get("content") or [], "tableCell")
            width = width or len(cells)
            if len(cells) != width:
                raise SchemaError("all table rows need the same number of cells")
    elif t in ("tableFigure", "measurementTable"):
        if not content or content[0].get("type") != "table" or len(content) > 2:
            raise SchemaError("%s holds a table and an optional caption" % t)
        _block(content[0], t)
        if len(content) == 2:
            if content[1].get("type") != "caption":
                raise SchemaError("%s: second child must be a caption" % t)
            _block(content[1], t)
        if t == "measurementTable":
            if a["mode"] not in MEASUREMENT_MODES:
                raise SchemaError("measurementTable.mode must be one of %s" % (MEASUREMENT_MODES,))
            _extra(a["extra"], t)
    elif t in ("figure", "gridFigure", "sheetFigure"):
        if len(content) > 1 or (content and content[0].get("type") != "caption"):
            raise SchemaError("%s holds only an optional caption" % t)
        for c in content:
            _block(c, t)
        if t == "figure":
            _str(a["src"], "figure.src")
            _str(a["alt"], "figure.alt")
            _str(a["width"], "figure.width", True)
            if not a["src"]:
                raise SchemaError("figure needs a src")
        elif t == "gridFigure":
            if not (isinstance(a["cols"], int) and 1 <= a["cols"] <= 6):
                raise SchemaError("gridFigure.cols must be 1-6")
            imgs = a["images"]
            if not isinstance(imgs, list) or not imgs:
                raise SchemaError("gridFigure needs images")
            for im in imgs:
                if not isinstance(im, dict) or set(im) - {"src", "caption"} or not im.get("src"):
                    raise SchemaError("gridFigure images are {src, caption}")
                _str(im["src"], "image src")
                _str(im.get("caption", ""), "image caption")
        else:
            _str(a["src"], "sheetFigure.src")
            _str(a["range"], "sheetFigure.range", True)
            if a["as"] not in SHEET_AS:
                raise SchemaError("sheetFigure.as must be table or image")
            if not a["src"]:
                raise SchemaError("sheetFigure needs a src")
            _extra(a["extra"], t)
    elif t == "codeBlock":
        _str(a["language"], "codeBlock.language")
        if not re.fullmatch(r"[A-Za-z0-9_+#.\-]*", a["language"]):
            raise SchemaError("codeBlock.language may only hold letters, digits and _+#.-")
        if a["show"] is not None and a["show"] not in SHOW_VALUES:
            raise SchemaError("codeBlock.show must be one of %s" % (SHOW_VALUES,))
        _str(a["caption"], "codeBlock.caption", True)
        _extra(a["extra"], t)
        if len(content) > 1 or (content and (content[0].get("type") != "text" or content[0].get("marks"))):
            raise SchemaError("codeBlock holds one plain text node")
        if content:
            _check_keys(content[0], ("type", "text"))
            _str(content[0]["text"], "code")
    elif t == "mathBlock":
        _str(a["latex"], "mathBlock.latex")
        if "$$" in a["latex"]:
            raise SchemaError("mathBlock.latex may not contain $$")
        if content:
            raise SchemaError("mathBlock has no content")
    else:  # leaf blocks: horizontalRule, toc, bibliography, pageBreak
        if content:
            raise SchemaError("%s has no content" % t)
        if t in ("caption", "tableRow", "tableHeader", "tableCell"):
            raise SchemaError("%s outside its parent" % t)
    if parent == "doc" and t in ("listItem", "taskItem", "caption", "tableRow", "tableHeader", "tableCell"):
        raise SchemaError("%s cannot appear at the top level" % t)


_RESERVED_EXTRA = {"id"}


def _extra(extra: Any, t: str) -> None:
    """Validate a node's "extra" attributes (text values only; keys the schema uses itself are not allowed)."""
    if not isinstance(extra, dict):
        raise SchemaError("%s.extra must be an object" % t)
    for k, v in extra.items():
        if not isinstance(k, str) or not isinstance(v, str) or k in _RESERVED_EXTRA:
            raise SchemaError("%s.extra holds text values" % t)


def _inlines(content: List[Node], parent: str) -> None:
    """Validate the inline nodes of a paragraph, heading, caption or table cell (text, hardBreak, image, math,
    citation, ref, field ...) and their marks.
    """
    for n in content:
        if not isinstance(n, dict) or n.get("type") not in INLINES:
            raise SchemaError("unknown inline %r in %s" % (n.get("type") if isinstance(n, dict) else n, parent))
        t = n["type"]
        if t == "text":
            _check_keys(n, ("type", "text", "marks"))
            _str(n.get("text"), "text")
            if not n["text"]:
                raise SchemaError("empty text node")
        else:
            _check_keys(n, ("type", "attrs", "marks"))
            a = _check_attrs(n, INLINES[t])
            if t == "hardBreak":
                if parent == "tableCell":
                    raise SchemaError("table cells cannot contain line breaks")
                if n.get("marks"):
                    raise SchemaError("hardBreak has no marks")
            elif t == "image":
                _str(a["src"], "image.src")
                if not link_ok(a["src"]):
                    raise SchemaError("image source %r is not allowed" % a["src"])
                _str(a["alt"], "image.alt")
                _str(a["title"], "image.title", True)
                _str(a["width"], "image.width", True)
            elif t == "mathInline":
                _str(a["latex"], "math")
                if not inline_math_ok(a["latex"]):
                    raise SchemaError("inline math %r cannot be written: it must be one line, not start or end "
                                      "with a space or end with a backslash, and escape $ as \\$" % a["latex"])
            elif t == "citation":
                items = a["items"]
                if not isinstance(items, list) or not items:
                    raise SchemaError("citation needs items")
                for it in items:
                    if not isinstance(it, dict) or set(it) - {"key", "locator"} or not it.get("key"):
                        raise SchemaError("citation items are {key, locator}")
                    _str(it["key"], "citation key")
                    _str(it.get("locator"), "citation locator", True)
                if a["inText"] and (len(items) != 1 or items[0].get("locator")):
                    raise SchemaError("an in-text citation has one key and no locator")
            elif t == "crossRef":
                if not (isinstance(a["target"], str) and valid_id(a["target"])):
                    raise SchemaError("crossRef needs a valid target")
                if a["form"] not in CROSSREF_FORMS:
                    raise SchemaError("crossRef.form must be one of %s" % (CROSSREF_FORMS,))
            elif t == "field":
                _str(a["expr"], "field.expr")
                _str(a["format"], "field.format", True)
                if not a["expr"].strip():
                    raise SchemaError("empty field expression")
                from .fields import field_ok

                if not field_ok(a["expr"], a["format"]):
                    raise SchemaError("field %r cannot be written: unbalanced brackets or a top-level ':' "
                                      "in the expression (put it in parentheses)" % a["expr"])
        marks = n.get("marks") or []
        seen = set()
        for m in marks:
            if not isinstance(m, dict) or m.get("type") not in MARKS:
                raise SchemaError("unknown mark %r" % m)
            _check_keys(m, ("type", "attrs"))
            if m["type"] in seen:
                raise SchemaError("duplicate mark %s" % m["type"])
            seen.add(m["type"])
            ma = m.get("attrs") or {}
            if set(ma) - set(MARK_ATTRS[m["type"]]):
                raise SchemaError("unknown attributes on mark %s" % m["type"])
            if m["type"] == "link":
                _str(ma.get("href", ""), "link.href")
                _str(ma.get("title"), "link.title", True)
        if "code" in seen and t != "text":
            raise SchemaError("only text can be code")


# ----------------------------------------------------------------------- normalisation

def _clean_attrs(n: Node) -> None:
    """Fill defaults so equal documents compare equal."""
    spec = BLOCKS.get(n["type"], INLINES.get(n["type"]))
    if spec is None:
        return
    if spec:
        n["attrs"] = {**copy.deepcopy(spec), **(n.get("attrs") or {})}
    else:
        n.pop("attrs", None)


def _mark_key(m: Node):
    """Sort key that puts marks in their canonical order (by _MARK_RANK, then attributes)."""
    return (_MARK_RANK[m["type"]], sorted((m.get("attrs") or {}).items(), key=lambda kv: kv[0]))


def _norm_marks(marks: Optional[List[Node]]) -> List[Node]:
    """Marks in canonical order; links keep only href and title, other marks lose their attributes."""
    out = []
    for m in sorted(marks or [], key=_mark_key):
        m = dict(m)
        if m["type"] == "link":
            m["attrs"] = {"href": (m.get("attrs") or {}).get("href", ""), "title": (m.get("attrs") or {}).get("title")}
        else:
            m.pop("attrs", None)
        out.append(m)
    return out


def _same_marks(a: Node, b: Node) -> bool:
    """True if two inline nodes have the same marks (they can be merged)."""
    return (a.get("marks") or []) == (b.get("marks") or [])


def _has(n: Node, kind: str) -> bool:
    """True if an inline node carries a mark of type *kind*."""
    return any(m["type"] == kind for m in n.get("marks") or [])


def _without(n: Node, kind: str) -> Node:
    """A copy of an inline node without marks of type *kind*."""
    n = dict(n)
    marks = [m for m in n.get("marks") or [] if m["type"] != kind]
    if marks:
        n["marks"] = marks
    else:
        n.pop("marks", None)
    return n


_WS = " \t"


def _split_ws(n: Node, lead: bool) -> List[Node]:
    """Split edge whitespace of a text node into its own node (same marks)."""
    s = n["text"]
    core = s.lstrip(_WS) if lead else s.rstrip(_WS)
    if core == s:
        return [n]
    ws = s[: len(s) - len(core)] if lead else s[len(core):]
    a, b = dict(n), dict(n)
    if lead:
        a["text"], b["text"] = ws, core
    else:
        a["text"], b["text"] = core, ws
    return [x for x in (a, b) if x["text"]]


def _merge(nodes: List[Node]) -> List[Node]:
    """Merge neighbouring text nodes with the same marks and drop empty ones."""
    out: List[Node] = []
    for n in nodes:
        if n["type"] == "text":
            if not n["text"]:
                continue
            if out and out[-1]["type"] == "text" and _same_marks(out[-1], n):
                out[-1] = dict(out[-1], text=out[-1]["text"] + n["text"])
                continue
        out.append(n)
    return out


def normalize_inlines(content: List[Node]) -> List[Node]:
    """Inline content in the form Markdown represents it: marks in canonical order, line breaks in text become
    spaces, whitespace moved out of emphasis, citations and refs cleaned, leading/trailing/double hard breaks
    dropped, neighbouring text merged.
    """
    items: List[Node] = []
    for n in content:
        n = dict(n)
        _clean_attrs(n)
        if n.get("marks"):
            marks = _norm_marks(n["marks"])
            if marks:
                n["marks"] = marks
            else:
                n.pop("marks")
        else:
            n.pop("marks", None)
        t = n["type"]
        if t == "text":
            n["text"] = n["text"].replace("\r\n", " ").replace("\r", " ").replace("\n", " ")
        elif t == "citation":
            n["attrs"]["items"] = [{"key": it["key"], "locator": (it.get("locator") or "").strip() or None}
                                   for it in n["attrs"]["items"]]
        elif t == "mathInline":
            n["attrs"]["latex"] = " ".join(n["attrs"]["latex"].split("\n")).strip()
        elif t == "image":
            n["attrs"]["alt"] = " ".join((n["attrs"]["alt"] or "").split())
            n["attrs"]["src"] = normalize_url(n["attrs"]["src"])
        if n.get("marks"):
            marks = []
            for m in n["marks"]:
                if m["type"] == "link":
                    if t in ("citation", "crossRef"):
                        continue  # references are links already; Markdown cannot nest them in one
                    href = normalize_url(m["attrs"]["href"])
                    if not link_ok(href):
                        continue  # refused by the parser: the text stays, the link goes
                    m = {"type": "link", "attrs": {"href": href, "title": m["attrs"].get("title") or None}}
                marks.append(m)
            if marks:
                n["marks"] = marks
            else:
                n.pop("marks")
        items.append(n)
    items = _merge(items)
    # whitespace at the edges of emphasis (and links) moves outside the mark
    for kind in EMPHASIS + ("link",):
        changed = True
        while changed:
            changed = False
            i = 0
            while i < len(items):
                if not _has(items[i], kind):
                    i += 1
                    continue
                j = i
                while j + 1 < len(items) and _has(items[j + 1], kind) and (
                        kind != "link" or _link_attrs(items[j + 1]) == _link_attrs(items[i])):
                    j += 1
                first, last = items[i], items[j]
                if first["type"] == "text" and not _has(first, "code") and first["text"][:1] in _WS:
                    parts = _split_ws(first, True)
                    parts[0] = _without(parts[0], kind)
                    items[i:i + 1] = parts
                    changed = True
                    break
                if last["type"] == "text" and not _has(last, "code") and last["text"][-1:] in _WS:
                    parts = _split_ws(last, False)
                    parts[-1] = _without(parts[-1], kind)
                    items[j:j + 1] = parts
                    changed = True
                    break
                i = j + 1
            items = _merge(items)
    # whitespace at line starts / ends (paragraph edges and around hard breaks) is not kept
    lines: List[List[Node]] = [[]]
    for n in items:
        if n["type"] == "hardBreak":
            lines.append([])
            lines[-1].append(n)
        else:
            lines[-1].append(n)
    out: List[Node] = []
    for li, line in enumerate(lines):
        body = [n for n in line if n["type"] != "hardBreak"]
        brk = [n for n in line if n["type"] == "hardBreak"]
        while body and body[0]["type"] == "text" and not _has(body[0], "code"):
            t = body[0]["text"].lstrip(_WS)
            if t:
                body[0] = dict(body[0], text=t)
                break
            body.pop(0)
        while body and body[-1]["type"] == "text" and not _has(body[-1], "code"):
            t = body[-1]["text"].rstrip(_WS)
            if t:
                body[-1] = dict(body[-1], text=t)
                break
            body.pop()
        out.extend(brk)
        out.extend(body)
    # a hard break at the very end has no visible effect and cannot be written
    while out and out[-1]["type"] == "hardBreak":
        out.pop()
    while out and out[0]["type"] == "hardBreak":
        out.pop(0)
    # consecutive hard breaks cannot be written either (an empty line ends the paragraph)
    dedup: List[Node] = []
    for n in out:
        if n["type"] == "hardBreak" and dedup and dedup[-1]["type"] == "hardBreak":
            continue
        dedup.append(n)
    return _merge(dedup)


def _link_attrs(n: Node):
    """The attributes of an inline node's link mark, or None."""
    for m in n.get("marks") or []:
        if m["type"] == "link":
            return m.get("attrs")
    return None


def S_text(value: str) -> Node:
    """A plain text node (no marks)."""
    return {"type": "text", "text": value}


# blocks that may follow a paragraph on the next line (they interrupt it)
_INTERRUPTS = ("bulletList", "taskList", "codeBlock", "blockquote", "heading", "mathBlock")
# blocks after which the next block may start on the next line
_CLOSED = ("codeBlock", "heading", "mathBlock")


def _pair_ok(a: Node, b: Node) -> bool:
    """True if block *b* can follow block *a* on the next line without an empty line in between (CommonMark: e.g. a
    list or heading can interrupt a paragraph). Used to decide where normalize keeps blocks tight.
    """
    if a["type"] == "paragraph":
        if b["type"] in ("bulletList", "orderedList", "taskList"):
            # CommonMark: a list interrupts a paragraph only if its first item is not
            # empty and, for numbered lists, it starts at 1
            items = b.get("content") or []
            if not items or not items[0].get("content") and b["type"] != "taskList":
                return False
            if b["type"] == "orderedList":
                return (b.get("attrs") or {}).get("start", 1) == 1
            return True
        return b["type"] in _INTERRUPTS
    if a["type"] in _CLOSED:
        return b["type"] != "horizontalRule"
    return b["type"] in _CLOSED


def _can_be_tight(lst: Node) -> bool:
    """A tight list is written without blank lines; that only works if no blocks merge."""
    for item in lst.get("content") or []:
        blocks = item.get("content") or []
        if item.get("type") == "taskItem" and blocks and blocks[0].get("type") != "paragraph":
            blocks = [{"type": "paragraph"}] + blocks  # the "[ ]" marker line is a paragraph of its own
        for x, y in zip(blocks, blocks[1:]):
            if not _pair_ok(x, y):
                return False
    return True


def _must_be_tight(lst: Node) -> bool:
    """Lists where looseness cannot show: a single item with at most one block,
    or no paragraph directly in any item (tight/loose only changes paragraphs)."""
    items = lst.get("content") or []
    if len(items) == 1 and len(items[0].get("content") or []) <= 1:
        return True
    return not any(b.get("type") == "paragraph" for it in items for b in it.get("content") or [])


def normalize(d: Node) -> Node:
    """The document Markdown can represent (see module docstring). Does not modify *d*."""
    d = copy.deepcopy(d)
    d["content"] = _norm_blocks(d.get("content") or [], top=True)
    return d


def _norm_blocks(blocks: List[Node], top: bool = False) -> List[Node]:
    """Normalise a list of blocks, dropping those that normalise to nothing (empty paragraphs)."""
    out: List[Node] = []
    for b in blocks:
        b = _norm_block(b)
        if b is None:
            continue
        out.append(b)
    return out


def _norm_block(b: Node) -> Optional[Node]:
    """Normalise one block: inline content via normalize_inlines, empty paragraphs/captions removed, headings on
    one line, figure and grid picture URLs and captions cleaned, code without trailing newlines, math without
    trailing spaces; containers recursively.
    """
    b = dict(b)
    _clean_attrs(b)
    t = b["type"]
    content = b.get("content") or []
    if t in ("paragraph", "heading", "caption"):
        if t == "heading":  # a heading is one line
            content = [S_text(" ") if c.get("type") == "hardBreak" else c for c in content]
        inl = normalize_inlines(content)
        if t in ("paragraph", "caption") and not inl:
            return None
        b["content"] = inl
        if not inl:
            b.pop("content")
        return b
    if t in CONTAINERS:
        b["content"] = _norm_blocks(content)
        if not b["content"]:
            b.pop("content")
        return b
    if t in ("bulletList", "orderedList", "taskList"):
        b["content"] = [_norm_block(c) for c in content]
        b["attrs"]["tight"] = _must_be_tight(b) or (bool(b["attrs"]["tight"]) and _can_be_tight(b))
        return b
    if t == "table":
        rows = []
        for row in content:
            row = dict(row)
            row.pop("attrs", None)
            cells = []
            for cell in row.get("content") or []:
                cell = dict(cell)
                _clean_attrs(cell)
                para = dict((cell.get("content") or [{"type": "paragraph"}])[0])
                para.pop("attrs", None)
                inl = normalize_inlines(para.get("content") or [])
                if inl:
                    para["content"] = inl
                else:
                    para.pop("content", None)
                cell["content"] = [para]
                cells.append(cell)
            row["content"] = cells
            rows.append(row)
        b["content"] = rows
        b.pop("attrs", None)
        return b
    if t in ("tableFigure", "measurementTable", "figure", "gridFigure", "sheetFigure"):
        kids = []
        for c in content:
            c = _norm_block(c)
            if c is not None:
                kids.append(c)
        if kids:
            b["content"] = kids
        else:
            b.pop("content", None)
        if t == "gridFigure":
            b["attrs"]["images"] = [{"src": normalize_url(im["src"]), "caption": " ".join((im.get("caption") or "").split())}
                                    for im in b["attrs"]["images"]]
        if t == "figure":
            b["attrs"]["alt"] = " ".join((b["attrs"]["alt"] or "").split())
            b["attrs"]["src"] = normalize_url(b["attrs"]["src"])
        return b
    if t == "codeBlock":
        code = "".join(c.get("text", "") for c in content).replace("\r\n", "\n").replace("\r", "\n")
        code = code.rstrip("\n")
        if code:
            b["content"] = [{"type": "text", "text": code}]
        else:
            b.pop("content", None)
        if b["attrs"].get("caption") is not None:
            b["attrs"]["caption"] = " ".join(b["attrs"]["caption"].split()) or None
        return b
    if t == "mathBlock":
        latex = b["attrs"]["latex"].replace("\r\n", "\n").strip("\n")
        b["attrs"]["latex"] = "\n".join(line.rstrip() for line in latex.split("\n")).strip()
        b.pop("content", None)
        return b
    b.pop("content", None)
    return b
