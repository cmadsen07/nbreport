"""Document structure: numbering, table of contents, citations, problems.

Everything the editor shows that depends on the whole document is computed
here and sent as one ``structure`` message:

* ``numbering``  label -> text a cross-reference shows ("Figure 3", "Section 1.2", "(4)")
* ``numbers``    label -> the bare number ("3", "1.2", "4") for ``@x[number]``
* ``captions``   block id -> caption prefix ("Figure 3") for numbered blocks
* ``ordinal``    caption prefixes of all CAPTIONABLE blocks in document order (None:
                 not numbered); the editor matches them by position, so blocks
                 without an id get their number too
* ``toc``        [{level, number, text, index}] (appendix headings: number "A", "A.1")
* ``appendices`` label -> heading level, for labels of headings in the appendices
* ``citations``  key -> citation number (IEEE-style: order of first citation)
* ``bibliography`` [{key, number, text, known}]
* ``labels``     [{id, text, kind, preview}] for the @ menu
* ``references`` [{key, text}] for the @ menu
* ``measurements`` block id -> verdicts of a measurement table (model/measure.py)
* ``verdict``    the document's measurement verdict: PASS, FAIL, INCOMPLETE or ""
* ``problems``   [{kind, message, index}] (index: top-level block)

The export (M5) uses its template profile's formats and Word fields; the
formats here are the defaults the template profile overrides.
"""

from __future__ import annotations

import html
import re
from typing import Any, Dict, Iterable, List, Optional, Tuple

from . import schema as S
from .attrs import LABEL_PREFIXES, is_label

Node = Dict[str, Any]

KIND_NAMES = {"fig": "Figure", "tbl": "Table", "eq": "Equation", "code": "Listing", "sec": "Section"}
DEFAULT_FORMATS = {"fig": "Figure {n}", "tbl": "Table {n}", "eq": "({n})", "code": "Listing {n}", "sec": "Section {n}",
                   "appendix": "Appendix {n}"}


# ``::: toc`` / ``::: figures`` / ``::: tables`` (generic directives): the contents and the lists of figures,
# tables and listings, as Word TOC fields in the export
LIST_DIRECTIVES = {"toc": "toc", "contents": "toc", "figures": "fig", "list-of-figures": "fig", "tables": "tbl",
                   "list-of-tables": "tbl", "listings": "code", "list-of-listings": "code"}


