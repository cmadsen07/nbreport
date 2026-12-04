"""Document JSON -> canonical PyReport Markdown.

Readable output first: ``**bold**``, ``*italic*``, ``~~strike~~`` and minimal
escaping.  Every top-level block is parsed back and compared with the
normalised input; a block that does not survive (CommonMark's delimiter
rules make e.g. ``x**!y**`` ambiguous) is written again in *safe* form, where
all ASCII punctuation in text is escaped and all emphasis is written as
attribute spans ``[text]{.bold}``, which have no context rules.

The guarantee, checked by the property tests, is
``parse(to_markdown(meta, d)).doc == normalize(d)`` for every valid *d*.
"""

from __future__ import annotations

import re
import string
from typing import Any, Dict, List, Optional, Tuple

import yaml

from . import schema as S
from .attrs import format_attrs
from .fields import format_field

Node = Dict[str, Any]

_PUNCT = set(string.punctuation)
_ENTITY_RE = re.compile(r"&(?:#\d{1,7}|#[xX][0-9a-fA-F]{1,6}|[A-Za-z][A-Za-z0-9]{1,31});")
_KEYCHAR = re.compile(r"[A-Za-z0-9_]")
_KEY_EXTEND = re.compile(r"[.:\-]*[A-Za-z0-9_]")
_ORDERED_START = re.compile(r"(\d{1,9})([.)])")
_EMPH_DELIMS = {"bold": "**", "italic": "*", "strike": "~~"}
_SPAN_MARKS = ("underline", "highlight")  # written as [text]{.underline}: no delimiter flanking rules to break


class SerializeError(ValueError):
    """A document can't be written as Markdown (it doesn't survive even the safe form); should not happen for a
    valid document.
    """
    pass


def _entity(c: str) -> str:
    """A character as a numeric HTML entity (&#49;), the escape of last resort."""
    return "&#%d;" % ord(c)


# ===================================================================== inline

