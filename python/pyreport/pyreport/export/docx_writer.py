"""DOCX export through a Word template (SPEC §10.1).

The template is opened as it is (styles, numbering, headers, footers, title
page and sections stay), content controls and properties are filled from the
front matter, the revision table from ``revisions``, and the body is written
at the body content control (or bookmark, or the end).

Numbers are real Word fields: captions are ``SEQ`` fields (``STYLEREF`` for
chapter numbers) inside ``_Ref`` bookmarks, cross-references are ``REF`` /
``PAGEREF`` fields, the table of contents is a ``TOC`` field.  Cached field
results are PyReport's own numbering, so the document reads right even before
Word updates the fields (it does on open, and the PDF route does it first).
"""

from __future__ import annotations

import copy
import hashlib
import io
import os
import re
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Tuple

from lxml import etree

from pyreport.model import schema as S
from pyreport.model.attrs import is_label
from pyreport.model.markdown_in import caption_inlines
from pyreport.model.structure import (CAPTIONABLE, LIST_DIRECTIVES, appendix_letter, is_appendices_marker, kind_of,
                                      plain, structure)

from .profile import NS, W, Profile, ProfileError, template_bytes_as_docx

M = "http://schemas.openxmlformats.org/officeDocument/2006/math"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"
SEQ_NAMES = {"fig": "Figure", "tbl": "Table", "eq": "Equation", "code": "Listing"}
MML2OMML_CANDIDATES = [
    r"C:\Program Files\Microsoft Office\root\Office16\MML2OMML.XSL",
    r"C:\Program Files (x86)\Microsoft Office\root\Office16\MML2OMML.XSL",
    r"C:\Program Files\Microsoft Office\Office16\MML2OMML.XSL",
    r"C:\Program Files (x86)\Microsoft Office\Office16\MML2OMML.XSL",
]


def w(tag: str) -> str:
    """The Clark name of a w: tag, for lxml."""
    return "{%s}%s" % (W, tag)


def el(tag: str, *children, **attrs) -> etree._Element:
    """``el("p")`` -> <w:p>; attributes become w: attributes."""
    ns = M if tag.startswith("m:") else W
    e = etree.Element("{%s}%s" % (ns, tag.split(":")[-1]))
    for k, v in attrs.items():
        e.set("{%s}%s" % (ns, k), str(v))
    for c in children:
        if c is not None:
            e.append(c)
    return e


_EMU_PER = {"cm": 360000, "mm": 36000, "in": 914400, "pt": 12700, "px": 9525}


def width_emu(width: str, text_width: int) -> Optional[int]:
    """A picture width ("70%", "1cm", "25mm", "2in", "72pt", "300px") in EMU; None if it isn't one."""
    m = re.match(r"^\s*(\d+(?:\.\d*)?|\.\d+)\s*(%|cm|mm|in|pt|px)\s*$", str(width or ""))
    if not m:
        return None
    value, unit = float(m.group(1)), m.group(2)
    emu = text_width * value / 100 if unit == "%" else value * _EMU_PER[unit]
    return int(emu) if emu >= 1 else None


# ----------------------------------------------------------------------- log

@dataclass
class ExportLog:
    """The messages of one export: (level, message) with level info, warning or error.

    Errors mean the document is wrong (a reference to no label, a citation not in the list, a required field
    empty, a picture missing); the document is still written, with the problem visible in it (e.g. "@fig:x"),
    and nbreport prints the messages.
    """
    entries: List[Tuple[str, str]] = field(default_factory=list)  # (level, message): info | warning | error

    def info(self, msg: str) -> None:
        """Record an info message."""
        self.entries.append(("info", msg))

    def warn(self, msg: str) -> None:
        """Record a warning (each text once)."""
        if ("warning", msg) not in self.entries:
            self.entries.append(("warning", msg))

    def error(self, msg: str) -> None:
        """Record an error (each text once)."""
        if ("error", msg) not in self.entries:
            self.entries.append(("error", msg))

    @property
    def errors(self) -> List[str]:
        """The error messages."""
        return [m for lv, m in self.entries if lv == "error"]

    @property
    def warnings(self) -> List[str]:
        """The warning messages."""
        return [m for lv, m in self.entries if lv == "warning"]

    def text(self) -> str:
        """All messages as "LEVEL: message" lines."""
        return "\n".join("%s: %s" % (lv.upper(), m) for lv, m in self.entries)


class ExportError(Exception):
    """The export could not be done at all (template missing or unreadable, file can't be written); *log* holds the
    messages so far.
    """
    def __init__(self, message: str, log: Optional[ExportLog] = None):
        """The message and the log."""
        super().__init__(message)
        self.log = log


# ----------------------------------------------------------------------- math

_XSLT = None


def _mml2omml():
    """The XSLT that turns MathML into Word equations (Office's MML2OMML.XSL, or PYREPORT_MML2OMML), loaded once;
    None if there is none (equations are then written as text).
    """
    global _XSLT
    if _XSLT is None:
        path = os.environ.get("PYREPORT_MML2OMML") or next((p for p in MML2OMML_CANDIDATES if os.path.isfile(p)), None)
        _XSLT = etree.XSLT(etree.parse(path)) if path else False
    return _XSLT or None


def omml(latex: str, display: bool) -> Optional[etree._Element]:
    """LaTeX -> Office Math (m:oMath), or None if it cannot be converted."""
    xslt = _mml2omml()
    if xslt is None:
        return None
    try:
        from latex2mathml.converter import convert

        mathml = etree.fromstring(convert(latex, display="block" if display else "inline").encode("utf-8"))
        _fences(mathml)
        _spaces(mathml)
        result = xslt(mathml)
        root = result.getroot()
    except Exception:
        return None
    if root is None:
        return None
    found = root if root.tag == "{%s}oMath" % M else root.find(".//{%s}oMath" % M)
    if found is not None:
        _nary_operands(found)
    return found


MML = "http://www.w3.org/1998/Math/MathML"


OPEN_CLOSE = {"(": ")", "[": "]", "{": "}", "|": "|", "\u2016": "\u2016", "\u27e8": "\u27e9"}


def _fences(root) -> None:
    """\\left( ... \\right) arrives as an mrow between stretchy fence operators, and the brackets of a matrix
    (pmatrix, bmatrix …) as plain <mo> next to the <mtable>; Office's MML2OMML only makes growing brackets
    (m:d) from <mfenced>, so both are rewritten."""
    for parent in list(root.iter()):
        kids = list(parent)
        for k in range(len(kids) - 2, 0, -1):
            if kids[k].tag != "{%s}mtable" % MML:
                continue
            before, after = kids[k - 1], kids[k + 1]
            if before.tag == after.tag == "{%s}mo" % MML and \
                    OPEN_CLOSE.get((before.text or "").strip()) == (after.text or "").strip():
                fenced = etree.Element("{%s}mfenced" % MML, open=before.text.strip(), close=after.text.strip(),
                                       separators="")
                parent.insert(parent.index(before), fenced)
                for e in (before, kids[k], after):
                    parent.remove(e)
                fenced.append(kids[k])
    for row in list(root.iter("{%s}mrow" % MML)):
        kids = list(row)
        if len(kids) < 2:
            continue
        first, last = kids[0], kids[-1]
        if not (first.tag == last.tag == "{%s}mo" % MML and first.get("fence") == "true"
                and last.get("fence") == "true" and first.get("form") == "prefix" and last.get("form") == "postfix"):
            continue
        fenced = etree.Element("{%s}mfenced" % MML, open=(first.text or "").strip(), close=(last.text or "").strip(),
                               separators="")
        inner = etree.SubElement(fenced, "{%s}mrow" % MML)
        for k in kids[1:-1]:
            inner.append(k)
        for k in list(row):
            row.remove(k)
        row.append(fenced)


EM_SPACES = [(2.0, "\u2003\u2003"), (1.0, "\u2003"), (0.5, "\u2002"), (0.278, "\u2004"), (0.222, "\u205f"),
             (0.167, "\u2009"), (0.0, "")]


def _spaces(root) -> None:
    """\\quad, \\, … arrive as <mspace width="1em"/>, which Office's MML2OMML drops ("\u03a9if"): they become
    <mtext> with the Unicode space of about that width."""
    for sp in list(root.iter("{%s}mspace" % MML)):
        m = re.match(r"\s*([\d.]+)\s*em\s*$", sp.get("width") or "")
        width = float(m.group(1)) if m else 0.0
        text = next(t for w_, t in EM_SPACES if width >= w_ - 0.01)
        if not text:
            continue
        mt = etree.Element("{%s}mtext" % MML)
        mt.text = text
        mt.tail = sp.tail
        sp.getparent().replace(sp, mt)


RELATIONS = set("=<>\u2264\u2265\u2260\u2248\u2261\u221d\u2243\u2245\u2192\u21d2\u21d4,;")


def _nary_operands(omath) -> None:
    """Office's MML2OMML turns \\sum_{i=1}^{N} and \\int_0^1 into an n-ary operator with an empty operand box
    and leaves the summand / integrand after it. Move what follows the operator into its box, up to the next
    relation (= < > …) or the end of the group."""
    def empty(e) -> bool:
        """True if the operand box *e* holds nothing but empty runs and properties."""
        return not "".join(e.itertext()).strip() and not any(
            c.tag not in ("{%s}r" % M, "{%s}ctrlPr" % M, "{%s}argPr" % M) for c in e)

    def relation(e) -> bool:
        """True if *e* is a run with a relation (= < > …) or a comma: the operand ends before it."""
        text = "".join(e.itertext()).strip()
        return e.tag == "{%s}r" % M and bool(text) and any(ch in RELATIONS for ch in text)

    for nary in list(omath.iter("{%s}nary" % M)):
        box = nary.find("{%s}e" % M)
        if box is None or not empty(box):
            continue
        for c in list(box):
            if c.tag == "{%s}r" % M:
                box.remove(c)
        while True:
            nxt = nary.getnext()
            if nxt is None or relation(nxt) or nxt.tag in ("{%s}nary" % M, "{%s}ctrlPr" % M, "{%s}argPr" % M):
                break
            box.append(nxt)  # moves it out of the parent
        for c in box.findall("{%s}ctrlPr" % M):
            box.append(c)  # the run properties stay last


def math_png(latex: str) -> Optional[bytes]:
    """Fallback: the formula as a picture (Matplotlib MathText)."""
    try:
        import matplotlib

        matplotlib.use("Agg")
        from matplotlib import mathtext

        buf = io.BytesIO()
        mathtext.math_to_image("$%s$" % latex.replace("\n", " "), buf, dpi=300, format="png")
        return buf.getvalue()
    except Exception:
        return None


# ----------------------------------------------------------------------- writer