def appendix_letter(k: int) -> str:
    """1 -> A, 26 -> Z, 27 -> AA (Word's upperLetter style)."""
    if k <= 0:
        return "0"
    return chr(64 + (k - 1) % 26 + 1) * ((k - 1) // 26 + 1)


def is_appendices_marker(n: Node) -> bool:
    """``::: appendices`` (a generic directive): the level-1 headings after it are appendices."""
    return n.get("type") == "directive" and str(S.attrs_of(n).get("name", "")).lower() in ("appendices", "appendix")

CAPTIONABLE = ("codeBlock", "mathBlock", "figure", "gridFigure", "sheetFigure", "tableFigure", "measurementTable")
_CAPTIONED_FIG = ("figure", "gridFigure")
_CAPTIONED_TBL = ("tableFigure", "measurementTable")


def plain(content: Optional[List[Node]]) -> str:
    """Inline content as plain text (math as $...$, fields as {=...}, refs as @label, citations as [key]); used for
    captions, the contents and tooltips.
    """
    out = []
    for n in content or []:
        t = n["type"]
        if t == "text":
            out.append(n["text"])
        elif t == "mathInline":
            out.append("$" + S.attrs_of(n)["latex"] + "$")
        elif t == "hardBreak":
            out.append(" ")
        elif t == "field":
            out.append("{=" + S.attrs_of(n)["expr"] + "}")
        elif t == "crossRef":
            out.append("@" + S.attrs_of(n)["target"])
        elif t == "citation":
            out.append("[" + "; ".join(i["key"] for i in S.attrs_of(n)["items"]) + "]")
    return " ".join("".join(out).split())


def _caption_text(n: Node) -> str:
    """The caption text of a figure/table/grid (its caption child) or a code block (its caption attribute)."""
    cap = next((c for c in n.get("content") or [] if c.get("type") == "caption"), None)
    if cap is not None:
        return plain(cap.get("content"))
    if n["type"] == "codeBlock":
        return S.attrs_of(n).get("caption") or ""
    return ""


def kind_of(n: Node) -> Optional[str]:
    """Which sequence a block is numbered in, or None.

    A label decides (``fig:``, ``tbl:``, ``eq:``, ``code:``); without one,
    captioned figures and tables are still numbered, as Word would.
    """
    a = S.attrs_of(n)
    label = a.get("id")
    t = n["type"]
    if t == "heading":
        return "sec"
    if is_label(label):
        prefix = label.split(":", 1)[0]
        if prefix == "sec":
            return None  # "sec:" only labels headings
        if t == "codeBlock" and prefix == "code":
            return "code"
        return prefix if prefix in LABEL_PREFIXES else None
    if t in _CAPTIONED_FIG and _caption_text(n):
        return "fig"
    if t in _CAPTIONED_TBL and _caption_text(n):
        return "tbl"
    if t == "sheetFigure" and _caption_text(n):
        return "tbl" if a.get("as") == "table" else "fig"
    return None


def _walk_top(doc: Node) -> Iterable[Tuple[int, Node]]:
    """(index of the top-level block, node) for every node in the document."""
    from .markdown_in import caption_inlines

    for i, b in enumerate(doc.get("content") or []):
        for n in S.walk(b):
            yield i, n
            if n["type"] == "codeBlock" and S.attrs_of(n).get("caption"):
                # a code block's caption is text with Markdown in it: its references and citations count too
                for c in caption_inlines(S.attrs_of(n)["caption"]):
                    yield from ((i, m) for m in S.walk(c))


# ----------------------------------------------------------------------- references

def _year(item: Dict[str, Any]) -> str:
    """The year of a CSL item (issued date-parts, or a year field), as text."""
    issued = item.get("issued") or {}
    parts = issued.get("date-parts") if isinstance(issued, dict) else None
    if parts and parts[0]:
        return str(parts[0][0])
    return str(item.get("year") or "")


def _names(item: Dict[str, Any], key: str = "author") -> List[str]:
    """The authors (or editors) of a CSL item as "J. Smith" (initials, family name); literal names as they are."""
    out = []
    for p in item.get(key) or []:
        if not isinstance(p, dict):
            continue
        if p.get("literal"):
            out.append(str(p["literal"]))
        else:
            family, given = str(p.get("family") or ""), str(p.get("given") or "")
            initials = " ".join(g[0] + "." for g in given.replace("-", " ").split() if g)
            out.append((initials + " " + family).strip())
    return out


def short_author(item: Dict[str, Any]) -> str:
    """"Smith", "Smith and Jones", "Smith et al." for in-text citations."""
    people = [p for p in item.get("author") or [] if isinstance(p, dict)]
    fam = [str(p.get("family") or p.get("literal") or "") for p in people]
    if not fam:
        return ""
    if len(fam) == 1:
        return fam[0]
    if len(fam) == 2:
        return fam[0] + " and " + fam[1]
    return fam[0] + " et al."


def short_reference(item: Dict[str, Any]) -> str:
    """"Smith et al. 2020, Title" for menus."""
    names = _names(item)
    who = ""
    if names:
        family = (item.get("author") or [{}])[0]
        who = str(family.get("family") or family.get("literal") or names[0])
        if len(names) > 1:
            who += " et al."
    title = str(item.get("title") or "")
    bits = [b for b in (who, _year(item)) if b]
    return (" ".join(bits) + (", " if bits and title else "") + title).strip() or str(item.get("id"))


def reference_text(item: Dict[str, Any]) -> str:
    """An IEEE-like reference line (the export formats with the template's CSL style)."""
    names = _names(item)
    who = ", ".join(names[:-1]) + " and " + names[-1] if len(names) > 1 else (names[0] if names else "")
    parts = []
    if who:
        parts.append(who)
    title = str(item.get("title") or "")
    container = str(item.get("container-title") or "")
    kind = item.get("type") or ""
    if title:
        parts.append("“%s”" % title if container or kind in ("article-journal", "paper-conference", "chapter")
                     else title)
    if container:
        parts.append(container)
    journal = kind in ("article-journal", "article-magazine", "paper-conference", "chapter")
    keys = ("volume", "number") if journal else ("number", "version", "edition", "volume")
    for key in keys + ("publisher", "publisher-place"):
        value = str(item.get(key) or "").strip()
        if not value:
            continue
        if key == "number" and journal:
            value = "no. " + value
        elif key == "version" and not value.lower().startswith(("rev", "v")):
            value = "rev. " + value
        elif key == "edition" and value.isdigit():
            n = int(value)
            value = value + ("th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")) + " ed."
        elif key == "volume":
            value = "vol. " + value
        parts.append(value)
    if _year(item):
        parts.append(_year(item))
    if item.get("page"):
        parts.append("pp. " + re.sub(r"(?<=\w)\s*-{1,2}\s*(?=\w)", "\u2013", str(item["page"])))  # 419–422
    text = ", ".join(parts)
    text += "" if text.endswith(".") else "."   # "4th ed." already ends with one
    if item.get("note"):
        text += " " + str(item["note"]).rstrip(".") + "."
    if item.get("URL"):
        text += " " + str(item["URL"])
    return text