class _Inline:
    """Writes inline nodes as Markdown text, escaping only what would otherwise be read differently (readable form)
    or all ASCII punctuation with emphasis as [text]{.bold} spans (*safe* form).
    """
    def __init__(self, safe: bool, in_table: bool):
        """*safe*: write the safe form; *in_table*: inside a table cell ("|" escaped, no block syntax at line
        start). The flags track context that changes what must be escaped.
        """
        self.safe = safe
        self.in_table = in_table
        self.out: List[str] = []
        self.text_pieces = set()  # indexes in out written from plain text
        self.line_start = not in_table  # block syntax cannot start inside a table cell
        self.after_math = False
        self.after_ref = False

    # ------------------------------------------------------------ output helpers
    def last_char(self) -> str:
        """The last character written so far (escaping depends on it)."""
        for piece in reversed(self.out):
            if piece:
                return piece[-1]
        return ""

    def emit(self, s: str, line_start_after: bool = False) -> None:
        """Append Markdown text and reset the context flags."""
        if s:
            self.out.append(s)
            self.line_start = line_start_after
            self.after_math = False
            self.after_ref = False

    def guard_word_before(self) -> None:
        """A bare @ref must not follow a word character.

        A character from plain text becomes a character reference; after
        another reference or code an empty span ``[]{.bold}`` separates them
        (it produces no content).
        """
        c = self.last_char()
        if c and (c.isalnum() or c == "_"):
            k = max(i for i, piece in enumerate(self.out) if piece)
            if self.text_pieces and k in self.text_pieces:
                piece = self.out[k]
                body = piece[:-1]
                if body.endswith("\\") and (len(body) - len(body.rstrip("\\"))) % 2 == 1:
                    body = body[:-1]  # drop the escape of the character being replaced
                self.out[k] = body + _entity(c)
            else:
                self.out.append("[]{.bold}")

    def guard_bang(self) -> None:
        """``!`` directly before ``[`` would start an image."""
        c = self.last_char()
        if c == "!":
            for k in range(len(self.out) - 1, -1, -1):
                if self.out[k]:
                    piece = self.out[k]
                    slashes = len(piece[:-1]) - len(piece[:-1].rstrip("\\"))
                    if slashes % 2 == 0:
                        self.out[k] = piece[:-1] + "\\!"
                    return

    # ------------------------------------------------------------ text
    def escape_text(self, t: str) -> str:
        """Escape plain text so it reads back as the same text: Markdown punctuation that would start syntax
        here (emphasis, links, @refs, $math$, list or heading markers at line start, == ...), digits right
        after math, and everything in safe mode.
        """
        out = []
        n = len(t)
        prev = self.last_char()
        for i, c in enumerate(t):
            first_on_line = i == 0 and self.line_start
            if i == 0 and self.after_math and c.isdigit():
                out.append(_entity(c))
                prev = ";"
                continue
            if i == 0 and self.after_ref and (_KEYCHAR.match(c) or _KEY_EXTEND.match(t)):
                out.append(_entity(c))
                prev = ";"
                continue
            if c.isspace() and c not in " \t":
                # the parser trims Unicode whitespace at paragraph and cell edges; a reference survives
                out.append(_entity(c))
                prev = ";"
                continue
            if self.safe:
                if c in _PUNCT:
                    out.append("\\" + c)
                else:
                    out.append(c)
                prev = c
                continue
            esc = False
            if c in "\\`*_[]<$~":
                esc = True
            elif c == "|" and self.in_table:
                esc = True
            elif c == "{" and t[i + 1:i + 2] == "=":
                esc = True
            elif c == "=" and (t[i + 1:i + 2] == "=" or prev == "="):
                esc = True  # "==" would start or end a highlight
            elif c == "@" and (not prev or not (prev.isalnum() or prev == "_")) and _KEYCHAR.match(t[i + 1:i + 2] or " "):
                esc = True
            elif c == "&" and _ENTITY_RE.match(t, i):
                esc = True
            elif c == "!" and t[i + 1:i + 2] == "[":
                esc = True
            elif first_on_line and c in "#>-+=:":
                esc = True
            elif c in ".)" and self.line_start and _ORDERED_START.fullmatch(t[:i + 1]):
                esc = True
            out.append("\\" + c if esc else c)
            prev = c
        return "".join(out)

    def text(self, t: str) -> None:
        """Write plain text (escaped)."""
        self.emit(self.escape_text(t))
        self.text_pieces.add(len(self.out) - 1)

    def code(self, t: str) -> None:
        """Write inline code with a backtick fence longer than any backtick run inside, padded with spaces
        where needed.
        """
        body = t.replace("|", "\\|") if self.in_table else t
        longest = max((len(m) for m in re.findall(r"`+", t)), default=0)
        fence = "`" * (longest + 1)
        pad = t.startswith("`") or t.endswith("`") or (t.startswith(" ") and t.endswith(" ") and t.strip() != "")
        if pad:
            body = " " + body + " "
        self.emit(fence + body + fence)

    # ------------------------------------------------------------ marks
    def open_mark(self, m: Node) -> None:
        """Write the opening of a mark: ** / * / ~~, or [ for links and spans."""
        kind = m["type"]
        if kind == "link" or kind in _SPAN_MARKS or (self.safe and kind in _EMPH_DELIMS):
            self.guard_bang()
            self.out.append("[")
            self.line_start = False
            self.after_math = self.after_ref = False
        else:
            self.emit(_EMPH_DELIMS[kind])

    def close_mark(self, m: Node) -> None:
        """Write the closing of a mark: the delimiter, ](href "title") for links, ]{.kind} for spans."""
        kind = m["type"]
        if kind == "link":
            a = m.get("attrs") or {}
            self.emit("](" + _dest(a.get("href") or "") + _title(a.get("title")) + ")")
        elif kind in _SPAN_MARKS or (self.safe and kind in _EMPH_DELIMS):
            self.emit("]{." + kind + "}")
        else:
            self.emit(_EMPH_DELIMS[kind])

    # ------------------------------------------------------------ nodes
    def write(self, nodes: List[Node]) -> str:
        """Write a run of inline nodes, opening and closing marks only where they change (so **a *b* c** stays
        nested); returns the Markdown.
        """
        active: List[Node] = []
        for n in nodes:
            marks = [m for m in n.get("marks") or [] if m["type"] != "code"]
            is_code = any(m["type"] == "code" for m in n.get("marks") or [])
            k = 0
            while k < len(active) and k < len(marks) and active[k] == marks[k]:
                k += 1
            for m in reversed(active[k:]):
                self.close_mark(m)
            del active[k:]
            for m in marks[k:]:
                self.open_mark(m)
                active.append(m)
            self.node(n, is_code)
        for m in reversed(active):
            self.close_mark(m)
        return "".join(self.out)

    def node(self, n: Node, is_code: bool) -> None:
        """Write one inline node: text, hard break, image, inline math, field, cross-reference, citation, or
        code text.
        """
        t = n["type"]
        a = S.attrs_of(n)
        if t == "text":
            if is_code:
                self.code(n["text"])
            else:
                self.text(n["text"])
        elif t == "hardBreak":
            self.emit("\\\n", line_start_after=True)
        elif t == "image":
            self.guard_bang()
            alt = _Inline(True, self.in_table).escape_text(a["alt"])
            self.emit("![" + alt + "](" + _dest(a["src"]) + _title(a["title"]) + ")"
                      + (format_attrs(values={"width": a["width"]}) if a.get("width") else ""))
        elif t == "mathInline":
            self.emit("$" + a["latex"] + "$")
            self.after_math = True
        elif t == "field":
            self.emit(format_field(a["expr"], a["format"]))
        elif t == "citation":
            items = a["items"]
            if a["inText"]:
                self.guard_word_before()
                self.emit("@" + items[0]["key"])
                self.after_ref = True
            else:
                self.guard_bang()
                parts = []
                for it in items:
                    s = "@" + it["key"]
                    if it.get("locator"):
                        s += ", " + re.sub(r"([\\\[\];])", r"\\\1", it["locator"])
                    parts.append(s)
                self.emit("[" + "; ".join(parts) + "]")
        elif t == "crossRef":
            self.guard_word_before()
            s = "@" + a["target"]
            if a["form"] != "default":
                s += "[" + a["form"] + "]"
                self.emit(s)
            else:
                self.emit(s)
                self.after_ref = True
        else:
            raise SerializeError("cannot write inline %s" % t)


