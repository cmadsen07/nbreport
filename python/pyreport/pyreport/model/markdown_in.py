"""PyReport Markdown -> front matter + document JSON.

CommonMark (markdown-it-py) with GFM tables and strikethrough, raw HTML off,
plus the PyReport extensions (SPEC §5.1):

* YAML front matter between ``---`` lines (safe loader only)
* attributes ``{#id .class key=value}`` after headings, code fence info,
  display equations, figure images and directive names
* directives ``::: name {attrs}`` ... ``:::`` (figure, grid, sheet, table,
  measurement, bibliography, pagebreak; unknown names are kept as generic
  directives so nothing is lost)
* display math ``$$ ... $$ {#eq:x}`` and inline math ``$...$``
* inline fields ``{=expr}`` / ``{=expr:format}``
* citations ``[@key, locator; @other]`` and ``@key``; cross-references
  ``@fig:x``, ``[@fig:x]``, ``@fig:x[page]``, ``@fig:x[number]``
* attribute spans ``[text]{.bold .italic .underline .strike .highlight}``
* highlighted text ``==text==`` (a highlight mark: yellow in Word)
* task lists ``- [ ]`` / ``- [x]``, ``[TOC]``
"""

from __future__ import annotations

import datetime as _dt
import re
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

import yaml
from markdown_it import MarkdownIt
from markdown_it.rules_block import StateBlock
from markdown_it.rules_inline import StateInline
from markdown_it.token import Token
from mdit_py_plugins.container import container_plugin
from mdit_py_plugins.front_matter import front_matter_plugin

from . import schema as S
from .attrs import Attrs, is_label, parse_attrs, split_trailing_attrs, valid_id
from .fields import scan_field

Node = Dict[str, Any]

SPAN_CLASSES = {"bold": "bold", "italic": "italic", "underline": "underline", "strike": "strike",
                "highlight": "highlight"}
# directives that hold nothing: "::: toc" + ":::"; text wrongly inside them is kept after them
EMPTY_DIRECTIVES = {"toc", "contents", "figures", "list-of-figures", "tables", "list-of-tables", "listings",
                    "list-of-listings", "bibliography", "appendices", "appendix", "pagebreak"}
KNOWN_DIRECTIVES = ("figure", "grid", "sheet", "table", "measurement", "bibliography", "pagebreak")

_KEY_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_:.\-]*")
_LOCATOR_FORMS = {"page": "page", "number": "number"}


class MarkdownError(ValueError):
    """The text is not a valid PyReport document (e.g. broken front matter)."""


@dataclass
class ParseResult:
    """What parse() returns: the front matter (*meta*), the document JSON (*doc*) and the parser's warnings
    (ignored attributes, bad labels ...).
    """
    meta: Dict[str, Any]
    doc: Node
    warnings: List[str] = field(default_factory=list)


def new_hidden_id() -> str:
    """An id for a block that needs one but has no label ("_" + 8 hex digits); hidden ids are never shown or
    written as labels.
    """
    return "_" + uuid.uuid4().hex[:8]


# ===================================================================== parser setup

def _key_at(src: str, pos: int) -> Optional[str]:
    """The citation key or label starting at *pos* (letters, digits, _ : . -), without trailing . : - (punctuation
    after a reference), or None.
    """
    m = _KEY_RE.match(src, pos)
    if not m:
        return None
    key = m.group(0).rstrip(".:-")
    return key or None


def _prev_ok(state: StateInline) -> bool:
    """A bare @reference must not follow a word character (e-mail addresses)."""
    if state.pos == 0:
        return True
    prev = state.src[state.pos - 1]
    return not (prev.isalnum() or prev == "_")


def rule_math_inline(state: StateInline, silent: bool) -> bool:
    """markdown-it inline rule for $...$ inline math (registered in make_parser). Like Pandoc: no space after the
    opening or before the closing $, and the closing $ must not be followed by a digit, so "$5 and $10" stays
    text.
    """
    src, pos, end = state.src, state.pos, state.posMax
    if src[pos] != "$" or pos + 1 >= end or src[pos + 1] in "$ \t\n":
        return False
    i = pos + 1
    while i < end:
        c = src[i]
        if c == "\n":
            return False
        if c == "\\":
            i += 2
            continue
        if c == "$":
            if src[i - 1] in " \t" or (i + 1 < end and src[i + 1].isdigit()):
                return False
            break
        i += 1
    else:
        return False
    if not silent:
        tok = state.push("math_inline", "math", 0)
        tok.content = src[pos + 1:i]
    state.pos = i + 1
    return True