class DocxWriter:
    """Writes one bundle into a copy of the profile's Word template: numbers everything with structure(), turns
    each block into WordprocessingML (paragraphs, tables, pictures, equations, captions with SEQ fields, REF
    fields for references), puts the body at the profile's body place, fills fields, document properties and the
    revision table, resolves the contents/lists and the template's own fields. export_docx() drives it.
    """
    def __init__(self, bundle, profile: Profile, log: Optional[ExportLog] = None):
        """Open the template (a .dotx is read as .docx), keep the bundle, profile and log, and number the
        document (structure() with the profile's caption formats and chapter numbering). ExportError if the
        template is missing or unreadable.
        """
        import docx

        self.bundle = bundle
        self.profile = profile
        self.log = log or ExportLog()
        tpath = profile.template_path()
        if not os.path.isfile(tpath):
            raise ExportError("the template %s does not exist" % tpath, self.log)
        try:
            self.doc = docx.Document(io.BytesIO(template_bytes_as_docx(tpath)))
        except Exception as exc:
            raise ExportError("cannot open the template %s: %s" % (tpath, exc), self.log) from exc
        self.meta = bundle.document.meta
        nb = profile.numbering
        self.chapters = bool(nb.get("chapters"))
        self.formats = profile.numbering_formats()
        from pyreport.app.runner import field_key

        def field_value(n):
            """The cached value of a field node ({=expr}) from the last run, or None."""
            a = S.attrs_of(n)
            v = bundle.fields_cache.get(field_key(a["expr"], a["format"]))
            return str(v.get("text", "")) if v and v.get("state") == "ok" else None

        self.field_value = field_value
        self.struct = structure(bundle.document.doc, bundle.library, self.formats, self.chapters, field_value=field_value)
        self.bookmarks: Dict[str, str] = {}      # label -> bookmark around "Figure 3"
        self.num_marks: Dict[str, str] = {}      # label -> bookmark around "3"
        self._bm_id = 1000
        self._bm_names = set()
        self._styles_missing = set()
        self._list_abstract: Dict[str, int] = {}
        self._ordinal = 0                       # captionable blocks seen (matches struct["ordinal"])
        self._seq: Dict[str, int] = {}
        self._chapter = 0
        self._appendix = False                  # after ``::: appendices``
        self._appendix_num: Optional[int] = None
        self._numbered_headings: Optional[bool] = None
        self._captions_written: List[Tuple[str, str]] = []   # (kind, "Figure 1: Caption") for the lists
        sec = self.doc.sections[0]
        self.text_width = int(sec.page_width - sec.left_margin - sec.right_margin) if sec.page_width else 5943600
        self._runner = None

    # ------------------------------------------------------------ styles
    def style_id(self, role_or_name: str, fallback: Optional[str] = "Normal") -> Optional[str]:
        """The style id for a role in the profile ("body", "caption", "code", "table" ...) or a style name; a
        missing code or bibliography style is created, other missing styles are warned about once and *fallback* is used.
        """
        name = self.profile.styles.get(role_or_name, role_or_name)
        if isinstance(name, list):
            name = name[0]
        try:
            return self.doc.styles[name].style_id
        except KeyError:
            pass
        if role_or_name == "code":
            return self._create_code_style(name)
        if role_or_name == "bibliography":
            return self._create_bibliography_style(name)
        if name not in self._styles_missing:
            self._styles_missing.add(name)
            self.log.warn("the template has no style %r; %s is used instead" % (name, fallback or "no style"))
        if fallback:
            try:
                return self.doc.styles[fallback].style_id
            except KeyError:
                return None
        return None

    def heading_style(self, level: int) -> Optional[str]:
        """The style id for a heading level (the profile's heading styles, else "Heading N"); warns once if the
        template has no such style.
        """
        names = self.profile.styles.get("heading") or []
        name = names[level - 1] if level - 1 < len(names) else "Heading %d" % level
        try:
            return self.doc.styles[name].style_id
        except KeyError:
            if name not in self._styles_missing:
                self._styles_missing.add(name)
                self.log.warn("the template has no style %r for level-%d headings" % (name, level))
            return None

    def _create_code_style(self, name: str) -> str:
        """Add a paragraph style for code (Consolas 9 pt, no spacing) when the template has none."""
        from docx.enum.style import WD_STYLE_TYPE
        from docx.shared import Pt

        style = self.doc.styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH)
        style.font.name = "Consolas"
        style.font.size = Pt(9)
        pf = style.paragraph_format
        pf.space_before = Pt(0)
        pf.space_after = Pt(0)
        self.log.info("created the paragraph style %r for code (the template has none)" % name)
        return style.style_id

    def _create_bibliography_style(self, name: str) -> str:
        """Add a paragraph style for the reference list (based on the body text, hanging indent) when the template
        has none; Word's own "Bibliography" style is only in a document once it has been used there."""
        from docx.enum.style import WD_STYLE_TYPE
        from docx.shared import Cm

        style = self.doc.styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH)
        try:
            style.base_style = self.doc.styles[self.profile.styles.get("body", "Normal")]
        except KeyError:
            pass
        pf = style.paragraph_format
        pf.left_indent = Cm(1)
        pf.first_line_indent = Cm(-1)
        self.log.info("created the paragraph style %r for the reference list (the template has none)" % name)
        return style.style_id

    def _heading_numbered(self) -> bool:
        """Do the template's heading styles carry numbering (needed for "Section 2.1" references)?"""
        if self._numbered_headings is None:
            self._numbered_headings = self._style_numpr(self.heading_style(1)) is not None
        return self._numbered_headings

    def _style_numpr(self, sid: Optional[str]):
        """The numPr of a paragraph style (or of a style it is based on)."""
        seen = set()
        while sid and sid not in seen:
            seen.add(sid)
            try:
                st = next(s for s in self.doc.styles if s.style_id == sid)
            except StopIteration:
                return None
            numpr = st.element.find(".//" + w("numPr"))
            if numpr is not None:
                return numpr
            sid = st.base_style.style_id if st.base_style is not None else None
        return None

    # ------------------------------------------------------------ appendices
    def _abstract_of(self, numpr):
        """The w:abstractNum a numbering property refers to (following a style link), from numbering.xml; used
        to copy the heading numbering for appendices.
        """
        numbering = self.doc.part.numbering_part.element
        nid = numpr.find(w("numId"))
        if nid is None:
            return None
        num = next((n for n in numbering.findall(w("num")) if n.get(w("numId")) == nid.get(w("val"))), None)
        aid = num.find(w("abstractNumId")) if num is not None else None
        if aid is None:
            return None
        abstract = next((a for a in numbering.findall(w("abstractNum"))
                         if a.get(w("abstractNumId")) == aid.get(w("val"))), None)
        link = abstract.find(w("numStyleLink")) if abstract is not None else None
        if link is not None:  # the levels are in the numbering style's own list
            target = self._style_numpr(link.get(w("val")))
            linked = self._abstract_of(target) if target is not None and target is not numpr else None
            return linked
        return abstract

    def _heading_ilvl(self, level: int) -> int:
        """The list level the template's heading style uses for a heading level."""
        numpr = self._style_numpr(self.heading_style(level))
        il = numpr.find(w("ilvl")) if numpr is not None else None
        return int(il.get(w("val"))) if il is not None else level - 1

    def appendix_num_id(self) -> int:
        """A copy of the headings' numbering whose first level is "Appendix A", "Appendix B" …"""
        if self._appendix_num is not None:
            return self._appendix_num
        numbering = self.doc.part.numbering_part.element
        numpr = self._style_numpr(self.heading_style(1))
        source = self._abstract_of(numpr) if numpr is not None else None
        aid = max([int(a.get(w("abstractNumId"))) for a in numbering.findall(w("abstractNum"))] + [100]) + 1
        lvl_text = re.sub(r"\{n\}", "%1", self.formats.get("appendix") or "Appendix {n}")
        if source is not None and source.find(w("lvl")) is not None:
            abstract = copy.deepcopy(source)
            abstract.set(w("abstractNumId"), str(aid))
            for tag in ("nsid", "styleLink", "numStyleLink", "tmpl", "name"):
                for e in abstract.findall(w(tag)):
                    abstract.remove(e)
            for lvl in abstract.findall(w("lvl")):
                for tag in ("pStyle", "isLgl"):
                    for e in lvl.findall(w(tag)):
                        lvl.remove(e)
                if lvl.get(w("ilvl")) == "0":
                    fmt = lvl.find(w("numFmt"))
                    if fmt is None:
                        fmt = el("numFmt")
                        lvl.insert(1, fmt)
                    fmt.set(w("val"), "upperLetter")
                    txt = lvl.find(w("lvlText"))
                    if txt is None:
                        txt = el("lvlText")
                        fmt.addnext(txt)
                    txt.set(w("val"), lvl_text)
                    st = lvl.find(w("start"))
                    if st is not None:
                        st.set(w("val"), "1")
                    for e in lvl.findall(w("suff")):
                        lvl.remove(e)
                    txt.addprevious(el("suff", val="space"))  # schema order: … suff, lvlText …  # "Appendix A" is wider than the number's indent
        else:
            abstract = el("abstractNum", abstractNumId=aid)
            abstract.append(el("multiLevelType", val="multilevel"))
            for k in range(9):
                L = el("lvl", ilvl=k)
                L.append(el("start", val=1))
                L.append(el("numFmt", val="upperLetter" if k == 0 else "decimal"))
                if k == 0:
                    L.append(el("suff", val="space"))
                L.append(el("lvlText", val=lvl_text if k == 0 else ".".join("%%%d" % (j + 1) for j in range(k + 1))))
                L.append(el("lvlJc", val="left"))
                abstract.append(L)
        first = numbering.find(w("num"))
        if first is not None:
            first.addprevious(abstract)
        else:
            numbering.append(abstract)
        nid = max([int(n.get(w("numId"))) for n in numbering.findall(w("num"))] + [100]) + 1
        numbering.append(el("num", el("abstractNumId", val=aid), numId=nid))
        self._appendix_num = nid
        return nid

    def chapter_text(self) -> str:
        """The current chapter as text: "3", or the letter in the appendices."""
        return appendix_letter(self._chapter) if self._appendix else str(self._chapter)

    # ------------------------------------------------------------ small builders
    def para(self, style: Optional[str] = None, children=(), jc: Optional[str] = None, keep_next=False,
             extra_ppr=()) -> etree._Element:
        """A new paragraph with a style, children, alignment, keep-with-next and extra paragraph properties."""
        p = el("p")
        ppr = el("pPr")
        if style:
            ppr.append(el("pStyle", val=style))
        if keep_next:
            ppr.append(el("keepNext"))
        for e in extra_ppr:
            ppr.append(e)
        if jc:
            ppr.append(el("jc", val=jc))
        if len(ppr):
            p.append(ppr)
        for c in children:
            p.append(c)
        return p

    @staticmethod
    def run(text: str, marks=(), style: Optional[str] = None) -> etree._Element:
        """A run with *text* and the formatting of its marks (code font, bold, italic, strike, highlight,
        underline, sub/superscript) and a character style.
        """
        r = el("r")
        rpr = el("rPr")
        if style:
            rpr.append(el("rStyle", val=style))
        kinds = {m["type"] for m in marks}
        # in the order Word's schema wants: rStyle, rFonts, b, i, strike, highlight, u
        if "code" in kinds:
            rpr.append(el("rFonts", ascii="Consolas", hAnsi="Consolas", cs="Consolas"))
        if "bold" in kinds:
            rpr.append(el("b"))
        if "italic" in kinds:
            rpr.append(el("i"))
        if "strike" in kinds:
            rpr.append(el("strike"))
        if "highlight" in kinds:
            rpr.append(el("highlight", val="yellow"))
        if "underline" in kinds:
            rpr.append(el("u", val="single"))
        if len(rpr):
            r.append(rpr)
        parts = text.split("\t")
        for k, part in enumerate(parts):
            if k:
                r.append(el("tab"))
            if part:
                t = el("t")
                t.text = part
                t.set(XML_SPACE, "preserve")
                r.append(t)
        return r

    @staticmethod
    def field_runs(instr: str, cached: str, rpr: Optional[etree._Element] = None) -> List[etree._Element]:
        """The runs of a complex field: begin, instruction, separate, cached result, end (the result shows
        until Word updates fields).
        """
        def r(*kids):
            """A run holding *kids*, with the given formatting."""
            e = el("r")
            if rpr is not None:
                e.append(copy.deepcopy(rpr))
            for k in kids:
                e.append(k)
            return e

        it = el("instrText")
        it.text = " %s " % instr
        it.set(XML_SPACE, "preserve")
        t = el("t")
        t.text = cached
        t.set(XML_SPACE, "preserve")
        return [r(el("fldChar", fldCharType="begin")), r(it), r(el("fldChar", fldCharType="separate")), r(t),
                r(el("fldChar", fldCharType="end"))]

    def bookmark_name(self, label: str, suffix: str = "") -> str:
        """A unique hidden bookmark name (_Ref + 9 digits from the label), as Word itself names them for
        cross-references.
        """
        h = int(hashlib.sha1((label + suffix).encode("utf-8")).hexdigest()[:8], 16) % 10 ** 9
        name = "_Ref%09d" % h
        while name in self._bm_names:
            h = (h + 1) % 10 ** 9
            name = "_Ref%09d" % h
        self._bm_names.add(name)
        return name

    def wrap_bookmark(self, name: str, elements: List[etree._Element]) -> List[etree._Element]:
        """Put a bookmark around *elements*."""
        self._bm_id += 1
        return [el("bookmarkStart", id=self._bm_id, name=name)] + elements + [el("bookmarkEnd", id=self._bm_id)]

    # ------------------------------------------------------------ numbering (captions)
    def numbered_label(self, kind: str, cached_number: str, label: Optional[str]) -> List[etree._Element]:
        """Runs for "Figure 3" with SEQ / STYLEREF fields, in bookmarks when the block has a label."""
        fmt = self.formats.get(kind) or "{n}"
        seq = SEQ_NAMES[kind]
        chapter, _, k = cached_number.rpartition(".") if self.chapters else ("", "", cached_number)
        out: List[etree._Element] = []
        number_runs: List[etree._Element] = []
        if self.chapters and chapter and self._appendix:  # STYLEREF would give "Appendix A"
            number_runs += [self.run(chapter + ".")]
            number_runs += self.field_runs("SEQ %s \\* ARABIC \\s 1" % seq, k)
        elif self.chapters and chapter:
            number_runs += self.field_runs("STYLEREF 1 \\s", chapter)
            number_runs.append(self.run("."))
            number_runs += self.field_runs("SEQ %s \\* ARABIC \\s 1" % seq, k)
        else:
            number_runs += self.field_runs("SEQ %s \\* ARABIC" % seq, k)
        if label:
            nm = self.bookmark_name(label, "#n")
            self.num_marks[label] = nm
            number_runs = self.wrap_bookmark(nm, number_runs)
        for piece in re.split(r"(\{n\}|\{chapter\})", fmt):
            if piece == "{n}":
                out += number_runs
            elif piece == "{chapter}":
                out += ([self.run(chapter or self.chapter_text())] if self._appendix
                        else self.field_runs("STYLEREF 1 \\s", chapter or str(self._chapter)))
            elif piece:
                out.append(self.run(piece))
        if label:
            bm = self.bookmark_name(label)
            self.bookmarks[label] = bm
            out = self.wrap_bookmark(bm, out)
        return out

    def next_caption(self, node: S.Node) -> Optional[Tuple[str, str]]:
        """(kind, cached number) for a captionable block, following struct["ordinal"]."""
        text = None
        if node["type"] in CAPTIONABLE:
            ordinal = self.struct.get("ordinal") or []
            text = ordinal[self._ordinal] if self._ordinal < len(ordinal) else None
            self._ordinal += 1
        kind = kind_of(node)
        if text is None or kind in (None, "sec"):
            return None
        self._seq[kind] = self._seq.get(kind, 0) + 1
        number = ("%s.%d" % (self.chapter_text(), self._seq[kind]) if self.chapters and self._chapter
                  else str(self._seq[kind]))
        return kind, number

    def caption_para(self, kind: str, number: str, label: Optional[str], content: List[S.Node],
                     keep_next: bool = False) -> etree._Element:
        """A caption paragraph: the numbered label ("Figure " + SEQ field, bookmarked for REF fields), ": " and
        the caption text, in the caption style. Also recorded for the list of figures/tables.
        """
        runs = self.numbered_label(kind, number, label)
        head = (self.formats.get(kind) or "{n}").replace("{n}", number).replace("{chapter}", number.split(".")[0])
        self._captions_written.append((kind, head + (": " + plain(content) if content else "")))
        if content:
            runs.append(self.run(": "))
            runs += self.inlines(content)
        return self.para(self.style_id("caption"), runs, keep_next=keep_next)

    # ------------------------------------------------------------ inline content
    def inlines(self, nodes: List[S.Node], rstyle: Optional[str] = None) -> List[etree._Element]:
        """Inline nodes as runs: text with marks, line breaks, inline math, images, fields, citations,
        cross-references, links.
        """
        out: List[etree._Element] = []
        for n in nodes or []:
            t = n["type"]
            marks = n.get("marks") or []
            link = next((m for m in marks if m["type"] == "link"), None)
            elements: List[etree._Element]
            if t == "text":
                elements = [self.run(n["text"], marks, rstyle)]
            elif t == "hardBreak":
                elements = [el("r", el("br"))]
            elif t == "mathInline":
                latex = S.attrs_of(n)["latex"]
                m = omml(latex, False)
                if m is None:
                    self.log.warn("inline math $%s$ could not be converted to a Word equation; written as text" % latex)
                    elements = [self.run(latex, [{"type": "italic"}])]
                else:
                    elements = [m]
            elif t == "field":
                elements = [self.run(self.field_text(n), marks, rstyle)]
            elif t == "crossRef":
                elements = self.cross_ref(n)
            elif t == "citation":
                elements = [self.run(self.citation_text(n), marks, rstyle)]
            elif t == "image":
                elements = self.picture_runs(S.attrs_of(n)["src"], S.attrs_of(n).get("width"), inline=True)
            else:
                elements = []
            if link is not None and elements:
                out.append(self.hyperlink(link["attrs"].get("href") or "", elements))
            else:
                out.extend(elements)
        return out

    def hyperlink(self, href: str, runs: List[etree._Element]) -> etree._Element:
        """A hyperlink around runs: to a bookmark (#name) or an external URL (a relationship), in the Hyperlink
        style.
        """
        from docx.opc.constants import RELATIONSHIP_TYPE as RT

        if href.startswith("#"):
            h = el("hyperlink", anchor=href[1:])
        else:
            rid = self.doc.part.relate_to(href, RT.HYPERLINK, is_external=True)
            h = el("hyperlink")
            h.set("{%s}id" % R, rid)
        style = None
        try:
            style = self.doc.styles["Hyperlink"].style_id
        except KeyError:
            pass
        for r in runs:
            if style is not None and r.tag == w("r"):
                rpr = r.find(w("rPr"))
                if rpr is None:
                    rpr = el("rPr")
                    r.insert(0, rpr)
                rpr.insert(0, el("rStyle", val=style))
            h.append(r)
        return h

    def field_text(self, n: S.Node) -> str:
        """The value of a field node from the last run, formatted; an error (and {=expr} in the text) if it has
        no value.
        """
        from pyreport.app.runner import Runner, field_key

        a = S.attrs_of(n)
        key = field_key(a["expr"], a["format"])
        v = self.bundle.fields_cache.get(key)
        if not v or v.get("state") != "ok":
            self.log.error("field {=%s} has no value%s; run the document before exporting" %
                           (a["expr"], " (it failed: %s)" % v.get("error") if v and v.get("error") else ""))
            return "{=%s}" % a["expr"]
        if self._runner is None:
            self._runner = Runner(SimpleNamespace(document=self.bundle.document, bundle=self.bundle))
        if self._runner.any_stale():
            self.log.warn("code changed since the fields were computed; field values may be out of date")
        return str(v.get("text", ""))

    def citation_text(self, n: S.Node) -> str:
        """A citation as text: [1], [2, p. 4], several joined; in-text citations put the author before the
        number. Errors for keys not in the reference list.
        """
        a = S.attrs_of(n)
        nums = self.struct["citations"]
        parts = []
        for it in a["items"]:
            if it["key"] not in self.struct["authors"]:
                self.log.error("citation [%s] is not in the reference list" % it["key"])
            parts.append("[%s%s]" % (nums.get(it["key"], it["key"]), ", " + it["locator"] if it.get("locator") else ""))
        if a["inText"] and a["items"]:
            who = self.struct["authors"].get(a["items"][0]["key"], "")
            return (who + " " if who else "") + parts[0]
        return ", ".join(parts)

    def cross_ref(self, n: S.Node) -> List[etree._Element]:
        """A cross-reference as a REF field to the label's bookmark ("Figure 1", or only the number, or a page
        reference); an error and the literal @label if the label doesn't exist.
        """
        a = S.attrs_of(n)
        target, form = a["target"], a["form"]
        text = self.struct["numbering"].get(target)
        if text is None:
            self.log.error("cross-reference @%s points at no label" % target)
            return [self.run("@" + target)]
        # bookmarks are made while writing; placeholders are resolved at the end
        holder = el("r")
        holder.set("{urn:pyreport}ref", target)
        holder.set("{urn:pyreport}form", form)
        return [holder]

    def _resolve_refs(self, root) -> None:
        """Second pass over the written body: replace each reference placeholder run with its REF field (to the
        caption's bookmark, or the number-only bookmark for @x[number], PAGEREF for page references;
        headings use the template's numbering or the text), now that every bookmark exists.
        """
        heading_numbers = self._heading_numbered()
        for holder in list(root.iter(w("r"))):
            target = holder.get("{urn:pyreport}ref")
            if target is None:
                continue
            form = holder.get("{urn:pyreport}form")
            parent = holder.getparent()
            idx = parent.index(holder)
            text = self.struct["numbering"][target]
            number = self.struct["numbers"].get(target, "")
            bm, nm = self.bookmarks.get(target), self.num_marks.get(target)
            runs: List[etree._Element]
            base, _, letter = target.rpartition(".")
            if bm is None and base in self.bookmarks and len(letter) == 1:
                # a sub-figure (@fig:pcb.a): the figure's number field, then the letter
                if form == "page":
                    runs = self.field_runs("PAGEREF %s \\h" % self.bookmarks[base], "1")
                elif form == "number" and base in self.num_marks:
                    runs = self.field_runs("REF %s \\h" % self.num_marks[base], number[:-1]) + [self.run(letter)]
                else:
                    runs = self.field_runs("REF %s \\h" % self.bookmarks[base], text[:-1]) + [self.run(letter)]
            elif target.startswith("sec:") and target in self.struct.get("appendices", {}) and heading_numbers \
                    and self.struct["appendices"][target] == 1 and form not in ("page", "number"):
                runs = self.field_runs("REF %s \\r \\h" % bm, text)   # the paragraph number is "Appendix A"
            elif target.startswith("sec:"):
                appendix = target in self.struct.get("appendices", {})
                fmt = (self.formats.get("appendix") or "Appendix {n}") if appendix else (self.formats.get("sec") or "Section {n}")
                runs = []
                for piece in re.split(r"(\{n\}|\{chapter\})", fmt):
                    if piece == "{n}":
                        if form == "page":
                            runs += self.field_runs("PAGEREF %s \\h" % bm, "1")
                        elif heading_numbers:
                            runs += self.field_runs("REF %s \\r \\h" % bm, number)
                        else:
                            runs += [self.run(number)]
                    elif piece == "{chapter}":
                        runs += [self.run(number.split(".")[0])]
                    elif piece:
                        runs.append(self.run(piece))
                if form == "number":
                    level1_appendix = appendix and self.struct["appendices"][target] == 1
                    runs = (self.field_runs("REF %s \\r \\h" % bm, number) if heading_numbers and not level1_appendix
                            else [self.run(number)])
                if not heading_numbers:
                    self.log.warn("the template's headings are not numbered by Word; section numbers in "
                                  "cross-references are written as text")
            elif form == "page":
                runs = self.field_runs("PAGEREF %s \\h" % bm, "1")
            elif form == "number" and nm:
                runs = self.field_runs("REF %s \\h" % nm, number)
            else:
                runs = self.field_runs("REF %s \\h" % bm, text)
            parent.remove(holder)
            for k, r in enumerate(runs):
                parent.insert(idx + k, r)

    # ------------------------------------------------------------ pictures
    def picture_runs(self, src: str, width: Optional[str], inline: bool = False,
                     data: Optional[bytes] = None, logical_width: Optional[int] = None) -> List[etree._Element]:
        """A picture as a run with an inline drawing: from a bundle asset (with its annotations drawn on and
        its crop applied) or from *data*; *width* ("70%") scales it to the text width. An error and
        "[missing picture]" if the asset is missing.
        """
        if data is None:
            if not src.startswith("asset:") or src[6:] not in self.bundle.assets:
                self.log.error("picture %s is missing from the document" % src)
                return [self.run("[missing picture]")]
            asset = self.bundle.assets.get(src[6:])
            data = asset.data
            layer = self.bundle.annotations.get(src[6:])
            if layer and (layer.get("shapes") or layer.get("crop")):
                from pyreport import pictures

                try:
                    data = pictures.composite(data, pictures.normalize_layer(layer))  # as the document shows it
                except pictures.LayerError as exc:
                    self.log.warn("the annotations of %s could not be drawn: %s" % (asset.name or src, exc))
            if asset.ext == "svg" or data[:5] == b"<?xml" or b"<svg" in data[:200]:
                self.log.warn("SVG pictures are not exported yet (%s)" % (asset.name or src))
                return [self.run("[SVG picture]")]
        try:
            from docx.image.image import Image

            img = Image.from_blob(data)
            px_w = logical_width or img.px_width
            dpi = img.horz_dpi or 96
            natural = int(px_w / (96 if logical_width else dpi) * 914400)
        except Exception as exc:
            self.log.error("a picture could not be read: %s" % exc)
            return [self.run("[unreadable picture]")]
        target = natural
        wanted = width_emu(width, self.text_width) if width else None
        if width and wanted is None:
            self.log.warn("picture width %r not understood (use a percentage or cm, mm, in, pt, px)" % width)
        if wanted:
            target = wanted
        target = min(target, self.text_width)
        if inline and not wanted:
            target = min(target, self.text_width // 2)
        inline_el = self.doc.part.new_pic_inline(io.BytesIO(data), target, None)
        r = el("r")
        drawing = el("drawing")
        drawing.append(inline_el)
        r.append(drawing)
        return [r]

    # ------------------------------------------------------------ lists
    def _num_id(self, kind: str, start: int = 1) -> int:
        """A numbering instance for bullet or numbered lists (an abstractNum created once per kind in
        numbering.xml); numbered lists restarting at *start* get their own instance.
        """
        numbering = self.doc.part.numbering_part.element
        if kind not in self._list_abstract:
            aid = max([int(a.get(w("abstractNumId"))) for a in numbering.findall(w("abstractNum"))] + [100]) + 1
            abstract = el("abstractNum", abstractNumId=aid)
            abstract.append(el("multiLevelType", val="hybridMultilevel"))
            for lvl in range(9):
                L = el("lvl", ilvl=lvl)
                L.append(el("start", val=1))
                if kind == "bullet":
                    L.append(el("numFmt", val="bullet"))
                    L.append(el("lvlText", val=["\u2022", "\u2013", "\u25e6"][lvl % 3]))
                else:
                    L.append(el("numFmt", val=["decimal", "lowerLetter", "lowerRoman"][lvl % 3]))
                    L.append(el("lvlText", val="%%%d." % (lvl + 1)))
                L.append(el("lvlJc", val="left"))
                L.append(el("pPr", el("ind", left=360 * (lvl + 1), hanging=360)))
                abstract.append(L)
            first = numbering.find(w("num"))
            if first is not None:
                first.addprevious(abstract)
            else:
                numbering.append(abstract)
            self._list_abstract[kind] = aid
        nid = max([int(n.get(w("numId"))) for n in numbering.findall(w("num"))] + [100]) + 1
        num = el("num", numId=nid)
        num.append(el("abstractNumId", val=self._list_abstract[kind]))
        if kind != "bullet":
            num.append(el("lvlOverride", el("startOverride", val=start), ilvl=0))
        numbering.append(num)
        return nid

    # ------------------------------------------------------------ blocks
    def blocks(self, nodes: List[S.Node], depth: int = 0, list_ctx=None) -> List[etree._Element]:
        """Write a list of block nodes (see block)."""
        out: List[etree._Element] = []
        for n in nodes or []:
            out += self.block(n, depth, list_ctx)
        return out

    def block(self, n: S.Node, depth: int = 0, list_ctx=None) -> List[etree._Element]:
        """One block node as WordprocessingML elements: paragraph (body or list style), heading (numbered by
        the template, or with an appendix prefix), lists, blockquote, code block, math block, figure, grid,
        table, measurement table, sheet figure, bibliography, toc/lists, page break, horizontal rule,
        appendices marker, other directives (their content, or nothing).
        """
        t = n["type"]
        a = S.attrs_of(n)
        content = n.get("content") or []
        numpr = None
        if list_ctx is not None:
            numpr = el("numPr", el("ilvl", val=min(list_ctx[1], 8)), el("numId", val=list_ctx[0]))
        if t == "paragraph":
            style = self.style_id("list_paragraph" if numpr is not None else "body",
                                  fallback="Normal")
            p = self.para(style, self.inlines(content), extra_ppr=[numpr] if numpr is not None else [])
            return [p]
        if t == "heading":
            level = a["level"]
            if level == 1:
                self._chapter += 1
                if self.chapters:
                    self._seq = {}
            runs = self.inlines(content)
            if is_label(a["id"]):
                bm = self.bookmark_name(a["id"])
                self.bookmarks[a["id"]] = bm
                runs = self.wrap_bookmark(bm, runs)
            extra = []
            if self._appendix:
                if self._heading_numbered():
                    extra = [el("numPr", el("ilvl", val=self._heading_ilvl(level)), el("numId", val=self.appendix_num_id()))]
                elif level == 1:  # headings without Word numbering: "Appendix A: Title" as text
                    fmt = self.formats.get("appendix") or "Appendix {n}"
                    runs = [self.run(fmt.format(n=self.chapter_text()) + (": " if content else ""))] + runs
            return [self.para(self.heading_style(level), runs, extra_ppr=extra)]
        if t == "blockquote":
            out = []
            for p in self.blocks(content, depth):
                if p.tag == w("p"):
                    ppr = p.find(w("pPr"))
                    style = self.style_id("quote", fallback=None)
                    if style:
                        if ppr is None:
                            ppr = el("pPr")
                            p.insert(0, ppr)
                        ps = ppr.find(w("pStyle"))
                        if ps is not None:
                            ps.set(w("val"), style)
                        else:
                            ppr.insert(0, el("pStyle", val=style))
                    else:
                        if ppr is None:
                            ppr = el("pPr")
                            p.insert(0, ppr)
                        ppr.append(el("ind", left=720))
                out.append(p)
            return out
        if t in ("bulletList", "orderedList", "taskList"):
            nid = list_ctx[0] if list_ctx is not None and t == "bulletList" and list_ctx[2] == "bullet" else None
            kind = "decimal" if t == "orderedList" else "bullet"
            nid = self._num_id(kind, a.get("start", 1) if t == "orderedList" else 1)
            out = []
            for item in content:
                blocks = item.get("content") or []
                prefix = None
                if t == "taskList":
                    prefix = "\u2612 " if S.attrs_of(item)["checked"] else "\u2610 "
                for k, b in enumerate(blocks):
                    if b["type"] in ("bulletList", "orderedList", "taskList"):
                        out += self.block(b, depth + 1, (nid, depth + 1, kind))
                        continue
                    ctx = (nid, depth, kind) if k == 0 else None
                    made = self.block(b, depth, ctx)
                    if prefix and k == 0 and made and made[0].tag == w("p"):
                        ppr = made[0].find(w("pPr"))
                        made[0].insert(made[0].index(ppr) + 1 if ppr is not None else 0, self.run(prefix))
                    if ctx is None:
                        for p in made:
                            if p.tag == w("p"):
                                ppr = p.find(w("pPr"))
                                if ppr is None:
                                    ppr = el("pPr")
                                    p.insert(0, ppr)
                                ppr.append(el("ind", left=360 * (depth + 1)))
                    out += made
                if not blocks:
                    out.append(self.para(self.style_id("list_paragraph"), [],
                                         extra_ppr=[el("numPr", el("ilvl", val=min(depth, 8)), el("numId", val=nid))]))
            return out
        if t == "horizontalRule":
            border = el("pBdr", el("bottom", val="single", sz=6, space=1, color="auto"))
            return [self.para(None, [], extra_ppr=[border])]
        if t == "pageBreak":
            return [self.para(None, [el("r", el("br", type="page"))])]
        if t == "toc":
            return self.list_block("toc", {})
        if t == "bibliography":
            return self.bibliography()
        if t == "codeBlock":
            return self.code_block(n)
        if t == "mathBlock":
            return self.math_block(n)
        if t == "table":
            return [self.table(n)]
        if t in ("tableFigure", "measurementTable"):
            cap = self.next_caption(n)
            table = self.table(content[0])
            after: List[etree._Element] = []
            if t == "measurementTable":
                after = self.measurement_results(n, table)
            caption = next((c for c in content if c["type"] == "caption"), None)
            if cap is None:
                return [table] + after
            cp = self.caption_para(cap[0], cap[1], a["id"] if is_label(a["id"]) else None,
                                   caption.get("content") if caption else [], keep_next=self.profile.table_caption == "above")
            return ([cp, table] + after) if self.profile.table_caption == "above" else ([table, cp] + after)
        if t == "figure":
            cap = self.next_caption(n)
            pic = self.para(self.style_id("figure", fallback="Normal") if "figure" in self.profile.styles else None,
                            self.picture_runs(a["src"], a["width"]), jc="center", keep_next=cap is not None)
            caption = next((c for c in content if c["type"] == "caption"), None)
            if cap is None:
                return [pic]
            return [pic, self.caption_para(cap[0], cap[1], a["id"] if is_label(a["id"]) else None,
                                           caption.get("content") if caption else [])]
        if t == "gridFigure":
            cap = self.next_caption(n)
            out = [self.grid(a)]
            caption = next((c for c in content if c["type"] == "caption"), None)
            if cap is not None:
                out.append(self.caption_para(cap[0], cap[1], a["id"] if is_label(a["id"]) else None,
                                             caption.get("content") if caption else []))
            return out
        if t == "sheetFigure":
            return self.sheet_figure(n)
        if t == "directive" and str(a.get("name", "")).lower() in LIST_DIRECTIVES:
            return self.list_block(LIST_DIRECTIVES[str(a["name"]).lower()], a.get("values") or {})
        if t == "directive":
            if is_appendices_marker(n) and depth == 0:
                self._appendix = True
                self._chapter = 0
                if self.chapters:
                    self._seq = {}
            return self.blocks(content, depth)
        self.log.warn("%s blocks are not exported" % t)
        return []

    def table(self, n: S.Node, header: bool = True) -> etree._Element:
        """A table node as a Word table in the profile's table style (header row repeated on each page, column
        alignment, inline content in cells).
        """
        rows = n.get("content") or []
        ncols = max((len(r.get("content") or []) for r in rows), default=1)
        tbl = el("tbl")
        pr = el("tblPr")
        sid = self.style_id("table", fallback=None)
        if sid:
            pr.append(el("tblStyle", val=sid))
        pr.append(el("tblW", w=0, type="auto"))
        pr.append(el("tblLook", val="04A0", firstRow=1, lastRow=0, firstColumn=0, lastColumn=0, noHBand=0, noVBand=1))
        tbl.append(pr)
        grid = el("tblGrid")
        for _ in range(ncols):
            grid.append(el("gridCol", w=int(self.text_width / 635 / ncols)))
        tbl.append(grid)
        for i, row in enumerate(rows):
            tr = el("tr")
            if i == 0 and header:
                tr.append(el("trPr", el("tblHeader")))
            for cell in row.get("content") or []:
                ca = S.attrs_of(cell)
                para = (cell.get("content") or [{}])[0]
                runs = self.inlines(para.get("content") or [])
                if i == 0 and header:
                    for r in runs:
                        if r.tag == w("r"):
                            rpr = r.find(w("rPr"))
                            if rpr is None:
                                rpr = el("rPr")
                                r.insert(0, rpr)
                            if rpr.find(w("b")) is None:
                                rpr.append(el("b"))
                jc = {"left": "left", "center": "center", "right": "right"}.get(ca.get("align"))
                tc = el("tc", el("tcPr", el("tcW", w=0, type="auto")), self.para(None, runs, jc=jc))
                tr.append(tc)
            tbl.append(tr)
        return tbl

    # ------------------------------------------------------------ sheet figures (SPEC §9)
    def sheet_figure(self, n: S.Node) -> List[etree._Element]:
        """A sheet figure (an Excel/PySheet range or chart) with its caption (out of scope)."""
        a = S.attrs_of(n)
        cap = self.next_caption(n)
        caption = next((c for c in n.get("content") or [] if c["type"] == "caption"), None)
        above = cap is not None and cap[0] == "tbl" and self.profile.table_caption == "above"
        body = self.sheet_body(a, keep_next=cap is not None and not above)
        if cap is None:
            return body
        cp = self.caption_para(cap[0], cap[1], a["id"] if is_label(a["id"]) else None,
                               caption.get("content") if caption else [], keep_next=above)
        return [cp] + body if above else body + [cp]

    def sheet_body(self, a: Dict[str, Any], keep_next: bool = False) -> List[etree._Element]:
        """The table or picture of a sheet figure, read from the bundled workbook (out of scope)."""
        from pyreport import sheets as SH
        from pyreport.app import workbooks as W

        wid, address, chart = SH.figure_spec(a)
        w = self.bundle.workbooks.get(wid)
        what = a["id"] if is_label(a["id"]) else (w.name if w else wid)
        if w is None:
            self.log.error("the workbook of sheet figure %s is missing from the document" % what)
            return [self.para(None, [self.run("[missing workbook]")])]
        if not hasattr(self, "_books"):
            self._books = W.BookCache()
            self._book_warned = set()
        try:
            book = self._books.get(self.bundle, wid)
            sheet, region = SH.resolve(book, address)
        except SH.SheetError as exc:
            self.log.error("sheet figure %s: %s" % (what, exc))
            return [self.para(None, [self.run("[sheet figure: %s]" % exc)])]
        if wid not in self._book_warned:
            self._book_warned.add(wid)
            for msg in book.warnings:
                self.log.warn("%s: %s" % (w.name, msg))
        if chart:
            ch = sheet.chart(chart)
            if ch is None:
                self.log.error("sheet figure %s: no chart %r on sheet %s" % (what, chart, sheet.name))
                return [self.para(None, [self.run("[missing chart]")])]
            if not ch.png:
                self.log.warn("sheet figure %s: chart %r has no picture: %s"
                              % (what, ch.title or ch.key, SH.missing_chart_reason(book)))
                return [self.para(None, [self.run("[chart %s]" % (ch.title or ch.key))], jc="center", keep_next=keep_next)]
            return [self.para(None, self.picture_runs("", None, data=ch.png, logical_width=ch.width), jc="center",
                              keep_next=keep_next)]
        if region is None:
            self.log.warn("sheet figure %s: sheet %s is empty" % (what, sheet.name))
            return [self.para(None, [self.run("[empty sheet]")])]
        cells = (region[2] - region[0] + 1) * (region[3] - region[1] + 1)
        if a.get("as") == "table" and cells <= SH.TABLE_CELL_LIMIT:
            return [self.sheet_table(sheet, region)]
        if a.get("as") == "table":
            self.log.info("sheet figure %s: %d cells are too many for a Word table, exported as a picture" % (what, cells))
        tbl = SH.range_table(sheet, region)
        png = SH.render_png(sheet, region)
        return [self.para(None, self.picture_runs("", None, data=png, logical_width=sum(tbl["widths"])), jc="center",
                          keep_next=keep_next)]

    _BORDER_VAL = {"thin": ("single", 4), "medium": ("single", 12), "thick": ("single", 18), "dashed": ("dashed", 4),
                   "dotted": ("dotted", 4), "double": ("double", 4)}

    def sheet_table(self, sheet, region) -> etree._Element:
        """A range as a native Word table: values as shown, fonts, fills, alignment, borders, merges, widths."""
        from pyreport import sheets as SH

        tbl_data = SH.range_table(sheet, region)
        rows, merges = tbl_data["rows"], tbl_data["merges"]
        twips = [px * 15 for px in tbl_data["widths"]]   # 1 px = 15 twips at 96 dpi
        limit = self.text_width / 635
        if sum(twips) > limit:
            twips = [int(t * limit / sum(twips)) for t in twips]
        bordered = any(c is not None and any(k.startswith("border_") for k in c.style) for row in rows for c in row)
        tbl = el("tbl")
        pr = el("tblPr")
        sid = None if bordered else self.style_id("table", fallback=None)
        if sid:
            pr.append(el("tblStyle", val=sid))
        pr.append(el("tblW", w=int(sum(twips)), type="dxa"))
        pr.append(el("jc", val="center"))
        if not sid:
            pr.append(el("tblBorders", *[el(side, val="nil") for side in ("top", "left", "bottom", "right",
                                                                          "insideH", "insideV")]))
        pr.append(el("tblLayout", type="fixed"))
        pr.append(el("tblCellMar", el("left", w=60, type="dxa"), el("right", w=60, type="dxa")))
        pr.append(el("tblLook", val="0000", firstRow=0, lastRow=0, firstColumn=0, lastColumn=0, noHBand=1, noVBand=1))
        tbl.append(pr)
        grid = el("tblGrid")
        for t in twips:
            grid.append(el("gridCol", w=int(t)))
        tbl.append(grid)
        start = {(m[0], m[1]): m for m in merges}
        covered: Dict[Tuple[int, int], Tuple[int, int, int, int]] = {}
        for m in merges:
            for r in range(m[0], m[2] + 1):
                for c in range(m[1], m[3] + 1):
                    if (r, c) != (m[0], m[1]):
                        covered[(r, c)] = m
        tight = el("spacing", before=0, after=0, line=240, lineRule="auto")
        for ri, row in enumerate(rows):
            tr = el("tr")
            tr.append(el("trPr", el("cantSplit")))
            for ci, cell in enumerate(row):
                m = covered.get((ri, ci))
                if m is not None and (ci != m[1]):
                    continue  # inside a horizontal span
                vmerge = None
                span = 1
                if m is not None:          # the first column of a vertically merged range, below its top
                    span = m[3] - m[1] + 1
                    vmerge = "continue"
                    cell = None
                elif (ri, ci) in start:
                    mm = start[(ri, ci)]
                    span = mm[3] - mm[1] + 1
                    vmerge = "restart" if mm[2] > mm[0] else None
                tcpr = el("tcPr", el("tcW", w=int(sum(twips[ci:ci + span])), type="dxa"))
                if span > 1:
                    tcpr.append(el("gridSpan", val=span))
                if vmerge == "restart":
                    tcpr.append(el("vMerge", val="restart"))
                elif vmerge == "continue":
                    tcpr.append(el("vMerge"))
                src = cell if cell is not None else (rows[m[0]][m[1]] if m is not None else None)
                st = src.style if src is not None else {}
                borders = []
                for side in ("top", "left", "bottom", "right"):
                    spec = st.get("border_" + side)
                    if spec:
                        kind, _, color = str(spec).partition(" ")
                        val, sz = self._BORDER_VAL.get(kind, ("single", 4))
                        borders.append(el(side, val=val, sz=sz, space=0, color=(color or "#000000").lstrip("#").upper()))
                if borders:
                    tcpr.append(el("tcBorders", *borders))
                if st.get("background"):
                    tcpr.append(el("shd", val="clear", color="auto", fill=str(st["background"]).lstrip("#").upper()))
                tcpr.append(el("vAlign", val={"top": "top", "center": "center"}.get(st.get("v_align"), "bottom")))
                runs = []
                if cell is not None and (cell.text or cell.image):
                    if cell.image:
                        runs = self.picture_runs("", None, data=cell.image, inline=True)
                    else:
                        r = self.run(cell.text)
                        rpr = el("rPr")
                        if st.get("font_family"):
                            f = str(st["font_family"])
                            rpr.append(el("rFonts", ascii=f, hAnsi=f, cs=f))
                        if st.get("bold"):
                            rpr.append(el("b"))
                        if st.get("italic"):
                            rpr.append(el("i"))
                        if st.get("strike"):
                            rpr.append(el("strike"))
                        color = st.get("color") or ("C00000" if cell.error else None)
                        if color:
                            rpr.append(el("color", val=str(color).lstrip("#").upper()))
                        if st.get("font_size"):
                            rpr.append(el("sz", val=int(round(float(st["font_size"]) * 2))))
                        if st.get("underline"):
                            rpr.append(el("u", val="single"))
                        if len(rpr):
                            r.insert(0, rpr)
                        runs = [r]
                align = st.get("h_align") or ("right" if cell is not None and cell.number else
                                              "center" if cell is not None and cell.error else None)
                jc = {"left": "left", "center": "center", "right": "right", "justify": "both"}.get(align)
                tc = el("tc", tcpr, self.para(None, runs, jc=jc, extra_ppr=[copy.deepcopy(tight)]))
                tr.append(tc)
            tbl.append(tr)
        return tbl

    def measurement_results(self, n: S.Node, table: etree._Element) -> List[etree._Element]:
        """PASS / FAIL in the result column (shaded), then the summary and the sign-off."""
        from pyreport.model.measure import SIGNOFF

        a = S.attrs_of(n)
        m = self.struct.get("measurements", {}).get(a["id"])
        if not m:
            return []
        colors = {"pass": self.profile.styles.get("pass_fill", "DCFCE7"), "fail": self.profile.styles.get("fail_fill", "FEE2E2")}
        rows = table.findall(w("tr"))
        if "result" in m["roles"]:
            col = m["roles"].index("result")
            for verdict, tr in zip(m["rows"], rows[1:]):
                cells = tr.findall(w("tc"))
                if not verdict or col >= len(cells):
                    continue
                tc = cells[col]
                tcpr = tc.find(w("tcPr"))
                tcpr.append(el("shd", val="clear", color="auto", fill=colors[verdict]))
                p = tc.find(w("p"))
                for r in p.findall(w("r")):
                    p.remove(r)
                p.append(self.run(verdict.upper(), [{"type": "bold"}]))
        out = []
        if m["summary"]:
            out.append(self.para(self.style_id("body"), [self.run("Result: ", [{"type": "bold"}]), self.run(m["summary"])]))
        if m["failed"]:
            self.log.warn("%s: %s" % (a["id"] if is_label(a["id"]) else "a measurement table", m["summary"]))
        extra = a.get("extra") or {}
        signoff = [(label, extra[key]) for key, label in SIGNOFF if extra.get(key)]
        if signoff:
            runs = []
            for k, (label, value) in enumerate(signoff):
                if k:
                    runs.append(self.run("    "))
                runs += [self.run(label + ": ", [{"type": "bold"}]), self.run(value)]
            out.append(self.para(self.style_id("body"), runs))
        elif a.get("mode") == "protocol":
            self.log.warn("the protocol %s has no sign-off" % (a["id"] if is_label(a["id"]) else "table"))
        return out

    def grid(self, a: Dict[str, Any]) -> etree._Element:
        """A picture grid as a borderless table: *cols* pictures per row, each with its (a), (b) ...
        sub-caption.
        """
        images = a["images"]
        cols = max(1, int(a["cols"]))
        tbl = el("tbl", el("tblPr", el("tblW", w=0, type="auto"), el("jc", val="center")))
        g = el("tblGrid")
        for _ in range(cols):
            g.append(el("gridCol", w=int(self.text_width / 635 / cols)))
        tbl.append(g)
        width = "%d%%" % int(95 / cols)
        for start in range(0, len(images), cols):
            tr = el("tr")
            for k in range(cols):
                tc = el("tc", el("tcPr", el("tcW", w=0, type="auto")))
                if start + k < len(images):
                    im = images[start + k]
                    tc.append(self.para(None, self.picture_runs(im["src"], width), jc="center"))
                    tc.append(self.para(self.style_id("caption"), [self.run("(%s) %s" % (chr(97 + start + k), im.get("caption", "")))],
                                        jc="center"))
                else:
                    tc.append(self.para(None, []))
                tr.append(tc)
            tbl.append(tr)
        return tbl

    def math_block(self, n: S.Node) -> List[etree._Element]:
        """A display equation as a Word equation (OMML), numbered in a right tab with its caption label if it
        has one; a picture or the LaTeX text if it can't be converted.
        """
        a = S.attrs_of(n)
        cap = self.next_caption(n)
        m = omml(a["latex"], True)
        if m is None:
            png = math_png(a["latex"])
            self.log.warn("an equation could not be converted to a Word equation; written as a picture")
            body = self.picture_runs("", None, data=png) if png else [self.run(a["latex"])]
        else:
            body = [m]
        if cap is None:
            if m is not None:
                para = el("m:oMathPara")
                para.append(m)
                return [self.para(None, [para])]
            return [self.para(None, body, jc="center")]
        tabs = el("tabs", el("tab", val="center", pos=int(self.text_width / 635 / 2)),
                  el("tab", val="right", pos=int(self.text_width / 635)))
        runs = [el("r", el("tab"))] + body + [el("r", el("tab"))]
        runs += self.numbered_label(cap[0], cap[1], a["id"] if is_label(a["id"]) else None)
        return [self.para(None, runs, extra_ppr=[tabs])]

    def code_block(self, n: S.Node) -> List[etree._Element]:
        """A code block: the code lines in the code style and/or its stored outputs (pictures, tables, text),
        as *show* says (default: listings show code, others the profile's code_default), with its caption.
        """
        a = S.attrs_of(n)
        # not set: a listing (code: label) shows its code; other blocks follow the template profile
        show = a["show"] or ("code" if (a["id"] or "").startswith("code:") else self.profile.code_default)
        out: List[etree._Element] = []
        cap = self.next_caption(n)
        bid = a["id"]
        code = (n.get("content") or [{}])[0].get("text", "")
        if show in ("code+output", "code"):
            style = self.style_id("code")
            for line in code.split("\n"):
                out.append(self.para(style, [self.run(line)]))
        if show in ("code+output", "output") and a["language"].lower() in ("python", "py", "python3"):
            stored = self.bundle.outputs.get(bid)
            if stored is None:
                self.log.warn("code block %s has not been run: no output exported" % (bid if is_label(bid) else "(unlabelled)"))
            else:
                from pyreport.kernel.session import code_hash

                if stored.data.get("code_hash") != code_hash(code):
                    self.log.warn("code block %s changed since it ran: its output may be out of date"
                                  % (bid if is_label(bid) else "(unlabelled)"))
                out += self.outputs(stored, bid)
        caption_text = caption_inlines(a["caption"]) if a.get("caption") else []
        if cap is not None:
            cp = self.caption_para(cap[0], cap[1], bid if is_label(bid) else None, caption_text)
            if cap[0] == "tbl" and self.profile.table_caption == "above":
                out.insert(0, cp)
            else:
                out.append(cp)
        elif caption_text and out:
            # a caption without a label: shown under the block, not numbered (nothing can refer to it)
            out.append(self.para(self.style_id("caption"), self.inlines(caption_text)))
        return out

    def outputs(self, stored, bid: str) -> List[etree._Element]:
        """A code cell's stored outputs: text lines in the code style (stderr skipped), pictures, DataFrame
        tables as Word tables, LaTeX as equations; errors are reported, not exported.
        """
        out = []
        style = self.style_id("code")
        for item in stored.data.get("items") or []:
            t = item.get("type")
            if t == "text" and item.get("paragraphs"):
                # rich (HTML) output: its text as body paragraphs, with its bold, italic, code and links
                for content in item["paragraphs"]:
                    out.append(self.para(self.style_id("body"), self.inlines(content)))
                continue
            if t in ("stream", "text"):
                if item.get("name") == "stderr":
                    continue  # warnings printed to stderr do not belong in the report
                for line in str(item.get("text", "")).rstrip("\n").split("\n"):
                    out.append(self.para(style, [self.run(line)]))
            elif t == "error":
                self.log.error("code block %s ended with an error; the error is not exported"
                               % (bid if is_label(bid) else "(unlabelled)"))
            elif t == "image":
                k = item.get("blob")
                if isinstance(k, int) and 0 <= k < len(stored.blobs):
                    if item.get("format") == "svg":
                        self.log.warn("an SVG output of %s is not exported" % bid)
                        continue
                    out.append(self.para(None, self.picture_runs("", None, data=stored.blobs[k],
                                                                 logical_width=item.get("width") or None),
                                         jc="center", keep_next=True))
            elif t == "table":
                first = [] if item.get("show_index") is False else None   # None: the index is the first column
                rows = [{"type": "tableRow", "content": [
                    {"type": "tableHeader", "content": [{"type": "paragraph", "content": [S.text(c)] if c else []}]}
                    for c in (first if first is not None else [""]) + list(item.get("columns") or [])]}]
                for idx, row in zip(item.get("index") or [], item.get("rows") or []):
                    rows.append({"type": "tableRow", "content": [
                        {"type": "tableCell", "content": [{"type": "paragraph", "content": [S.text(str(v))] if str(v) else []}]}
                        for v in (first if first is not None else [idx]) + list(row)]})
                out.append(self.table({"type": "table", "content": rows}))
                if item.get("truncated"):
                    self.log.warn("a table output of %s was cut to its first rows" % bid)
            elif t == "latex":
                m = omml(item.get("latex", ""), True)
                if m is not None:
                    p = el("m:oMathPara")
                    p.append(m)
                    out.append(self.para(None, [p]))
        return out

    def bibliography(self) -> List[etree._Element]:
        """The reference list: the profile's heading (as a level-1 heading) and one "[n] text" paragraph per
        cited reference, in the Bibliography style; errors for keys not in the list.
        """
        entries = self.struct["bibliography"]
        out = []
        if self.profile.bibliography_heading:
            out.append(self.para(self.heading_style(1), [self.run(self.profile.bibliography_heading)]))
        texts = self._csl_entries()
        style = self.style_id("bibliography", fallback=self.profile.styles.get("body") or "Normal")
        for e in entries:
            if not e["known"]:
                self.log.error("[%s] %s is cited but not in the reference list" % (e["number"], e["key"]))
            text = texts.get(e["key"], e["text"]) if texts else e["text"]
            out.append(self.para(style, [self.run("[%s]\t%s" % (e["number"], text))],
                                 extra_ppr=[el("ind", left=567, hanging=567)]))
        if not entries:
            self.log.warn("the bibliography is empty (nothing is cited)")
        return out

    def _csl_entries(self) -> Dict[str, str]:
        """Bibliography texts from a CSL style, when the profile names one (citeproc-py)."""
        if not self.profile.csl:
            return {}
        path = self.profile.csl
        if not os.path.isabs(path) and self.profile.path:
            path = os.path.join(os.path.dirname(self.profile.path), path)
        try:
            from citeproc import Citation, CitationItem, CitationStylesBibliography, CitationStylesStyle, formatter
            from citeproc.source.json import CiteProcJSON

            source = CiteProcJSON([dict(i, id=str(i["id"]).lower()) for i in self.bundle.library])
            style = CitationStylesStyle(path, validate=False)
            bib = CitationStylesBibliography(style, source, formatter.plain)
            keys = [e["key"] for e in self.struct["bibliography"] if e["known"]]
            for k in keys:
                bib.register(Citation([CitationItem(k.lower())]))
            return {k: str(text) for k, text in zip(keys, bib.bibliography())}
        except Exception as exc:
            self.log.warn("the CSL style %s could not be used (%s); the built-in format is used" % (path, exc))
            return {}

    # ------------------------------------------------------------ template parts
    def _all_parts(self):
        """The document body and each distinct header and footer element."""
        roots = [self.doc.element]
        seen = set()
        for s in self.doc.sections:
            for hf in (s.header, s.footer, s.first_page_header, s.first_page_footer, s.even_page_header, s.even_page_footer):
                try:
                    e = hf._element
                except Exception:
                    continue
                if id(e) not in seen and not hf.is_linked_to_previous:
                    seen.add(id(e))
                    roots.append(e)
        return roots

    def _controls(self, tag: Optional[str] = None, title: Optional[str] = None):
        """Content controls (in body, headers and footers) with the given tag or title."""
        for root in self._all_parts():
            for sdt in root.iter(w("sdt")):
                pr = sdt.find(w("sdtPr"))
                if pr is None:
                    continue
                t = pr.find(w("tag"))
                al = pr.find(w("alias"))
                if (tag and t is not None and t.get(w("val")) == tag) or (title and al is not None and al.get(w("val")) == title):
                    yield sdt

    @staticmethod
    def _set_control_text(sdt, text: str) -> None:
        """Set a content control's text, keeping its formatting (and removing a "placeholder" style): one run
        inline, one paragraph per line in block controls.
        """
        pr = sdt.find(w("sdtPr"))
        ph = pr.find(w("showingPlcHdr")) if pr is not None else None
        if ph is not None:
            pr.remove(ph)
        content = sdt.find(w("sdtContent"))
        if content is None:
            return
        first_p = content.find(w("p"))
        if first_p is not None:  # block-level control: one paragraph per line
            ppr = first_p.find(w("pPr"))
            rpr = next((r.find(w("rPr")) for r in first_p.iter(w("r")) if r.find(w("rPr")) is not None), None)
            for c in list(content):
                content.remove(c)
            for line in text.split("\n"):
                p = el("p")
                if ppr is not None:
                    p.append(copy.deepcopy(ppr))
                r = DocxWriter.run(line)
                if rpr is not None:
                    r.insert(0, copy.deepcopy(rpr))
                p.append(r)
                content.append(p)
            return
        rpr = next((r.find(w("rPr")) for r in content.iter(w("r")) if r.find(w("rPr")) is not None), None)
        for c in list(content):
            content.remove(c)
        r = DocxWriter.run(text)
        if rpr is not None:
            rpr = copy.deepcopy(rpr)
            for s in rpr.findall(w("rStyle")):
                if (s.get(w("val")) or "").lower().startswith("placeholder"):
                    rpr.remove(s)
            r.insert(0, rpr)
        content.append(r)

    def _control_to_list(self, sdt, instr: str) -> bool:
        """A content control where a list belongs (a profile field named "toc" ...): a TOC field in a paragraph
        of its own, filled by _refresh_fields."""
        p = next(sdt.iterancestors(w("p")), None)
        if next((p if p is not None else sdt).iterancestors(w("body")), None) is None:
            return False
        rpr = next((r.find(w("rPr")) for r in sdt.iter(w("r")) if r.find(w("rPr")) is not None), None)
        if p is None:  # a block content control: the field takes its place
            inner = next(sdt.iter(w("p")), None)
            q = DocxWriter._field_paragraph(instr, "The list is filled in when the fields are updated.", rpr)
            if inner is not None and inner.find(w("pPr")) is not None:
                q.insert(0, copy.deepcopy(inner.find(w("pPr"))))
            sdt.addprevious(q)
            sdt.getparent().remove(sdt)
            return True
        q = DocxWriter._field_paragraph(instr, "The list is filled in when the fields are updated.", rpr)
        ppr = p.find(w("pPr"))
        if ppr is not None:
            pp = copy.deepcopy(ppr)
            for e in pp.findall(w("pageBreakBefore")) + pp.findall(w("sectPr")):
                pp.remove(e)
            q.insert(0, pp)
        sdt.getparent().remove(sdt)
        rest = "".join(t.text or "" for t in p.iter(w("t"))).strip()
        others = [e for e in p if e.tag not in (w("pPr"), w("r"), w("proofErr"), w("bookmarkStart"), w("bookmarkEnd"))]
        breaks = any(r.find(w("br")) is not None or r.find(w("drawing")) is not None for r in p.iter(w("r")))
        p.addnext(q)
        if not rest and not others and not breaks and (ppr is None or ppr.find(w("sectPr")) is None):
            p.getparent().remove(p)
        return True

    @staticmethod
    def _field_paragraph(instr: str, text: str, rpr=None):
        """A new paragraph holding one complex field (instruction and cached text)."""
        p = el("p")

        def run(*kids):
            """Append a run holding *kids* to the paragraph."""
            r = el("r")
            if rpr is not None:
                r.append(copy.deepcopy(rpr))
            for k in kids:
                r.append(k)
            p.append(r)

        it = el("instrText")
        it.text = " %s " % instr
        it.set(XML_SPACE, "preserve")
        t = el("t")
        t.text = text
        run(el("fldChar", fldCharType="begin"))
        run(it)
        run(el("fldChar", fldCharType="separate"))
        run(t)
        run(el("fldChar", fldCharType="end"))
        return p

    def fill_fields(self) -> None:
        """Fill the profile's fields from the front matter: content controls get the text, document properties
        are set. An empty required field is an error, an empty optional one a warning and its place is
        cleared. Fields named like a list (toc ... from old profiles) become the contents instead.
        """
        from .profile import list_field

        for name, spec in self.profile.fields.items():
            value = self.meta.get(name)
            lst = list_field(name) or list_field(spec.get("content_control_tag") or "") \
                or list_field(spec.get("content_control_title") or "")
            if lst and (value is None or str(value).strip() == ""):
                # a profile made before {{toc}} was understood: the place is a list, not a value
                done = [self._control_to_list(sdt, lst[1])
                        for sdt in list(self._controls(spec.get("content_control_tag"), spec.get("content_control_title")))]
                if done and all(done):
                    self.log.info("the template's '%s' place is filled with the %s (to make this permanent, run "
                                  "the template command on your Word document again)" % (name, lst[0]))
                else:
                    self.log.warn("the template profile has a field '%s', which looks like the %s; it can't be "
                                  "made a list here (it is in a header, footer or text box). Run "
                                  "python -m nbreport template on your Word document again" % (name, lst[0]))
                    for sdt in self._controls(spec.get("content_control_tag"), spec.get("content_control_title")):
                        self._set_control_text(sdt, "")
                continue
            if isinstance(value, list):
                value = ", ".join(str(v) for v in value)
            if value is None or str(value).strip() == "":
                if spec.get("required"):
                    self.log.error("the document property %r is required by the template profile but empty "
                                   "(View \u25b8 Properties)" % name)
                else:
                    self.log.warn("the document property %r is empty; its place in the template is left blank" % name)
                # never leave the template's placeholder text ("[Approver]") in a report
                for sdt in self._controls(spec.get("content_control_tag"), spec.get("content_control_title")):
                    self._set_control_text(sdt, "")
                continue
            value = str(value)
            found = False
            if spec.get("content_control_tag") or spec.get("content_control_title"):
                for sdt in self._controls(spec.get("content_control_tag"), spec.get("content_control_title")):
                    self._set_control_text(sdt, value)
                    found = True
                if not found:
                    self.log.warn("the template has no content control %r for %s" %
                                  (spec.get("content_control_tag") or spec.get("content_control_title"), name))
            if spec.get("document_property"):
                self._set_property(spec["document_property"], value)

    def _set_property(self, prop: str, value: str) -> None:
        """Set a core property (title, author, subject ...) or a custom one."""
        from .profile import CORE_PROPERTIES

        if prop in CORE_PROPERTIES:
            setattr(self.doc.core_properties, prop, value)
            return
        self._set_custom_property(prop, value)

    def _set_custom_property(self, name: str, value: str) -> None:
        """Set (or create) a custom document property (docProps/custom.xml, created if the template has none)
        as text.
        """
        from docx.opc.constants import RELATIONSHIP_TYPE as RT
        from docx.opc.packuri import PackURI
        from docx.opc.part import Part

        ns = "http://schemas.openxmlformats.org/officeDocument/2006/custom-properties"
        vt = "http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes"
        pkg = self.doc.part.package
        part = None
        for rel in pkg.rels.values():
            if rel.reltype == RT.CUSTOM_PROPERTIES:
                part = rel.target_part
        if part is None:
            blob = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                    '<Properties xmlns="%s" xmlns:vt="%s"/>' % (ns, vt)).encode("utf-8")
            part = Part(PackURI("/docProps/custom.xml"),
                        "application/vnd.openxmlformats-officedocument.custom-properties+xml", blob, pkg)
            pkg.relate_to(part, RT.CUSTOM_PROPERTIES)
        root = etree.fromstring(part.blob)
        prop = next((p for p in root if p.get("name") == name), None)
        if prop is None:
            pids = [int(p.get("pid")) for p in root if p.get("pid", "").isdigit()]
            prop = etree.SubElement(root, "{%s}property" % ns, fmtid="{D5CDD505-2E9C-101B-9397-08002B2CF9AE}",
                                    pid=str(max(pids + [1]) + 1), name=name)
        for c in list(prop):
            prop.remove(c)
        etree.SubElement(prop, "{%s}lpwstr" % vt).text = value
        part._blob = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)

    def fill_revision_table(self) -> None:
        """Fill the profile's revision table from revisions: (a list of {rev, date, text, author ...}): the
        template row is copied once per entry, cells in the profile's column order.
        """
        spec = self.profile.revision_table
        if not spec:
            return
        revs = self.meta.get("revisions")
        if not isinstance(revs, list):
            return
        tbl = None
        if spec.get("table_tag"):
            sdt = next(self._controls(spec["table_tag"]), None)
            if sdt is not None:
                tbl = sdt.find(".//" + w("tbl"))
                ph = sdt.find(w("sdtPr") + "/" + w("showingPlcHdr"))
                if ph is not None:
                    ph.getparent().remove(ph)
        if tbl is None and spec.get("table_caption"):
            for t in self.doc.element.body.iter(w("tbl")):
                cap = t.find(w("tblPr") + "/" + w("tblCaption"))
                if cap is not None and cap.get(w("val")) == spec["table_caption"]:
                    tbl = t
                    break
        if tbl is None:
            self.log.warn("the template has no revision table %r" % (spec.get("table_tag") or spec.get("table_caption")))
            return
        rows = tbl.findall(w("tr"))
        if not rows:
            return
        template_row = copy.deepcopy(rows[1] if len(rows) > 1 else rows[0])
        for r in rows[1:]:
            tbl.remove(r)
        columns = spec.get("columns") or ["rev", "date", "text"]
        for rev in revs:
            row = copy.deepcopy(template_row)
            cells = row.findall(w("tc"))
            for c, key in enumerate(columns):
                if c >= len(cells):
                    break
                value = str(rev.get(key, "")) if isinstance(rev, dict) else ""
                para = cells[c].find(w("p"))
                ppr = para.find(w("pPr")) if para is not None else None
                rpr = next((r.find(w("rPr")) for r in cells[c].iter(w("r")) if r.find(w("rPr")) is not None), None)
                for p in cells[c].findall(w("p")):
                    cells[c].remove(p)
                p = el("p")
                if ppr is not None:
                    p.append(copy.deepcopy(ppr))
                r = self.run(value)
                if rpr is not None and len(rows) > 1:
                    r.insert(0, copy.deepcopy(rpr))
                p.append(r)
                cells[c].append(p)
            tbl.append(row)

    def _insert_body(self, elements: List[etree._Element]) -> None:
        """Put the written body where the profile says: in place of the block content control (tag/title),
        after the bookmark's paragraph, or at the end of the document (with a warning if the place wasn't
        found).
        """
        body = self.doc.element.body
        spec = self.profile.body or {}
        target = None
        if spec.get("content_control_tag") or spec.get("content_control_title"):
            target = next(self._controls(spec.get("content_control_tag"), spec.get("content_control_title")), None)
            if target is None or target.getparent() is None or target.getparent().tag != w("body"):
                if target is not None:
                    self.log.warn("the body content control is not a block-level control; the report is added at the end")
                else:
                    self.log.warn("the template has no body content control %r; the report is added at the end"
                                  % (spec.get("content_control_tag") or spec.get("content_control_title")))
                target = None
            if target is not None:
                parent = target.getparent()
                idx = parent.index(target)
                parent.remove(target)
                for k, e in enumerate(elements):
                    parent.insert(idx + k, e)
                return
        if spec.get("bookmark"):
            start = next((b for b in body.iter(w("bookmarkStart")) if b.get(w("name")) == spec["bookmark"]), None)
            if start is not None:
                para = next((a for a in start.iterancestors(w("p"))), None)
                if para is not None and para.getparent() is body:
                    idx = body.index(para)
                    empty = not "".join(t.text or "" for t in para.iter(w("t"))).strip()
                    for k, e in enumerate(elements):
                        body.insert(idx + 1 + k, e)
                    if empty:
                        body.remove(para)
                    return
            self.log.warn("the template has no bookmark %r; the report is added at the end" % spec["bookmark"])
        sect = body.find(w("sectPr"))
        for e in elements:
            if sect is not None:
                sect.addprevious(e)
            else:
                body.append(e)

    # ------------------------------------------------------------ contents, lists of figures and tables
    LIST_TITLES = {"toc": "Contents", "fig": "List of figures", "tbl": "List of tables", "code": "List of listings"}

    def list_block(self, kind: str, values: Dict[str, Any]) -> List[etree._Element]:
        """A title (not numbered, not in the contents) and a placeholder the real TOC field replaces in build()."""
        out = []
        title = values.get("title", self.profile.numbering.get("title_" + kind, self.LIST_TITLES[kind]))
        if title:
            sid = self.style_id("TOC Heading", fallback=None) if self._has_style("TOC Heading") else None
            runs = [self.run(str(title))]
            if sid is None:  # no "TOC Heading" style: a bold, larger paragraph
                r = runs[0]
                r.insert(0, el("rPr", el("b"), el("sz", val=28)))
            # not numbered (TOC Heading is often based on a numbered Heading 1) and not in the contents
            off = [el("numPr", el("ilvl", val=0), el("numId", val=0)), el("outlineLvl", val=9)]
            out.append(self.para(sid, runs, keep_next=True, extra_ppr=off))
        holder = el("p")
        holder.set("{urn:pyreport}list", kind)
        try:
            levels = max(1, min(9, int(values.get("levels", 3))))
        except (TypeError, ValueError):
            levels = 3
        holder.set("{urn:pyreport}levels", str(levels))
        out.append(holder)
        return out

    def _has_style(self, name: str) -> bool:
        """True if the template has a style with this name."""
        try:
            self.doc.styles[name]
            return True
        except KeyError:
            return False

    def _resolve_lists(self, root) -> None:
        """Placeholders -> TOC fields; their shown result is the current entries (Word updates them, with pages)."""
        for holder in list(root.iter(w("p"))):
            kind = holder.get("{urn:pyreport}list")
            if kind is None:
                continue
            levels = int(holder.get("{urn:pyreport}levels") or 3)
            instr = ('TOC \\o "1-%d" \\h \\z \\u' % levels if kind == "toc"
                     else 'TOC \\h \\z \\c "%s"' % {"fig": "Figure", "tbl": "Table", "code": "Listing"}[kind])
            paras = self._list_paragraphs(kind, levels, instr)
            parent = holder.getparent()
            idx = parent.index(holder)
            parent.remove(holder)
            for k, p in enumerate(paras):
                parent.insert(idx + k, p)

    def _list_paragraphs(self, kind: str, levels: int, instr: str) -> List[etree._Element]:
        """The paragraphs of a TOC field whose shown result is the current entries."""
        if kind == "toc":
            entries = [(e["level"], self._toc_entry(e)) for e in self.struct["toc"] if e["level"] <= levels]
            styles = {k: "TOC%d" % k if self._has_style("toc %d" % k) else None for k in range(1, 10)}
        else:
            entries = [(1, text) for k, text in self._captions_written if k == kind]
            styles = {1: self.style_id("table of figures", fallback=None) if self._has_style("table of figures") else None}
        if not entries:
            entries = [(1, "Update the field (right-click ▸ Update Field, or F9) to fill this list.")]
        begin = [self.field_part("begin"), self.instr_run(instr), self.field_part("separate")]
        paras = []
        for k, (level, text) in enumerate(entries):
            runs = ([] if k else begin) + [self.run(text)]
            if k == len(entries) - 1:
                runs.append(self.field_part("end"))
            style = styles.get(level)
            extra = [] if style else [el("spacing", before=0, after=60), el("ind", left=360 * (level - 1))]
            paras.append(self.para(style, runs, extra_ppr=extra))
        return paras

    def _refresh_fields(self) -> None:
        """Fields already in the template: TOC fields get the current entries, DOCPROPERTY fields their values."""
        from .profile import CORE_PROPERTIES

        props: Dict[str, str] = {}
        for name, spec in self.profile.fields.items():
            prop, value = spec.get("document_property"), self.meta.get(name)
            if prop and value is not None:
                props[prop.lower()] = ", ".join(map(str, value)) if isinstance(value, list) else str(value)
        cp = self.doc.core_properties
        for core in CORE_PROPERTIES:
            props.setdefault(core.lower(), str(getattr(cp, core, "") or ""))
        for root in self._all_parts():
            stack: List[Dict[str, Any]] = []
            done: List[Dict[str, Any]] = []
            for r in list(root.iter(w("r"))):
                fc = r.find(w("fldChar"))
                kind = fc.get(w("fldCharType")) if fc is not None else None
                if kind == "begin":
                    stack.append({"begin": r, "instr": "", "result": [], "sep": False})
                elif kind == "separate" and stack:
                    stack[-1]["sep"] = True
                elif kind == "end" and stack:
                    f = stack.pop()
                    f["end"] = r
                    if not stack:
                        done.append(f)
                elif stack:
                    f = stack[-1]
                    if not f["sep"]:
                        f["instr"] += "".join(t.text or "" for t in r.findall(w("instrText")))
                    elif len(stack) == 1:
                        f["result"] += r.findall(w("t"))
            for f in done:
                instr = " ".join(f["instr"].split())
                m = re.match(r'DOCPROPERTY\s+"?([^"\\]+?)"?(\s+\\.*)?$', instr, re.I)
                if m:
                    value = props.get(m.group(1).strip().lower())
                    if value is not None and f["result"]:
                        f["result"][0].text = value
                        f["result"][0].set(XML_SPACE, "preserve")
                        for t in f["result"][1:]:
                            t.text = ""
                    continue
                if not instr.upper().startswith("TOC") or root is not self.doc.element:
                    continue
                c = re.search(r'\\c\s+"?(\w+)"?', instr)
                o = re.search(r'\\o\s+"(\d)-(\d)"', instr)
                kind = {"figure": "fig", "table": "tbl", "listing": "code"}.get(c.group(1).lower()) if c else "toc"
                if kind is None:
                    continue
                first, last = next(f["begin"].iterancestors(w("p")), None), next(f["end"].iterancestors(w("p")), None)
                if first is None or last is None or first.getparent() is not last.getparent():
                    continue
                parent = first.getparent()
                span = parent[parent.index(first):parent.index(last) + 1]
                if any(e.tag != w("p") for e in span):
                    continue
                paras = self._list_paragraphs(kind, int(o.group(2)) if o else 3, instr)
                idx = parent.index(first)
                for e in span:
                    parent.remove(e)
                for k, p in enumerate(paras):
                    parent.insert(idx + k, p)

    def _toc_entry(self, e: Dict[str, Any]) -> str:
        """A contents line as Word will write it: "2.1  Title", "Appendix A  Raw data"."""
        number = e["number"]
        appendix_top = number[:1].isalpha() and "." not in number
        fmt = self.formats.get("appendix") or "Appendix {n}"
        if self._heading_numbered():
            return (fmt.format(n=number) if appendix_top else number) + "  " + e["text"]
        return (fmt.format(n=number) + ": " if appendix_top else "") + e["text"]

    @staticmethod
    def field_part(kind: str) -> etree._Element:
        """A run with one field character (begin, separate or end)."""
        return el("r", el("fldChar", fldCharType=kind))

    @staticmethod
    def instr_run(instr: str) -> etree._Element:
        """A run with a field instruction."""
        it = el("instrText")
        it.text = " %s " % instr
        it.set(XML_SPACE, "preserve")
        return el("r", it)

    def _update_fields_on_open(self) -> None:
        """Set updateFields in settings.xml so Word offers to update fields (page numbers in the contents) when
        the document is opened.
        """
        settings = self.doc.settings.element
        uf = settings.find(w("updateFields"))
        if uf is None:
            uf = el("updateFields")
            settings.append(uf)
        uf.set(w("val"), "true")

    # ------------------------------------------------------------ run
    def build(self):
        """Write the whole document: fields and revision table, the body blocks, references and lists resolved,
        the body inserted, the template's own fields refreshed; returns the python-docx document.
        """
        self.fill_fields()
        self.fill_revision_table()
        body = self.blocks(self.bundle.document.doc.get("content") or [])
        container = el("body")
        for e in body:
            container.append(e)
        self._resolve_refs(container)
        self._resolve_lists(container)
        self._insert_body(list(container))
        self._refresh_fields()
        self._update_fields_on_open()
        for p in self.struct["problems"]:
            if p["kind"] == "reference":
                pass  # reported as each reference is written
        return self.doc


def export_docx(bundle, profile: Profile, path: str, log: Optional[ExportLog] = None) -> ExportLog:
    """Write *bundle* as DOCX to *path* through *profile*'s template; returns the export log."""
    writer = DocxWriter(bundle, profile, log)
    doc = writer.build()
    tmp = path + ".tmp"
    try:
        doc.save(tmp)
        os.replace(tmp, path)
    except OSError as exc:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise ExportError("cannot write %s: %s" % (path, exc), writer.log) from exc
    return writer.log