def _dest(href: str) -> str:
    """A link destination, in <...> if it has spaces, brackets or backslashes."""
    if href and not re.search(r"[\s<>()\\]", href) and not any(ord(c) < 32 for c in href):
        return href
    return "<" + re.sub(r"([<>\\])", r"\\\1", href) + ">"


def _title(title: Optional[str]) -> str:
    r"""A link title as " \"title\"" (escaped), or nothing."""
    if not title:
        return ""
    return ' "' + title.replace("\\", "\\\\").replace('"', '\\"') + '"'


def inline_md(nodes: List[Node], safe: bool = False, in_table: bool = False) -> str:
    """Inline nodes as Markdown text (readable form, or *safe*; *in_table* for table cells)."""
    return _Inline(safe, in_table).write(nodes)


# ===================================================================== blocks

def _indent(text: str, first: str, rest: str) -> str:
    """Indent text: *first* before the first line, *rest* before the others (list items)."""
    lines = text.split("\n")
    out = []
    for i, line in enumerate(lines):
        prefix = first if i == 0 else rest
        out.append((prefix + line) if line else prefix.rstrip())
    return "\n".join(out)


def _quote(text: str) -> str:
    """Prefix every line with "> " (blockquotes)."""
    return "\n".join(("> " + line) if line else ">" for line in text.split("\n"))


