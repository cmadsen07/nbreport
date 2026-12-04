"""A sample company-style Word template, made with python-docx (for tests and as a starting point).

It has what company templates typically have: a title page with content
controls (Title, DocNo, Revision, Author, Approver, Date), a revision history
table in a content control (RevHistory), a ``body`` content control where the
report goes, numbered headings, the document number in the header and page
numbers in the footer.
"""

from __future__ import annotations

import io
import zipfile

from lxml import etree

from .profile import DOCX_CT, DOTX_CT, NS, W, Profile


def _q(tag: str) -> str:
    """The Clark name of a w: tag ("w:p" -> "{...main}p")."""
    p, local = tag.split(":")
    return "{%s}%s" % (W, local)


def _el(tag: str, **attrs) -> etree._Element:
    """A new WordprocessingML element with w: attributes."""
    e = etree.Element(_q(tag))
    for k, v in attrs.items():
        e.set(_q("w:" + k), str(v))
    return e


def _sdt_pr(tag: str, title: str, kind: str = "text") -> etree._Element:
    """The properties of a content control: title, tag, "showing placeholder", and text or date (yyyy-MM-dd) kind.
    """
    pr = _el("w:sdtPr")
    pr.append(_el("w:alias", val=title))
    pr.append(_el("w:tag", val=tag))
    pr.append(_el("w:showingPlcHdr"))
    if kind == "text":
        pr.append(_el("w:text"))
    elif kind == "date":
        d = _el("w:date")
        d.append(_el("w:dateFormat", val="yyyy-MM-dd"))
        pr.append(d)
    return pr


def _run(text: str) -> etree._Element:
    """A run with *text* (spaces kept)."""
    r = _el("w:r")
    t = _el("w:t")
    t.text = text
    t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    r.append(t)
    return r


def inline_control(paragraph, tag: str, title: str, placeholder: str, kind: str = "text") -> None:
    """Append an inline content control (tag, title, placeholder text) to a python-docx paragraph."""
    sdt = _el("w:sdt")
    sdt.append(_sdt_pr(tag, title, kind))
    content = _el("w:sdtContent")
    content.append(_run(placeholder))
    sdt.append(content)
    paragraph._p.append(sdt)


def block_control(doc, tag: str, title: str, elements) -> etree._Element:
    """A block content control (rich text) holding *elements* (paragraphs/tables), e.g. the body place."""
    sdt = _el("w:sdt")
    sdt.append(_sdt_pr(tag, title, "rich"))
    sdt.find("w:sdtPr/w:showingPlcHdr", NS).getparent().remove(sdt.find("w:sdtPr/w:showingPlcHdr", NS))
    content = _el("w:sdtContent")
    for e in elements:
        content.append(e)
    sdt.append(content)
    return sdt


def _field(paragraph, instr: str, cached: str) -> None:
    """Append a Word field (begin, instruction, separate, cached result, end) to a paragraph, e.g. PAGE or
    DOCPROPERTY.
    """
    for kind in ("begin",):
        r = _el("w:r")
        r.append(_el("w:fldChar", fldCharType=kind))
        paragraph._p.append(r)
    r = _el("w:r")
    it = _el("w:instrText")
    it.text = " %s " % instr
    it.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    r.append(it)
    paragraph._p.append(r)
    r = _el("w:r")
    r.append(_el("w:fldChar", fldCharType="separate"))
    paragraph._p.append(r)
    paragraph._p.append(_run(cached))
    r = _el("w:r")
    r.append(_el("w:fldChar", fldCharType="end"))
    paragraph._p.append(r)