def rule_field(state: StateInline, silent: bool) -> bool:
    """markdown-it inline rule for fields {=expr} / {=expr:format} (registered in make_parser); the expression is
    evaluated by the PyReport kernel.
    """
    if not state.src.startswith("{=", state.pos):
        return False
    got = scan_field(state.src[:state.posMax], state.pos)
    if got is None:
        return False
    expr, fmt, end = got
    if not silent:
        tok = state.push("field", "", 0)
        tok.meta = {"expr": expr, "format": fmt}
    state.pos = end
    return True


def rule_bare_ref(state: StateInline, silent: bool) -> bool:
    """markdown-it inline rule for @label and @key (registered in make_parser): a cross-reference if the name is a
    label (sec:, fig:, tbl:, eq:, code: ...; with [number] or [page] for other forms), else an in-text citation
    of a reference key. Not after a letter or digit, so e-mail addresses stay text.
    """
    src, pos = state.src, state.pos
    if src[pos] != "@" or not _prev_ok(state):
        return False
    key = _key_at(src[:state.posMax], pos + 1)
    if key is None:
        return False
    end = pos + 1 + len(key)
    if is_label(key):
        form = "default"
        for word, f in _LOCATOR_FORMS.items():
            if src.startswith("[" + word + "]", end):
                form = f
                end += len(word) + 2
                break
        if not silent:
            tok = state.push("crossref", "", 0)
            tok.meta = {"target": key, "form": form}
    else:
        if not silent:
            tok = state.push("citation", "", 0)
            tok.meta = {"items": [{"key": key, "locator": None}], "inText": True}
    state.pos = end
    return True


def _unescape(text: str) -> str:
    r"""Remove Markdown backslash escapes from text (\* -> *)."""
    return re.sub(r"\\([!-/:-@\[-`{-~])", r"\1", text)


def rule_citation_group(state: StateInline, silent: bool) -> bool:
    """markdown-it inline rule for [@a; @b, p. 4] (registered in make_parser): a citation node with one item per
    key and its locator text.
    """
    src, pos, end = state.src, state.pos, state.posMax
    if not src.startswith("[@", pos):
        return False
    i = pos + 1
    items = []
    while True:
        while i < end and src[i] in " \t":
            i += 1
        if i >= end or src[i] != "@":
            return False
        key = _key_at(src[:end], i + 1)
        if key is None:
            return False
        i += 1 + len(key)
        locator = None
        j = i
        while j < end and src[j] in " \t":
            j += 1
        if j < end and src[j] == ",":
            j += 1
            k = j
            buf = []
            while k < end and src[k] not in ";]\n":
                if src[k] == "\\" and k + 1 < end:
                    buf.append(src[k:k + 2])
                    k += 2
                    continue
                if src[k] == "[":
                    return False
                buf.append(src[k])
                k += 1
            locator = _unescape("".join(buf)).strip() or None
            j = k
        i = j
        while i < end and src[i] in " \t":
            i += 1
        items.append({"key": key, "locator": locator})
        if i < end and src[i] == ";":
            i += 1
            continue
        if i < end and src[i] == "]":
            i += 1
            break
        return False
    if _span_attrs_at(src[:end], i) is not None:
        return False  # [@ref]{.bold} is an emphasised reference, handled by the span rule
    labels = [is_label(it["key"]) for it in items]
    if any(labels):
        if len(items) != 1 or items[0]["locator"] is not None:
            return False
        if not silent:
            tok = state.push("crossref", "", 0)
            tok.meta = {"target": items[0]["key"], "form": "default"}
    elif not silent:
        tok = state.push("citation", "", 0)
        tok.meta = {"items": items, "inText": False}
    state.pos = i
    return True


def rule_span(state: StateInline, silent: bool) -> bool:
    """``[text]{.bold .italic}``: emphasis that does not depend on delimiter flanking rules."""
    src, pos, end = state.src, state.pos, state.posMax
    if src[pos] != "[":
        return False
    label_end = state.md.helpers.parseLinkLabel(state, pos, False)
    if label_end < 0:
        return False
    after = label_end + 1
    if after >= end or src[after] != "{":
        return False
    close = src.find("}", after)
    if close < 0 or close >= end:
        return False
    attrs = parse_attrs(src[after + 1:close])
    if attrs is None or attrs.id or attrs.values or not attrs.classes or any(
            c not in SPAN_CLASSES for c in attrs.classes):
        return False
    if not silent:
        old_max = state.posMax
        state.pos = pos + 1
        state.posMax = label_end
        tok = state.push("span_open", "span", 1)
        tok.meta = {"classes": list(attrs.classes)}
        state.md.inline.tokenize(state)
        state.push("span_close", "span", -1)
        state.posMax = old_max
    state.pos = close + 1
    return True