class _Blocks:
    """Writes block nodes as Markdown."""
    def __init__(self, safe: bool):
        """*safe*: write inline content in the safe form."""
        self.safe = safe

    def seq(self, blocks: List[Node], sep: str = "\n\n") -> str:
        """Write a sequence of blocks separated by *sep* (an empty line)."""
        parts = []
        prev = None
        for b in blocks:
            parts.append(self.block(b, prev))
            prev = b
        return sep.join(parts)

    def block(self, b: Node, prev: Optional[Node] = None) -> str:
        """Write one block: paragraph, heading with {#label}, code fence with attributes, math block, lists,
        blockquote, table with caption, figure/grid/table/measurement/sheet directives, generic directives,
        toc, bibliography, page break, horizontal rule.
        """
        t = b["type"]
        a = S.attrs_of(b)
        content = b.get("content") or []
        if t == "paragraph":
            return inline_md(content, self.safe)
        if t == "heading":
            body = inline_md(content, self.safe)
            line = "#" * a["level"] + (" " + body if body else "")
            if a["id"]:
                line += " " + format_attrs(a["id"])
            return line
        if t == "blockquote":
            return _quote(self.seq(content)) if content else ">"
        if t in ("bulletList", "orderedList", "taskList"):
            return self.list(b, prev)
        if t == "horizontalRule":
            return "___"  # "- ---" would be a rule, not a list item holding one
        if t == "codeBlock":
            code = content[0]["text"] if content else ""
            longest = max((len(m) for m in re.findall(r"^[ \t]*(`{3,})", code, re.M)), default=0)
            fence = "`" * max(3, longest + 1)
            values: Dict[str, str] = {}
            if a["show"] is not None:
                values["show"] = a["show"]
            if a["caption"] is not None:
                values["caption"] = a["caption"]
            extra = dict(a["extra"])
            classes = extra.pop("class", "").split()
            values.update(extra)
            attrs = format_attrs(a["id"], classes, values)
            info = " ".join(x for x in (a["language"], attrs) if x)
            return fence + info + "\n" + (code + "\n" if code else "") + fence
        if t == "mathBlock":
            attrs = format_attrs(a["id"])
            return "$$\n" + (a["latex"] + "\n" if a["latex"] else "") + "$$" + (" " + attrs if attrs else "")
        if t == "table":
            return self.table(b)
        if t == "toc":
            return "[TOC]"
        if t == "bibliography":
            return "::: bibliography\n:::"
        if t == "pageBreak":
            return "::: pagebreak\n:::"
        if t == "figure":
            img = {"type": "image", "attrs": {"src": a["src"], "alt": a["alt"], "title": None}}
            line = inline_md([img], True)
            if a["width"]:
                line += format_attrs(values={"width": a["width"]})
            return self.directive("figure", format_attrs(a["id"]), [line] + self.captions(content))
        if t == "gridFigure":
            imgs = [inline_md([{"type": "image", "attrs": {"src": im["src"], "alt": im.get("caption", ""),
                                                            "title": None}}], True) for im in a["images"]]
            values = {"cols": str(a["cols"])} if a["cols"] != 2 else {}
            return self.directive("grid", format_attrs(a["id"], values=values), ["\n".join(imgs)] + self.captions(content))
        if t == "sheetFigure":
            values = {"src": a["src"]}
            if a["range"] is not None:
                values["range"] = a["range"]
            if a["as"] != "table":
                values["as"] = a["as"]
            values.update(a["extra"])
            return self.directive("sheet", format_attrs(a["id"], values=values), self.captions(content))
        if t == "tableFigure":
            return self.directive("table", format_attrs(a["id"]), [self.table(content[0])] + self.captions(content[1:]))
        if t == "measurementTable":
            values = {"mode": a["mode"]} if a["mode"] != "record" else {}
            values.update(a["extra"])
            return self.directive("measurement", format_attrs(a["id"], values=values),
                                  [self.table(content[0])] + self.captions(content[1:]))
        if t == "directive":
            return self.directive(a["name"], format_attrs(a["id"], a["classes"], a["values"]),
                                  [self.seq(content)] if content else [])
        raise SerializeError("cannot write block %s" % t)

    def captions(self, content: List[Node]) -> List[str]:
        """The Markdown of the caption children of a node."""
        return [inline_md(c.get("content") or [], self.safe) for c in content if c["type"] == "caption"]

    @staticmethod
    def directive(name: str, attrs: str, parts: List[str]) -> str:
        """A ::: directive with the body inside; the fence is longer than any ::: run in the body so nested
        directives close correctly.
        """
        body = "\n\n".join(p for p in parts if p)
        runs = [len(m) for m in re.findall(r"^[ \t]*(:{3,})", body, re.M)]
        fence = ":" * max(3, max(runs, default=0) + 1)
        head = fence + " " + name + (" " + attrs if attrs else "")
        return head + "\n" + (body + "\n" if body else "") + fence

    def table(self, b: Node) -> str:
        """A pipe table (with the alignment row)."""
        rows = b.get("content") or []
        lines = []
        for i, row in enumerate(rows):
            cells = []
            for cell in row.get("content") or []:
                para = (cell.get("content") or [{}])[0]
                cells.append(inline_md(para.get("content") or [], self.safe, in_table=True))
            lines.append("| " + " | ".join(cells) + " |")
            if i == 0:
                delims = []
                for cell in row.get("content") or []:
                    al = S.attrs_of(cell)["align"]
                    delims.append({None: "---", "left": ":--", "center": ":-:", "right": "--:"}[al])
                lines.append("| " + " | ".join(delims) + " |")
        return "\n".join(lines)

    def list(self, b: Node, prev: Optional[Node]) -> str:
        """A list: - / * or 1. / 1) markers (alternated so two lists in a row stay separate), task markers,
        tight or loose.
        """
        t = b["type"]
        a = S.attrs_of(b)
        tight = a["tight"] and S._can_be_tight(b)  # blocks that would merge get blank lines even in a tight list
        # consecutive lists of the same family would merge: alternate the marker
        alt = prev is not None and (
            (t in ("bulletList", "taskList") and prev["type"] in ("bulletList", "taskList")
             and self._bullet(prev) == "-")
            or (t == "orderedList" and prev["type"] == "orderedList" and self._delim(prev) == "."))
        if t == "orderedList":
            b["_written_marker"] = ")" if alt else "."
        else:
            b["_written_marker"] = "*" if alt else "-"
        items = []
        for k, item in enumerate(b.get("content") or []):
            ia = S.attrs_of(item)
            if t == "orderedList":
                marker = "%d%s" % (a["start"] + k, b["_written_marker"])
            else:
                marker = b["_written_marker"]
            blocks = item.get("content") or []
            body = self.seq(blocks, "\n" if tight else "\n\n")
            if t == "taskList":
                box = "[%s]" % ("x" if ia["checked"] else " ")
                if blocks and blocks[0]["type"] == "paragraph":
                    body = box + " " + body
                else:
                    body = box + (("\n" if tight else "\n\n") + body if body else "")
            if not body:
                items.append(marker)
                continue
            items.append(_indent(body, marker + " ", " " * (len(marker) + 1)))
        return ("\n" if tight else "\n\n").join(items)

    @staticmethod
    def _bullet(n: Node) -> str:
        """The bullet marker a list was written with."""
        return n.get("_written_marker", "-")

    @staticmethod
    def _delim(n: Node) -> str:
        """The number delimiter a numbered list was written with."""
        return n.get("_written_marker", ".")