def _heading_numbering(doc) -> None:
    """Multilevel numbering 1 / 1.1 / 1.1.1 linked to Heading 1-3, as company templates have."""
    numbering = doc.part.numbering_part.element
    abstract = _el("w:abstractNum", abstractNumId=90)
    abstract.append(_el("w:multiLevelType", val="multilevel"))
    for lvl in range(3):
        L = _el("w:lvl", ilvl=lvl)
        L.append(_el("w:start", val=1))
        L.append(_el("w:numFmt", val="decimal"))
        L.append(_el("w:pStyle", val="Heading%d" % (lvl + 1)))
        L.append(_el("w:lvlText", val=".".join("%%%d" % (k + 1) for k in range(lvl + 1))))
        L.append(_el("w:lvlJc", val="left"))
        ppr = _el("w:pPr")
        ind = _el("w:ind", left=432 + 144 * lvl, hanging=432 + 144 * lvl)
        ppr.append(ind)
        L.append(ppr)
        abstract.append(L)
    first_num = numbering.find("w:num", NS)
    if first_num is not None:
        first_num.addprevious(abstract)
    else:
        numbering.append(abstract)
    num = _el("w:num", numId=90)
    num.append(_el("w:abstractNumId", val=90))
    numbering.append(num)
    for lvl in range(3):
        style = doc.styles["Heading %d" % (lvl + 1)]
        ppr = style.element.get_or_add_pPr()
        numpr = _el("w:numPr")
        numpr.append(_el("w:ilvl", val=lvl))
        numpr.append(_el("w:numId", val=90))
        ppr.insert(0, numpr)


def build_sample_template(path: str) -> Profile:
    """Write the sample template to *path* (.dotx) and return a profile for it."""
    import docx
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt

    doc = docx.Document()
    # make sure the numbering part exists, then number the headings
    doc.add_paragraph("x", style="List Number")
    doc.element.body.remove(doc.paragraphs[-1]._p)
    _heading_numbering(doc)
    code = doc.styles.add_style("Code", 1)
    code.font.name = "Consolas"
    code.font.size = Pt(9)
    code.paragraph_format.space_after = Pt(0)

    t = doc.add_paragraph(style="Title")
    inline_control(t, "Title", "Title", "[Document title]")
    for label, tag, kind in (("Document number: ", "DocNo", "text"), ("Revision: ", "Revision", "text"),
                             ("Prepared by: ", "Author", "text"), ("Approved by: ", "Approver", "text"),
                             ("Date: ", "Date", "date")):
        p = doc.add_paragraph(label)
        inline_control(p, tag, tag, "[%s]" % tag, kind)
    doc.add_paragraph("Revision history", style="Heading 9")
    table = doc.add_table(rows=2, cols=3)
    table.style = "Table Grid"
    for c, text in enumerate(("Rev.", "Date", "Description")):
        table.rows[0].cells[c].text = text
        for run in table.rows[0].cells[c].paragraphs[0].runs:
            run.bold = True
    tbl = table._tbl
    body = doc.element.body
    body.remove(tbl)
    body.insert(len(body) - 1, block_control(doc, "RevHistory", "Revision history", [tbl]))
    doc.add_page_break()
    placeholder = doc.add_paragraph("[The report body goes here]")
    body.remove(placeholder._p)
    body.insert(len(body) - 1, block_control(doc, "body", "Body", [placeholder._p]))

    header = doc.sections[0].header.paragraphs[0]
    header.text = "Technical report "
    inline_control(header, "DocNo", "DocNo", "[DocNo]")
    footer = doc.sections[0].footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
    footer.add_run("Page ")
    _field(footer, "PAGE", "1")

    buf = io.BytesIO()
    doc.save(buf)
    src = zipfile.ZipFile(io.BytesIO(buf.getvalue()))
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as dst:
        for info in src.infolist():
            data = src.read(info.filename)
            if info.filename == "[Content_Types].xml":
                data = data.decode("utf-8").replace(DOCX_CT, DOTX_CT).encode("utf-8")
            dst.writestr(info, data)
    return Profile.from_dict({
        "name": "sample-report",
        "template": path,
        "body": {"content_control_tag": "body"},
        "fields": {
            "title": {"content_control_tag": "Title", "document_property": "title", "required": True},
            "docno": {"content_control_tag": "DocNo", "required": True},
            "revision": {"content_control_tag": "Revision"},
            "author": {"content_control_tag": "Author", "document_property": "author"},
            "approver": {"content_control_tag": "Approver"},
            "date": {"content_control_tag": "Date"},
        },
        "revision_table": {"table_tag": "RevHistory", "columns": ["rev", "date", "text"]},
        "styles": {"code": "Code"},
    })