def rule_highlight(state: StateInline, silent: bool) -> bool:
    """``==text==``: highlighted text (other inline syntax works inside it).

    The text must not start or end with a space (``a == b`` stays as it is),
    and ``===`` is not a highlight.
    """
    src, pos, end = state.src, state.pos, state.posMax
    if not src.startswith("==", pos) or src[pos + 2:pos + 3] in ("=", "", " ", "\t", "\n"):
        return False
    if pos > 0 and src[pos - 1] == "=":
        return False
    close = pos + 2
    while True:
        close = src.find("==", close)
        if close < 0 or close + 2 > end:
            return False
        if src[close - 1] not in " \t\n\\" and src[close + 2:close + 3] != "=":
            break
        close += 1
    if not silent:
        old_max = state.posMax
        state.pos = pos + 2
        state.posMax = close
        state.push("highlight_open", "mark", 1)
        state.md.inline.tokenize(state)
        state.push("highlight_close", "mark", -1)
        state.posMax = old_max
    state.pos = close + 2
    return True


def rule_math_block(state: StateBlock, startLine: int, endLine: int, silent: bool) -> bool:
    """markdown-it block rule for $$ ... $$ display math (registered in make_parser), on one line or several, with
    an optional {#eq:label} after the closing $$.
    """
    if state.sCount[startLine] - state.blkIndent >= 4:
        return False
    pos = state.bMarks[startLine] + state.tShift[startLine]
    maxpos = state.eMarks[startLine]
    if not state.src.startswith("$$", pos):
        return False
    if silent:
        # asked whether "$$" may end a paragraph (like a code fence, it may): the
        # real parse then runs in the right container and checks for the closing "$$"
        return True
    first = state.src[pos + 2:maxpos]
    k = first.find("$$")
    if k >= 0:
        latex, rest, last = first[:k], first[k + 2:], startLine
    else:
        lines = [first]
        line = startLine + 1
        rest = None
        while line < endLine:
            if not state.isEmpty(line) and state.sCount[line] < state.blkIndent:
                return False
            b, e = state.bMarks[line], state.eMarks[line]
            raw = state.src[b:e]
            strip = 0
            while strip < len(raw) and strip < state.blkIndent and raw[strip] == " ":
                strip += 1
            raw = raw[strip:]
            k = raw.find("$$")
            if k >= 0:
                lines.append(raw[:k])
                rest = raw[k + 2:]
                break
            lines.append(raw)
            line += 1
        if rest is None:
            return False
        latex, last = "\n".join(lines), line
    rest = rest.strip()
    attrs = None
    if rest:
        if not (rest.startswith("{") and rest.endswith("}")):
            return False
        attrs = parse_attrs(rest[1:-1])
        if attrs is None:
            return False
    if silent:
        return True
    tok = state.push("math_block", "math", 0)
    tok.block = True
    tok.content = latex
    tok.meta = {"attrs": attrs}
    tok.map = [startLine, last + 1]
    state.line = last + 1
    return True


def _heading_attrs(state) -> None:
    """markdown-it core rule: take a trailing {#sec:x .class} off a heading's text and keep it in the token's meta.
    """
    tokens = state.tokens
    for i, t in enumerate(tokens):
        if t.type == "heading_open" and i + 1 < len(tokens) and tokens[i + 1].type == "inline":
            text, attrs = split_trailing_attrs(tokens[i + 1].content)
            if attrs is not None:
                tokens[i + 1].content = text
                t.meta["attrs"] = attrs


def make_parser() -> MarkdownIt:
    """Build the markdown-it parser for PyReport Markdown: CommonMark + tables + strikethrough, front matter, :::
    directives (container plugin), $$ math, $math$, {=fields}, @refs and citations, ==highlight==,
    [spans]{.class} and heading attributes. HTML is off.
    """
    md = MarkdownIt("commonmark", {"html": False}).enable(["table", "strikethrough"])
    md.validateLink = S.link_ok  # also allow file: links (network shares); scripts stay refused
    front_matter_plugin(md)
    container_plugin(md, "directive", validate=lambda params, *a: bool(params.strip().split(" ", 1)[0]))
    md.block.ruler.after("fence", "math_block", rule_math_block,
                         {"alt": ["paragraph", "reference", "blockquote", "list"]})
    md.inline.ruler.before("backticks", "math_inline", rule_math_inline)
    md.inline.ruler.before("emphasis", "field", rule_field)
    md.inline.ruler.before("emphasis", "bare_ref", rule_bare_ref)
    md.inline.ruler.before("emphasis", "highlight", rule_highlight)
    md.inline.ruler.before("link", "citation_group", rule_citation_group)
    md.inline.ruler.after("link", "span", rule_span)
    md.core.ruler.after("block", "heading_attrs", _heading_attrs)
    return md