def _blocks_md(blocks: List[Node], safe: bool) -> str:
    """Top-level blocks; tracks list markers across siblings."""
    w = _Blocks(safe)
    parts = []
    prev = None
    for b in blocks:
        parts.append(_with_marker(w, b, prev))
        prev = b
    return "\n\n".join(parts)


def _with_marker(w: _Blocks, b: Node, prev: Optional[Node]) -> str:
    """Write a block with *w* (kept for callers; same as w.block)."""
    return w.block(b, prev)


# ===================================================================== document

def front_matter_md(meta: Dict[str, Any]) -> str:
    """The front matter as YAML between --- lines (empty if there is none)."""
    if not meta:
        return ""
    body = yaml.safe_dump(meta, sort_keys=False, allow_unicode=True, default_flow_style=False, width=1000)
    return "---\n" + body + "---\n"


def _strip_private(n: Node) -> None:
    """Remove the writer's private keys (_marker ...) from nodes."""
    n.pop("_written_marker", None)
    n.pop("_marker", None)
    for c in n.get("content") or []:
        _strip_private(c)


def to_markdown(meta: Dict[str, Any], d: Node, verify: bool = True) -> str:
    """Canonical Markdown for *meta* + document *d* (validated first)."""
    S.validate(d)
    nd = S.normalize(d)
    blocks = nd.get("content") or []
    out_parts: List[str] = []
    prev: Optional[Node] = None
    from .markdown_in import parse

    w_pretty, w_safe = _Blocks(False), _Blocks(True)
    for b in blocks:
        text = _with_marker(w_pretty, b, prev)
        if verify and not _same(parse(text, ids=False).doc, b):
            _strip_private(b)
            text = _with_marker(w_safe, b, prev)
            if not _same(parse(text, ids=False).doc, b):
                raise SerializeError("block cannot be written as Markdown: %r" % (b,))
        out_parts.append(text)
        prev = b
    for b in blocks:
        _strip_private(b)
    body = "\n\n".join(out_parts)
    fm = front_matter_md(meta)
    if fm:
        return fm + ("\n" + body + "\n" if body else "")
    return body + "\n" if body else ""


def _same(parsed: Node, block: Node) -> bool:
    """True if a block written and parsed back equals the normalised block (the round-trip check)."""
    expect = {"type": "doc", "content": [_clean(block)]}
    return parsed == S.normalize(expect)


def _clean(n: Node) -> Node:
    """A copy of a node without private (_...) keys."""
    n = {k: v for k, v in n.items() if not k.startswith("_")}
    if "content" in n:
        n["content"] = [_clean(c) for c in n["content"]]
    return n