# ----------------------------------------------------------------------- structure

def structure(doc: Node, library: Optional[List[Dict[str, Any]]] = None,
              formats: Optional[Dict[str, str]] = None, chapter_numbers: bool = False,
              field_value=None) -> Dict[str, Any]:
    """Number everything in a document and resolve what refers to it: the single source of the numbers.

    Headings are numbered 1, 1.1 … (Appendix A, A.1 … after ``::: appendices``); figures, tables, equations
    and listings get "Figure 1" … (per chapter with *chapter_numbers*, "Figure 2-1"); *formats* overrides the
    words and patterns (DEFAULT_FORMATS). Citations are numbered in order of first use and looked up in
    *library* (CSL items). *field_value(field node) -> str | None* gives fields' last values (measured cells
    may be fields).

    Returns a dict: ``numbering`` (label -> "Figure 1"), ``numbers`` (label -> "1"), ``captions``, ``ordinal``
    (per top-level block), ``toc`` (headings), ``labels``, ``citations`` (key -> "1"), ``bibliography``
    (cited entries in order), ``references`` and ``authors`` (all of the library), ``measurements`` and
    ``verdict``, ``appendices`` (label -> letter index) and ``problems`` (unknown labels, citations not in the
    library, duplicate labels, failed measurements). The Word export, the editor and the VS Code extension's
    numbering.js follow the same rules.
    """
    from .measure import evaluate, overall
    fmts = dict(DEFAULT_FORMATS)
    fmts.update(formats or {})
    lib = {str(it.get("id")): it for it in library or [] if isinstance(it, dict) and it.get("id")}

    heading = [0] * 6
    seq: Dict[str, int] = {}
    numbering: Dict[str, str] = {}
    numbers: Dict[str, str] = {}
    captions: Dict[str, str] = {}
    toc: List[Dict[str, Any]] = []
    labels: List[Dict[str, Any]] = []
    cite_order: List[str] = []
    problems: List[Dict[str, Any]] = []
    refs: List[Tuple[int, str]] = []
    ordinal: List[Optional[str]] = []
    appendix = False
    appendices: Dict[str, int] = {}

    def chapter_no() -> str:
        """The current chapter's number: "3", or the appendix letter after ::: appendices."""
        return appendix_letter(heading[0]) if appendix else str(heading[0])

    for index, n in _walk_top(doc):
        t = n["type"]
        if is_appendices_marker(n):
            appendix = True
            heading = [0] * 6
            if chapter_numbers:
                seq = {k: 0 for k in seq}
            continue
        if t == "heading":
            level = S.attrs_of(n)["level"]
            heading[level - 1] += 1
            for k in range(level, 6):
                heading[k] = 0
            if level == 1 and chapter_numbers:
                seq = {k: 0 for k in seq}
            number = ".".join([chapter_no()] + [str(c) for c in heading[1:level]])
            text = plain(n.get("content"))
            toc.append({"level": level, "number": number, "text": text, "index": index})
            label = S.attrs_of(n).get("id")
            if is_label(label):
                fmt = (fmts.get("appendix") or "Appendix {n}") if appendix else fmts["sec"]
                numbering[label] = fmt.format(n=number, chapter=chapter_no())
                if appendix:
                    appendices[label] = level
                numbers[label] = number
                labels.append({"id": label, "text": numbering[label], "kind": "Section", "preview": text})
            continue
        if t in S.INLINES:
            a = S.attrs_of(n)
            if t == "crossRef":
                refs.append((index, a["target"]))
            elif t == "citation":
                for it in a["items"]:
                    if it["key"] not in cite_order:
                        cite_order.append(it["key"])
            continue
        kind = kind_of(n)
        if kind is None or kind == "sec":
            if t in CAPTIONABLE:
                ordinal.append(None)
            continue
        seq[kind] = seq.get(kind, 0) + 1
        k = seq[kind]
        number = "%s.%d" % (chapter_no(), k) if chapter_numbers and heading[0] else str(k)
        text = fmts[kind].format(n=number, chapter=chapter_no())
        a = S.attrs_of(n)
        bid = a.get("id")
        if t in CAPTIONABLE:
            ordinal.append(text)
        if bid:
            captions[bid] = text
        if is_label(bid):
            numbering[bid] = text
            numbers[bid] = number
            preview = _caption_text(n) or (a.get("latex", "")[:60] if t == "mathBlock" else "")
            labels.append({"id": bid, "text": text, "kind": KIND_NAMES[kind], "preview": preview})
            if t == "gridFigure":  # sub-figures: @fig:pcb.a -> "Figure 3a"
                for k, im in enumerate(a.get("images") or []):
                    letter = chr(97 + k)
                    sub = "%s.%s" % (bid, letter)
                    numbering[sub] = text + letter
                    numbers[sub] = number + letter
                    labels.append({"id": sub, "text": text + letter, "kind": "Figure", "preview": im.get("caption", "")})

    for index, target in refs:
        if target not in numbering:
            problems.append({"kind": "reference", "index": index,
                             "message": "@%s does not point at a numbered block (no such label)" % target})
    citations = {key: str(k + 1) for k, key in enumerate(cite_order)}
    bibliography = []
    for key in cite_order:
        item = lib.get(key)
        bibliography.append({"key": key, "number": citations[key], "known": item is not None,
                             "text": reference_text(item) if item else "%s (not in the reference list)" % key})
    for index, n in _walk_top(doc):
        if n["type"] == "citation":
            for it in S.attrs_of(n)["items"]:
                if it["key"] not in lib:
                    problems.append({"kind": "citation", "index": index,
                                     "message": "citation [%s] is not in the reference list" % it["key"]})
    measurements: Dict[str, Any] = {}
    for index, n in _walk_top(doc):
        if n["type"] == "measurementTable" and S.attrs_of(n).get("id"):
            m = evaluate(n, field_value or (lambda f: None))
            measurements[S.attrs_of(n)["id"]] = m
            if m["failed"]:
                bid = S.attrs_of(n)["id"]
                problems.append({"kind": "measurement", "index": index,
                                 "message": "%s: %s" % (bid if is_label(bid) else "a measurement table", m["summary"])})
    references = [{"key": key, "text": short_reference(it)} for key, it in lib.items()]
    authors = {key: short_author(it) for key, it in lib.items()}
    return {"numbering": numbering, "numbers": numbers, "captions": captions, "ordinal": ordinal, "toc": toc,
            "citations": citations, "bibliography": bibliography, "labels": labels, "references": references,
            "authors": authors, "measurements": measurements, "appendices": appendices, "verdict": overall(list(measurements.values())),
            "problems": problems}


def bibliography_html(entries: List[Dict[str, Any]]) -> str:
    """The bibliography entries as HTML for the PyReport editor ([n] text; unknown keys marked)."""
    return "".join('<div class="pr-bib-entry%s"><span class="pr-bib-n">[%s]</span> %s</div>'
                   % ("" if e["known"] else " pr-bib-missing", html.escape(e["number"]), html.escape(e["text"]))
                   for e in entries)