_PARSER: Optional[MarkdownIt] = None


def parser() -> MarkdownIt:
    """The shared parser (made once by make_parser)."""
    global _PARSER
    if _PARSER is None:
        _PARSER = make_parser()
    return _PARSER


# ===================================================================== tokens -> JSON

def _plain(v: Any) -> Any:
    """YAML values as JSON-compatible values (dates become ISO text)."""
    if isinstance(v, (_dt.date, _dt.datetime)):
        return v.isoformat()
    if isinstance(v, dict):
        return {str(k): _plain(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_plain(x) for x in v]
    if v is None or isinstance(v, (str, int, float, bool)):
        return v
    return str(v)


def parse_front_matter(text: str) -> Dict[str, Any]:
    """The YAML front matter as a dict of plain values; MarkdownError if it isn't valid YAML or not key: value
    pairs.
    """
    try:
        data = yaml.safe_load(text) if text.strip() else {}
    except yaml.YAMLError as exc:
        raise MarkdownError("invalid front matter: %s" % exc) from None
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise MarkdownError("the front matter must be a set of 'key: value' lines")
    return _plain(data)


class _Converter:
    """Turns markdown-it tokens into the document JSON (one instance per parse)."""
    def __init__(self, id_factory: Callable[[], str]):
        """*id_factory* makes ids for blocks that need one (new_hidden_id); warnings and the front matter are
        collected while converting.
        """
        self.id_factory = id_factory
        self.warnings: List[str] = []
        self.meta: Dict[str, Any] = {}

    # ----------------------------------------------------------------- blocks
    def blocks(self, tokens: List[Token], i: int, stop: Optional[str]) -> Tuple[List[Node], int]:
        """Convert block tokens from *i* up to the *stop* token type (or the end); returns (nodes, index after
        stop). A list from block() (a directive without content followed by text) is spliced in.
        """
        out: List[Node] = []
        while i < len(tokens):
            t = tokens[i]
            if stop is not None and t.type == stop:
                return out, i + 1
            node, i = self.block(tokens, i)
            if isinstance(node, list):        # a directive without content, followed by the text it enclosed
                out.extend(node)
            elif node is not None:
                out.append(node)
        return out, i

    def block(self, tokens: List[Token], i: int) -> Tuple[Optional[Node], int]:
        """Convert one block starting at token *i*: front matter, paragraph ([TOC] alone -> toc), heading with
        attributes, code fence, math block, horizontal rule, blockquote, list, table or directive. Returns
        (node or None, next index).
        """
        t = tokens[i]
        typ = t.type
        if typ == "front_matter":
            self.meta = parse_front_matter(t.content)
            return None, i + 1
        if typ == "paragraph_open":
            inline = tokens[i + 1]
            if inline.content.strip() == "[TOC]":
                return S.node("toc"), i + 3
            return {"type": "paragraph", "content": self.inlines(inline.children or [])}, i + 3
        if typ == "heading_open":
            attrs: Optional[Attrs] = t.meta.get("attrs") if t.meta else None
            level = int(t.tag[1])
            n = S.node("heading", self.inlines(tokens[i + 1].children or []), level=level,
                       id=attrs.id if attrs else None)
            if attrs and (attrs.classes or attrs.values):
                self.warnings.append("heading attributes other than the id are ignored: %s" % tokens[i + 1].content)
            return n, i + 3
        if typ in ("fence", "code_block"):
            return self.code(t), i + 1
        if typ == "math_block":
            attrs = t.meta.get("attrs")
            if attrs and (attrs.classes or attrs.values):
                self.warnings.append("equation attributes other than the id are ignored")
            return S.node("mathBlock", latex=t.content, id=attrs.id if attrs else None), i + 1
        if typ == "hr":
            return S.node("horizontalRule"), i + 1
        if typ == "blockquote_open":
            content, i = self.blocks(tokens, i + 1, "blockquote_close")
            return {"type": "blockquote", "content": content}, i
        if typ in ("bullet_list_open", "ordered_list_open"):
            return self.list(tokens, i)
        if typ == "table_open":
            return self.table(tokens, i)
        if typ == "container_directive_open":
            return self.directive(tokens, i)
        if typ in ("html_block",):  # html is disabled; keep the text
            return {"type": "paragraph", "content": [S.text(t.content.strip())]}, i + 1
        raise MarkdownError("unexpected %s at line %s" % (typ, (t.map or [0])[0] + 1))

    def code(self, t: Token) -> Node:
        """A fenced code block as a codeBlock node: language and {#code:x show=... caption=...} attributes from
        the info string.
        """
        info = (t.info or "").strip() if t.type == "fence" else ""
        language, attrs = "", None
        if info:
            if info.startswith("{"):
                body = info
            else:
                language, _, body = info.partition(" ")
                body = body.strip()
            if body:
                if body.startswith("{") and body.endswith("}"):
                    attrs = parse_attrs(body[1:-1])
                if attrs is None:
                    self.warnings.append("ignored code block info %r" % body)
        values = dict(attrs.values) if attrs else {}
        show = values.pop("show", None)
        if show is not None and show not in S.SHOW_VALUES:
            self.warnings.append("unknown show=%s (use one of %s)" % (show, ", ".join(S.SHOW_VALUES)))
            show = None
        caption = values.pop("caption", None)
        if attrs and attrs.classes:
            values["class"] = " ".join(attrs.classes)
        code = t.content[:-1] if t.content.endswith("\n") else t.content
        n = S.node("codeBlock", [S.text(code)] if code else None, id=attrs.id if attrs else None,
                   language=language, show=show, caption=caption, extra=values)
        if not code:
            n.pop("content", None)
        return n

    def list(self, tokens: List[Token], i: int) -> Tuple[Node, int]:
        """A bullet or numbered list (task lists for - [ ] / - [x] items), with its start number and whether it
        is tight.
        """
        t = tokens[i]
        close = "bullet_list_close" if t.type == "bullet_list_open" else "ordered_list_close"
        items: List[List[Node]] = []
        tight = True
        task_flags: List[Optional[bool]] = []
        i += 1
        while tokens[i].type != close:
            assert tokens[i].type == "list_item_open"
            # a list is tight when the paragraphs directly in its items are hidden
            j = i + 1
            item_level = tokens[i].level + 1
            k = j
            while tokens[k].type != "list_item_close" or tokens[k].level != tokens[i].level:
                if tokens[k].type == "paragraph_open" and tokens[k].level == item_level and not tokens[k].hidden:
                    tight = False
                k += 1
            flag = None
            if j + 1 < len(tokens) and tokens[j].type == "paragraph_open":
                raw = tokens[j + 1].content
                m = re.match(r"\[([ xX])\](?:[ \t]+|$)", raw)
                if m:
                    flag = m.group(1) != " "
            content, i = self.blocks(tokens, i + 1, "list_item_close")
            items.append(content)
            task_flags.append(flag)
        i += 1
        is_task = t.type == "bullet_list_open" and items and all(f is not None for f in task_flags)
        if is_task:
            out_items = []
            for content, flag in zip(items, task_flags):
                first = content[0]
                first["content"] = self._strip_task_marker(first.get("content") or [])
                if not first["content"]:
                    first.pop("content")
                    content = content[1:]
                out_items.append({"type": "taskItem", "attrs": {"checked": bool(flag)}, "content": content})
            n = {"type": "taskList", "attrs": {"tight": tight}, "content": out_items}
        elif t.type == "bullet_list_open":
            n = {"type": "bulletList", "attrs": {"tight": tight},
                 "content": [{"type": "listItem", "content": c} for c in items]}
        else:
            raw_start = t.attrGet("start")
            start = int(raw_start) if raw_start is not None else 1
            n = {"type": "orderedList", "attrs": {"start": start, "tight": tight},
                 "content": [{"type": "listItem", "content": c} for c in items]}
        for item in n["content"]:
            if not item["content"]:
                item.pop("content")
        return n, i

    @staticmethod
    def _strip_task_marker(content: List[Node]) -> List[Node]:
        """Remove the [ ] / [x] marker from a task list item's first text."""
        if content and content[0]["type"] == "text" and not content[0].get("marks"):
            m = re.match(r"\[([ xX])\][ \t]*", content[0]["text"])
            if m:
                rest = content[0]["text"][m.end():]
                return ([dict(content[0], text=rest)] if rest else []) + content[1:]
        return content

    def table(self, tokens: List[Token], i: int) -> Tuple[Node, int]:
        """A pipe table as a table node: header row, body rows, column alignment."""
        rows: List[Node] = []
        i += 1
        in_head = False
        cells: List[Node] = []
        while tokens[i].type != "table_close":
            t = tokens[i]
            if t.type == "thead_open":
                in_head = True
            elif t.type == "thead_close":
                in_head = False
            elif t.type == "tr_open":
                cells = []
            elif t.type == "tr_close":
                rows.append({"type": "tableRow", "content": cells})
            elif t.type in ("th_open", "td_open"):
                style = t.attrGet("style") or ""
                m = re.search(r"text-align:(left|center|right)", str(style))
                align = m.group(1) if m else None
                inline = tokens[i + 1]
                para: Node = {"type": "paragraph"}
                inl = self.inlines(inline.children or [])
                if inl:
                    para["content"] = inl
                cells.append({"type": "tableHeader" if in_head else "tableCell", "attrs": {"align": align},
                              "content": [para]})
                i += 2  # skip inline and close
            i += 1
        # GFM tables may have short body rows; pad them
        width = len(rows[0]["content"]) if rows else 0
        for row in rows[1:]:
            while len(row["content"]) < width:
                row["content"].append({"type": "tableCell", "attrs": {"align": None},
                                       "content": [{"type": "paragraph"}]})
            del row["content"][width:]
        return {"type": "table", "content": rows}, i + 1

    # ----------------------------------------------------------------- directives
    def directive(self, tokens: List[Token], i: int) -> Tuple[Node, int]:
        """A ::: name {attrs} ... ::: block: a known directive (figure, grid, table, sheet, measurement,
        bibliography, pagebreak) becomes its node, anything else a generic directive node (toc, figures,
        tables, appendices ...). For directives that hold nothing (EMPTY_DIRECTIVES), text wrongly inside (a
        missing :::) is kept after them, with a warning.
        """
        t = tokens[i]
        info = (t.info or "").strip()
        name, _, rest = info.partition(" ")
        rest = rest.strip()
        attrs = Attrs()
        if rest:
            parsed = parse_attrs(rest[1:-1]) if rest.startswith("{") and rest.endswith("}") else None
            if parsed is None:
                self.warnings.append("ignored directive arguments %r" % rest)
            else:
                attrs = parsed
        content, i = self.blocks(tokens, i + 1, "container_directive_close")
        if name.lower() in EMPTY_DIRECTIVES and content:
            # "::: toc" with no ":::" right after it: the container runs to the next ":::" (or the end of the
            # report). These directives hold nothing, so the text stays in the report after them.
            self.warnings.append("'::: %s' should be closed with ':::' on the next line; the text after it is "
                                 "kept as normal text" % name)
            n = self.directive_node(name, attrs, [])
            return [n] + content, i
        return self.directive_node(name, attrs, content), i

    def directive_node(self, name: str, attrs: Attrs, content: List[Node]):
        """The node for a directive: known_directive's, or a generic directive node with name, id, classes and
        values.
        """
        n = self.known_directive(name, attrs, content)
        if n is None:
            n = S.node("directive", content or None, name=name, id=attrs.id, classes=list(attrs.classes),
                       values=dict(attrs.values))
            if not content:
                n.pop("content", None)
        return n

    @staticmethod
    def _caption(blocks: List[Node]) -> Optional[List[Node]]:
        """[] for no caption, [caption] for one paragraph, None if the blocks are not a caption."""
        if not blocks:
            return []
        if len(blocks) == 1 and blocks[0]["type"] == "paragraph":
            return [{"type": "caption", "content": blocks[0].get("content") or []}]
        return None

    @staticmethod
    def _images_then_caption(inl: List[Node], single: bool):
        """Split ``![a](x){width=..} ![b](y) caption text`` into (images, image attrs, caption inlines).

        None if the paragraph does not start with images.  Only the single
        image of a figure may carry ``{width=...}``.
        """
        images: List[Dict[str, str]] = []
        img_attrs: Dict[str, str] = {}
        k = 0
        while k < len(inl):
            x = inl[k]
            if x["type"] == "image" and not x.get("marks"):
                if single and images:
                    break
                width = (x.get("attrs") or {}).get("width")
                if width:
                    if not single:
                        return None   # the pictures of a grid share its width: {width=} is not for one of them
                    img_attrs = {"width": width}
                images.append({"src": x["attrs"]["src"], "caption": x["attrs"]["alt"]})
                k += 1
                continue
            if x["type"] == "text" and not x.get("marks") and images:
                txt = x["text"]
                stripped = txt.lstrip()
                if single and len(images) == 1 and not img_attrs and stripped.startswith("{") and txt[:1] == "{":
                    close = stripped.find("}")
                    parsed = parse_attrs(stripped[1:close]) if close > 0 else None
                    if parsed is not None and not parsed.id and not parsed.classes and not set(parsed.values) - {"width"}:
                        img_attrs = parsed.values
                        remainder = stripped[close + 1:]
                        if remainder.strip():
                            inl = inl[:k] + [dict(x, text=remainder.lstrip())] + inl[k + 1:]
                            break
                        k += 1
                        continue
                if not txt.strip():
                    k += 1
                    continue
            break
        if not images:
            return None
        rest = S.normalize_inlines(inl[k:])
        return images, img_attrs, rest

    def known_directive(self, name: str, attrs: Attrs, content: List[Node]) -> Optional[Node]:
        """The node for a known directive if its content has the right form (figure: one picture and a caption;
        grid: pictures and a caption; table: a pipe table and a caption; measurement: a table with roles;
        sheet: a workbook range), else None (it then stays a generic directive).
        """
        if name not in KNOWN_DIRECTIVES or attrs.classes:
            return None
        v = dict(attrs.values)
        if name in ("bibliography", "pagebreak"):
            if content or attrs.id or v:
                return None
            return S.node("bibliography" if name == "bibliography" else "pageBreak")
        if name in ("figure", "grid"):
            if not content or content[0]["type"] != "paragraph":
                return None
            split = self._images_then_caption(content[0].get("content") or [], name == "figure")
            if split is None:
                return None
            images, img_attrs, rest = split
            # the caption is either the rest of the image paragraph or the next paragraph
            if rest:
                if len(content) > 1:
                    return None
                cap = [{"type": "caption", "content": rest}]
            else:
                cap = self._caption(content[1:])
                if cap is None:
                    return None
            if name == "figure":
                if v or len(images) != 1:
                    return None
                n = S.node("figure", cap or None, id=attrs.id, src=images[0]["src"], alt=images[0]["caption"],
                           width=img_attrs.get("width"))
            else:
                cols = v.pop("cols", "2")
                if v or not cols.isdigit() or not 1 <= int(cols) <= 6:
                    return None
                n = S.node("gridFigure", cap or None, id=attrs.id, cols=int(cols), images=images)
            if not cap:
                n.pop("content", None)
            return n
        if name == "sheet":
            src = v.pop("src", None)
            rng = v.pop("range", None)
            as_ = v.pop("as", "table")
            cap = self._caption(content)
            if not src or as_ not in S.SHEET_AS or cap is None:
                return None
            n = S.node("sheetFigure", cap or None, id=attrs.id, src=src, range=rng, extra=v, **{"as": as_})
            if not cap:
                n.pop("content", None)
            return n
        if name in ("table", "measurement"):
            if not content or content[0]["type"] != "table":
                return None
            cap = self._caption(content[1:])
            if cap is None:
                return None
            if name == "table":
                if v:
                    return None
                return S.node("tableFigure", [content[0]] + cap, id=attrs.id)
            mode = v.pop("mode", "record")
            if mode not in S.MEASUREMENT_MODES:
                return None
            return S.node("measurementTable", [content[0]] + cap, id=attrs.id, mode=mode, extra=v)
        return None

    # ----------------------------------------------------------------- inline
    def inlines(self, tokens: List[Token]) -> List[Node]:
        """Convert inline tokens into inline nodes with marks (bold, italic, code, strike, link, highlight,
        spans), images, math, fields, refs, citations and hard breaks.
        """
        out: List[Node] = []
        marks: List[Node] = []

        def push(n: Node) -> None:
            """Add an inline node, carrying the marks that are open."""
            if marks and n["type"] != "hardBreak":
                n["marks"] = [dict(m) for m in marks]
            out.append(n)

        def pop(kind: str) -> None:
            """Close the innermost open mark of type *kind*."""
            for k in range(len(marks) - 1, -1, -1):
                if marks[k]["type"] == kind:
                    del marks[k]
                    return

        span_stack: List[List[str]] = []
        for t in tokens:
            typ = t.type
            if typ in ("text", "text_special"):
                if t.content:
                    push(S.text(t.content))
            elif typ == "softbreak":
                push(S.text(" "))
            elif typ == "hardbreak":
                push({"type": "hardBreak"})
            elif typ == "code_inline":
                n = S.text(t.content)
                push(n)
                n["marks"] = (n.get("marks") or []) + [{"type": "code"}]
            elif typ == "strong_open":
                marks.append({"type": "bold"})
            elif typ == "strong_close":
                pop("bold")
            elif typ == "em_open":
                marks.append({"type": "italic"})
            elif typ == "em_close":
                pop("italic")
            elif typ == "s_open":
                marks.append({"type": "strike"})
            elif typ == "s_close":
                pop("strike")
            elif typ == "highlight_open":
                marks.append({"type": "highlight"})
            elif typ == "highlight_close":
                pop("highlight")
            elif typ == "link_open":
                marks.append({"type": "link", "attrs": {"href": t.attrGet("href") or "",
                                                        "title": t.attrGet("title") or None}})
            elif typ == "link_close":
                pop("link")
            elif typ == "span_open":
                kinds = [SPAN_CLASSES[c] for c in t.meta["classes"]]
                span_stack.append(kinds)
                for k in kinds:
                    marks.append({"type": k})
            elif typ == "span_close":
                for k in span_stack.pop() if span_stack else []:
                    pop(k)
            elif typ == "image":
                push(S.node("image", src=t.attrGet("src") or "", alt=_alt_text(t),
                            title=t.attrGet("title") or None))
            elif typ == "math_inline":
                push(S.node("mathInline", latex=t.content))
            elif typ == "field":
                push(S.node("field", expr=t.meta["expr"], format=t.meta["format"]))
            elif typ == "citation":
                push(S.node("citation", items=t.meta["items"], inText=t.meta["inText"]))
            elif typ == "crossref":
                push(S.node("crossRef", target=t.meta["target"], form=t.meta["form"]))
            else:
                raise MarkdownError("unexpected inline %s" % typ)
        return _image_widths(out)


# ===================================================================== ids

def assign_ids(d: Node, id_factory: Callable[[], str] = new_hidden_id) -> List[str]:
    """Give every data block an id and make ids unique. Returns warnings."""
    warnings = []
    seen = set()
    for n in S.walk(d):
        if n["type"] not in S.ID_BLOCKS:
            continue
        a = n.setdefault("attrs", {})
        cur = a.get("id")
        if cur and cur in seen:
            warnings.append("duplicate id %s: the later block got a new id" % cur)
            cur = None
        if cur is None and n["type"] in S.DATA_BLOCKS:
            cur = id_factory()
            while cur in seen:
                cur = id_factory()
        a["id"] = cur
        if cur:
            seen.add(cur)
    return warnings


def parse(source: str, id_factory: Callable[[], str] = new_hidden_id, ids: bool = True) -> ParseResult:
    """Parse PyReport Markdown.  With *ids*, data blocks without an id get a hidden one."""
    tokens = parser().parse(source.replace("\r\n", "\n").replace("\r", "\n"))
    conv = _Converter(id_factory)
    content, _ = conv.blocks(tokens, 0, None)
    d = S.normalize({"type": "doc", "content": content})
    warnings = list(conv.warnings)
    if ids:
        warnings += assign_ids(d, id_factory)
    return ParseResult(conv.meta, d, warnings)


def _image_widths(inl: List[Node]) -> List[Node]:
    """``![](a.png){width=1cm}``: the {width=...} right after a picture becomes the picture's width instead of
    text (only width; anything else stays text).
    """
    out: List[Node] = []
    for x in inl:
        prev = out[-1] if out else None
        if (prev is not None and prev["type"] == "image" and not (prev.get("attrs") or {}).get("width")
                and x["type"] == "text" and x["text"].startswith("{") and x.get("marks") == prev.get("marks")):
            close = x["text"].find("}")
            parsed = parse_attrs(x["text"][1:close]) if close > 0 else None
            if parsed is not None and not parsed.id and not parsed.classes and set(parsed.values) == {"width"}:
                prev["attrs"]["width"] = parsed.values["width"]
                rest = x["text"][close + 1:]
                if rest:
                    out.append(dict(x, text=rest))
                continue
        out.append(x)
    return out


def caption_inlines(text: str) -> List[Node]:
    """A caption written as one line of text (a code block's caption=, a notebook's #| caption:) as inline
    nodes: emphasis, code, math, references (@fig:x) and citations work as in a paragraph. Text that is not
    a single paragraph (a list marker, a heading mark) stays plain text.
    """
    if not text or not text.strip():
        return []
    try:
        d = parse(text, ids=False).doc
    except Exception:  # anything the parser refuses stays as it was typed
        return [S.text(text)]
    blocks = d.get("content") or []
    if len(blocks) != 1 or blocks[0]["type"] != "paragraph":
        return [S.text(text)]
    return blocks[0].get("content") or []


def _alt_text(t: Token) -> str:
    """Plain text of an image description (what a renderer puts in alt=)."""
    out = []

    def walk(tokens):
        """Collect the plain text of an image's alt tokens (math as $...$)."""
        for c in tokens or []:
            if c.type in ("text", "text_special", "code_inline"):
                out.append(c.content)
            elif c.type in ("softbreak", "hardbreak"):
                out.append(" ")
            elif c.type == "image":
                walk(c.children)
            elif c.type == "math_inline":
                out.append("$" + c.content + "$")
    walk(t.children)
    return "".join(out)


def _span_attrs_at(src: str, pos: int) -> Optional[Attrs]:
    """Span attributes ``{.bold ...}`` starting at *pos*, or None."""
    if not src.startswith("{", pos):
        return None
    close = src.find("}", pos)
    if close < 0:
        return None
    attrs = parse_attrs(src[pos + 1:close])
    if attrs is None or attrs.id or attrs.values or not attrs.classes or any(c not in SPAN_CLASSES for c in attrs.classes):
        return None
    return attrs
