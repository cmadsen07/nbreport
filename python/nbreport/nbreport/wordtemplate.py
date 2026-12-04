"""Template profiles from an ordinary Word document: ``python -m nbreport template "My report.docx"``.

Write the report template in Word the way the report should look (cover
page, headers and footers, styles, numbered headings …) and mark where the
report's data goes with placeholders:

* ``{{title}}``, ``{{docno}}``, ``{{revision}}``, ``{{author}}``,
  ``{{approver}}``, ``{{date}}``, ``{{subtitle}}`` … anywhere: in the body,
  in tables, text boxes, headers and footers.  Any other name works too
  (``{{project}}``, ``{{customer}}``): it is filled from the front-matter key
  of that name.  A placeholder may use several Word formats; the first
  character's format is kept.
* ``{{body}}`` alone in a paragraph: where the report's text goes.  Without
  it, everything from the first "Heading 1" paragraph to the end is taken as
  example text and replaced by the report (``--keep-content`` keeps it and
  puts the report at the end).
* a table row with ``{{rev}}``, ``{{date}}``, ``{{text}}`` (or ``{{author}}``,
  ``{{description}}`` …) in its cells: the revision history; that row is
  repeated for each entry of ``revisions:`` in the front matter.

Content controls that are already in the document (tagged or titled
``Title``, ``DocNo`` …) are used as they are.

The command converts the placeholders to content controls, saves the
template and a profile (``<name>.json``) in PyReport's template folder, prints
what it found and writes a check document that uses every element (headings,
appendix, figures, tables, equation, code, references) so you can see the
result in Word at once.
"""

from __future__ import annotations

import copy
import io
import os
import random
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from lxml import etree

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
PLACEHOLDER = re.compile(r"\{\{\s*([A-Za-z_][A-Za-z0-9_.\-]*)\s*\}\}")
BODY_KEYS = ("body", "content", "report", "text_body")
# {{toc}}, {{list_of_figures}}, {{List of tables}} ...: Word TOC fields (see pyreport.export.profile.LIST_FIELDS)
LIST_PLACEHOLDER = re.compile(r"\{\{\s*([A-Za-z][A-Za-z0-9_ .\-]*?)\s*\}\}")


def _list_key(key: str):
    """(what, TOC instruction) if a placeholder name means the contents or a list ("toc", "List of figures" ...),
    else None.
    """
    from pyreport.export.profile import list_field

    return list_field(key)


DOCPROPERTY = re.compile(r'DOCPROPERTY\s+"?([^"\\]+?)"?(?:\s+\\|\s*$)')
REV_COLUMNS = {"rev": "rev", "revision": "rev", "version": "rev", "date": "date", "text": "text",
               "description": "text", "change": "text", "changes": "text", "comment": "text", "author": "author",
               "by": "author", "approver": "approver", "approved": "approver"}
DEFAULT_FILE = "default-profile.txt"


def w(tag: str) -> str:
    """The Clark name of a WordprocessingML tag ("p" -> "{...wordprocessingml/2006/main}p"), for lxml."""
    return "{%s}%s" % (W, tag)


def el(tag: str, **attrs) -> etree._Element:
    """A new WordprocessingML element with w: attributes: el("fldChar", fldCharType="begin")."""
    e = etree.Element(w(tag))
    for k, v in attrs.items():
        e.set(w(k), str(v))
    return e


class TemplateError(ValueError):
    """The Word document can't be used (missing, not .docx/.dotx, open in Word ...); the message is meant for the
    user.
    """
    pass


@dataclass
class Report:
    """What convert_template found: the fields and where they are, how the body place was found, the revision
    table's columns, how many example paragraphs were removed, document properties, lists, and warnings.
    summary() prints it.
    """
    fields: Dict[str, List[str]] = field(default_factory=dict)       # front-matter key -> where ("body", "header")
    body: str = ""                                                    # how the body place was found
    revision_columns: List[str] = field(default_factory=list)
    removed_paragraphs: int = 0
    warnings: List[str] = field(default_factory=list)
    properties: Dict[str, str] = field(default_factory=dict)          # document property -> front-matter key
    lists: List[str] = field(default_factory=list)                     # "contents", "list of figures" …


# ----------------------------------------------------------------------- runs

def _simple(run) -> bool:
    """A run of only text (and its format): it can be split anywhere."""
    return all(c.tag in (w("rPr"), w("t")) for c in run)


def _run_text(run) -> str:
    r"""The text of a run; tabs, breaks and field characters count as one \x00 each, so a placeholder can't match
    across them.
    """
    out = []
    for c in run:
        if c.tag == w("t"):
            out.append(c.text or "")
        elif c.tag != w("rPr"):
            out.append("\x00")  # a tab, break, field char …: never part of a placeholder
    return "".join(out)


def _set_run_text(run, text: str) -> None:
    """Replace a run's text (keeping its formatting)."""
    for t in run.findall(w("t")):
        run.remove(t)
    t = el("t")
    t.text = text
    t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    run.append(t)


def _split(run, offset: int):
    """Split a simple run at *offset*; returns the second part (a new run after it)."""
    text = _run_text(run)
    second = copy.deepcopy(run)
    _set_run_text(run, text[:offset])
    _set_run_text(second, text[offset:])
    run.addnext(second)
    return second


def _segments(p) -> List[Tuple[Any, int, int]]:
    """(run, start, end) for each run of a paragraph: where its text sits in the paragraph's text."""
    segs, pos = [], 0
    for r in p:
        if r.tag != w("r"):
            continue
        t = _run_text(r)
        segs.append((r, pos, pos + len(t)))
        pos += len(t)
    return segs


def _para_text(p) -> str:
    """The text of a paragraph's direct runs (see _run_text)."""
    return "".join(_run_text(r) for r in p if r.tag == w("r"))


def _new_sdt(key: str, block: bool = False):
    """A new content control (w:sdt) tagged and titled *key*; returns (sdt, its sdtContent)."""
    sdt = el("sdt")
    pr = el("sdtPr")
    pr.append(el("alias", val=key))
    pr.append(el("tag", val=key))
    pr.append(el("id", val=random.randint(1, 2 ** 31 - 1)))
    sdt.append(pr)
    content = el("sdtContent")
    sdt.append(content)
    return sdt, content


def _wrap_placeholder(p, start: int, end: int, key: str) -> bool:
    """Make the text [start, end) of paragraph *p* an inline content control tagged *key*."""
    segs = _segments(p)
    first = next(((r, a, b) for r, a, b in segs if a <= start < b), None)
    last = next(((r, a, b) for r, a, b in segs if a < end <= b), None)
    if first is None or last is None or not _simple(first[0]) or not _simple(last[0]):
        return False
    r0, a0, _ = first
    if start > a0:
        r0 = _split(r0, start - a0)
        if last[0] is first[0]:
            last = (r0, start, last[2])
    r1, a1, _ = last
    if end - a1 < len(_run_text(r1)):
        _split(r1, end - a1)
    runs, cur = [], r0
    while cur is not None:
        if cur.tag == w("r"):
            runs.append(cur)
        if cur is r1:
            break
        cur = cur.getnext()
    if not runs or runs[-1] is not r1:
        return False
    sdt, content = _new_sdt(key)
    rpr = r0.find(w("rPr"))
    if rpr is not None:
        sdt.find(w("sdtPr")).insert(0, copy.deepcopy(rpr))
    r0.addprevious(sdt)
    _set_run_text(r0, "{{%s}}" % key)
    content.append(r0)
    for r in runs[1:]:
        r.getparent().remove(r)
    return True


# ----------------------------------------------------------------------- the document

def _parts(doc) -> List[Tuple[str, Any]]:
    """The parts placeholders can be in: ("body", the document) and each distinct header and footer (first-page and
    even-page ones too).
    """
    parts = [("body", doc.element)]
    seen = {id(doc.element)}
    for s in doc.sections:
        for kind, hf in (("header", s.header), ("footer", s.footer), ("header", s.first_page_header),
                         ("footer", s.first_page_footer), ("header", s.even_page_header), ("footer", s.even_page_footer)):
            try:
                if hf.is_linked_to_previous:
                    continue
                e = hf._element
            except Exception:
                continue
            if id(e) not in seen:
                seen.add(id(e))
                parts.append((kind, e))
    return parts


def _field_name(key: str) -> str:
    """{{Prepared_by}} -> author (PyReport's name), {{project}} -> project."""
    from pyreport.export.profile import KNOWN_FIELDS, _norm

    n = _norm(key)
    for name, aliases in KNOWN_FIELDS.items():
        if n in aliases:
            return name
    return key


def _property_key(prop: str) -> str:
    """A document property's front-matter key: "Document Number" -> docno, "ProjectNumber" -> project_number."""
    known = _field_name(prop)
    if known != prop:
        return known
    key = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", prop.strip())
    key = re.sub(r"[^A-Za-z0-9]+", "_", key).strip("_").lower()
    return key or prop


def _style_id(doc, name: str) -> Optional[str]:
    """The style id for a style name in the document, or None if it has no such style."""
    try:
        return doc.styles[name].style_id
    except KeyError:
        return None


def _revision_table(doc, rep: Report) -> Optional[Dict[str, Any]]:
    """A table with a row of {{rev}} {{date}} {{text}}: tagged by its title (alt text) "Revisions"."""
    for tbl in doc.element.body.iter(w("tbl")):
        rows = tbl.findall(w("tr"))
        for i, tr in enumerate(rows):
            cells = tr.findall(w("tc"))
            keys = []
            for tc in cells:
                found = [m.group(1) for p in tc.iter(w("p")) for m in PLACEHOLDER.finditer(_para_text(p))]
                keys.append(found[0] if found else None)
            cols = [REV_COLUMNS.get(k.lower()) if k else None for k in keys]
            if "rev" not in cols and not ("date" in cols and "text" in cols):
                continue
            for tc in cells:  # the placeholders go; the cells' formats stay
                for p in tc.iter(w("p")):
                    if PLACEHOLDER.search(_para_text(p)):
                        for t in p.iter(w("t")):
                            t.text = ""
            if i == 0:
                rep.warnings.append("the revision table has no header row above the {{rev}} row; "
                                    "its first row would stay empty in reports")
            header = rows[0] if i > 0 else None
            for other in rows:
                if other is not tr and other is not header:
                    tbl.remove(other)
            pr = tbl.find(w("tblPr"))
            if pr is None:
                pr = el("tblPr")
                tbl.insert(0, pr)
            for old in pr.findall(w("tblCaption")):
                pr.remove(old)
            desc = pr.find(w("tblDescription"))
            cap = el("tblCaption", val="Revisions")
            (desc.addprevious(cap) if desc is not None else pr.append(cap))
            rep.revision_columns = [c or "" for c in cols]
            return {"table_caption": "Revisions", "columns": [c or "" for c in cols]}
    return None


def _isolate(p, start: int, end: int):
    """Move the text [start, end) of paragraph *p* into a paragraph of its own (the text before stays in *p*,
    the text after goes to a new paragraph after it). Returns the new paragraph, or None if it can't be split."""
    segs = _segments(p)
    first = next(((r, a, b) for r, a, b in segs if a <= start < b), None)
    last = next(((r, a, b) for r, a, b in segs if a < end <= b), None)
    if first is None or last is None or not _simple(first[0]) or not _simple(last[0]):
        return None
    r0, a0, _ = first
    if start > a0:
        r0 = _split(r0, start - a0)
        if last[0] is first[0]:
            last = (r0, start, last[2])
    r1, a1, _ = last
    if end - a1 < len(_run_text(r1)):
        _split(r1, end - a1)
    if r0.getparent() is not p or r1.getparent() is not p:
        return None  # inside a hyperlink, content control …
    ppr = p.find(w("pPr"))
    mid, after = el("p"), el("p")
    for q in (mid, after):
        if ppr is not None:
            pp = copy.deepcopy(ppr)
            for e in pp.findall(w("pageBreakBefore")) + pp.findall(w("sectPr")):
                pp.remove(e)
            q.append(pp)
    kids = list(p)
    i0, i1 = kids.index(r0), kids.index(r1)
    for e in kids[i0:i1 + 1]:
        mid.append(e)
    for e in kids[i1 + 1:]:
        if e.tag != w("pPr"):
            after.append(e)
    p.addnext(mid)
    if len([e for e in after if e.tag != w("pPr")]):
        mid.addnext(after)
        if _blank(after):
            after.getparent().remove(after)
    if _blank(p):
        sect = ppr.find(w("sectPr")) if ppr is not None else None
        if sect is None:
            p.getparent().remove(p)
    return mid


def _blank(p) -> bool:
    """A paragraph with nothing visible: only spaces, no breaks, pictures, fields, bookmarks used by anything."""
    return all(e.tag in (w("pPr"), w("r"), w("proofErr"), w("bookmarkStart"), w("bookmarkEnd")) for e in p) \
        and _para_text(p).strip() == ""


def _list_fields(doc, rep: Report) -> None:
    """{{toc}}, {{list_of_figures}}, {{list_of_tables}} -> Word TOC fields, each in a paragraph of its own.

    Text or a page break next to the placeholder ("Contents {{toc}}") stays, in its own paragraph."""
    for where, root in _parts(doc):
        for p in list(root.iter(w("p"))):
            matches = [m for m in LIST_PLACEHOLDER.finditer(_para_text(p)) if _list_key(m.group(1))]
            for m in reversed(matches):
                key = m.group(1)
                name, instr = _list_key(key)
                if where != "body":
                    rep.warnings.append("{{%s}} is in the %s; the %s can only be in the page itself (it was left "
                                        "as it is)" % (key, where, name))
                    continue
                q = _isolate(p, m.start(), m.end())
                if q is None:
                    rep.warnings.append("{{%s}} could not be converted to the %s (it runs across a tab, line break "
                                        "or field); retype it in one go" % (key, name))
                    continue
                rpr = next((r.find(w("rPr")) for r in q.findall(w("r")) if r.find(w("rPr")) is not None), None)
                for r in q.findall(w("r")):
                    q.remove(r)

                def run(*kids):
                    r = el("r")
                    if rpr is not None:
                        r.append(copy.deepcopy(rpr))
                    for k in kids:
                        r.append(k)
                    return r

                it = el("instrText")
                it.text = " %s " % instr
                it.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
                t = el("t")
                t.text = "The %s is filled in when the report is exported." % name
                for r in (run(el("fldChar", fldCharType="begin")), run(it), run(el("fldChar", fldCharType="separate")),
                          run(t), run(el("fldChar", fldCharType="end"))):
                    q.append(r)
                rep.lists.append(name)


def _properties(doc) -> List[str]:
    """The custom document properties, and the ones DOCPROPERTY fields show (also when not defined yet)."""
    names: List[str] = []
    try:
        part = doc.part.package.part_related_by(
            "http://schemas.openxmlformats.org/officeDocument/2006/relationships/custom-properties")
        names += [p.get("name") for p in etree.fromstring(part.blob) if p.get("name")]
    except Exception:
        pass
    from pyreport.export.profile import CORE_PROPERTIES

    for _where, root in _parts(doc):
        instr = "".join(t.text or "" for t in root.iter(w("instrText")))
        simple = " ".join(f.get(w("instr")) or "" for f in root.iter(w("fldSimple")))
        for m in DOCPROPERTY.finditer(instr + " " + simple):
            name = m.group(1).strip()
            if name and name not in names and name.lower().replace(" ", "_") not in CORE_PROPERTIES:
                names.append(name)
    return names


def _top(e, body):
    """The ancestor of *e* that is a direct child of *body* (the paragraph or table it belongs to)."""
    while e is not None and e.getparent() is not body:
        e = e.getparent()
    return e


def _body_place(doc, rep: Report, keep_content: bool) -> None:
    """Put a block content control tagged "body" where the report goes."""
    body = doc.element.body
    for p in list(body.iter(w("p"))):
        text = _para_text(p).strip()
        m = PLACEHOLDER.fullmatch(text)
        if m and m.group(1).lower() in BODY_KEYS:
            top = _top(p, body)
            if top is not p:
                rep.warnings.append("{{%s}} must be a paragraph of its own in the page, not in a table or "
                                    "text box; it is ignored" % m.group(1))
                continue
            sdt, content = _new_sdt("body", block=True)
            p.addprevious(sdt)
            for r in p.findall(w("r")):
                p.remove(r)
            content.append(p)
            rep.body = "{{%s}}" % m.group(1)
            return
    h1 = _style_id(doc, "Heading 1")
    final_sect = body.find(w("sectPr"))
    start = None
    if not keep_content and h1:
        for e in body:
            ps = e.find(w("pPr") + "/" + w("pStyle")) if e.tag == w("p") else None
            if ps is not None and ps.get(w("val")) == h1:
                start = e
                break
    sdt, content = _new_sdt("body", block=True)
    content.append(el("p"))
    if start is not None:
        start.addprevious(sdt)
        cur = sdt.getnext()
        while cur is not None and cur is not final_sect:
            nxt = cur.getnext()
            sect = cur.find(w("pPr") + "/" + w("sectPr")) if cur.tag == w("p") else None
            if sect is not None:  # a section break (e.g. a landscape page) stays
                for c in list(cur):
                    if c.tag != w("pPr"):
                        cur.remove(c)
            elif cur.tag in (w("p"), w("tbl"), w("sdt")):
                body.remove(cur)
                rep.removed_paragraphs += 1
            cur = nxt
        rep.body = "from the first Heading 1 (the example text after it was removed)"
    else:
        (final_sect.addprevious(sdt) if final_sect is not None else body.append(sdt))
        rep.body = "at the end of the document" + (" (after the kept content)" if keep_content else
                                                   " (no {{body}} and no Heading 1 found)")


def convert_template(src: str, dest: str, keep_content: bool = False) -> Report:
    """Turn the placeholders of the Word document *src* into content controls; save it as *dest* (.docx)."""
    import docx
    from pyreport.export.profile import template_bytes_as_docx

    if not os.path.isfile(src):
        raise TemplateError("no such file: %s" % src)
    if os.path.splitext(src)[1].lower() not in (".docx", ".dotx", ".docm", ".dotm"):
        raise TemplateError("%s is not a Word document (.docx or .dotx); save it as one in Word first" % src)
    try:
        doc = docx.Document(io.BytesIO(template_bytes_as_docx(src)))
    except Exception as exc:
        raise TemplateError("cannot open %s: %s (is it open in Word? close it and try again)" % (src, exc)) from None
    rep = Report()
    _body_place(doc, rep, keep_content)
    _list_fields(doc, rep)
    for prop in _properties(doc):
        rep.properties[prop] = _property_key(prop)
    rev = _revision_table(doc, rep)
    for where, root in _parts(doc):
        for p in list(root.iter(w("p"))):
            for m in reversed(list(PLACEHOLDER.finditer(_para_text(p)))):
                key = m.group(1)
                if key.lower() in BODY_KEYS or _list_key(key):
                    continue  # the body / a list: never a field (a list left here could not be converted)
                name = _field_name(key)
                if _wrap_placeholder(p, m.start(), m.end(), name):
                    rep.fields.setdefault(name, [])
                    if where not in rep.fields[name]:
                        rep.fields[name].append(where)
                else:
                    rep.warnings.append("{{%s}} in the %s could not be converted (it runs across a tab, line "
                                        "break or field); retype it in one go" % (key, where))
    os.makedirs(os.path.dirname(os.path.abspath(dest)) or ".", exist_ok=True)
    doc.save(dest)
    rep.revision = rev  # type: ignore[attr-defined]
    return rep


# ----------------------------------------------------------------------- profiles

def default_profile_name() -> Optional[str]:
    """The name in default-profile.txt in the profiles folder (set by --default / --set-default), or None."""
    from pyreport.export.profile import profiles_dir

    try:
        with open(os.path.join(profiles_dir(), DEFAULT_FILE), encoding="utf-8") as fh:
            return fh.read().strip() or None
    except OSError:
        return None


def set_default(name: str) -> None:
    """Make *name* the default profile (writes default-profile.txt)."""
    from pyreport.export.profile import profiles_dir

    with open(os.path.join(profiles_dir(), DEFAULT_FILE), "w", encoding="utf-8") as fh:
        fh.write(name + "\n")


def make_profile(src: str, name: Optional[str] = None, keep_content: bool = False, default: bool = False,
                 check: bool = True) -> Tuple[Any, Report, Optional[str]]:
    """(profile, report, check document path) for the Word document *src*."""
    from pyreport.export.profile import Profile, inspect_template, profiles_dir, suggest_profile

    name = (name or os.path.splitext(os.path.basename(src))[0]).strip()
    if not name or re.search(r'[<>:"/\\|?*]', name):
        raise TemplateError("%r cannot be a profile name (it is also a file name)" % name)
    folder = os.path.join(profiles_dir(), name)
    dest = os.path.join(folder, name + ".docx")
    rep = convert_template(src, dest, keep_content)
    prof = suggest_profile(dest, name)
    prof.template = os.path.join(name, name + ".docx").replace(os.sep, "/")  # relative to the profile
    for fname in rep.fields:
        if fname not in prof.fields:
            prof.fields[fname] = {"content_control_tag": fname}
        if fname in ("title", "docno"):
            prof.fields[fname]["required"] = True
    for prop, fname in rep.properties.items():   # custom document properties (and DOCPROPERTY fields)
        prof.fields.setdefault(fname, {})["document_property"] = prop
    for core in ("title", "author"):             # the file's own properties too (Word's File ▸ Info, PDF metadata)
        prof.fields.setdefault(core, {}).setdefault("document_property", core)
    prof.body = {"content_control_tag": "body"}
    if getattr(rep, "revision", None):
        prof.revision_table = rep.revision  # type: ignore[attr-defined]
    info = inspect_template(dest)
    styles = set(info.paragraph_styles)
    for role, candidates in (("body", ["Body Text", "Body", "Text"]), ("caption", ["Caption"]),
                             ("code", ["Code", "Source Code", "HTML Preformatted"]), ("quote", ["Quote"]),
                             ("bibliography", ["Bibliography", "References"]),
                             ("list_paragraph", ["List Paragraph"])):
        hit = next((c for c in candidates if c in styles), None)
        if hit:
            prof.styles[role] = hit
    fallback = prof.styles.get("body") if prof.styles.get("body") in styles else "Normal"
    for role in ("bibliography", "quote", "list_paragraph"):
        if prof.styles.get(role) not in styles:
            prof.styles[role] = fallback          # rather than a warning in every export
    if prof.styles.get("caption") not in styles:
        prof.styles["caption"] = fallback
    prof.save(os.path.join(profiles_dir(), name + ".json"))
    if default:
        set_default(name)
    prof._template_lists = bool(rep.lists)  # type: ignore[attr-defined]
    check_path = write_check(prof, os.path.join(folder, name + " - check.docx")) if check else None
    return prof, rep, check_path


CHECK_MD = """---
title: Template check
subtitle: Every element of a report
docno: DOC-0001
revision: B
author: A. Author
approver: B. Approver
date: 2026-01-31
{extra}revisions:
  - rev: A
    date: 2025-12-01
    text: First issue
    author: A. Author
  - rev: B
    date: 2026-01-31
    text: Limits updated
    author: A. Author
---

{lists}# Introduction {{#sec:intro}}

Body text with **bold**, *italic*, ==highlighted== and `code`.  The limits come from the data sheet
[@check-ds] and the standard @check-std.  The results are in @sec:results, the raw data in @sec:raw
(@fig:check and @tbl:check).

- a bullet
- another bullet

1. a numbered item
2. another one

## A second-level heading

### A third-level heading

# Results {{#sec:results}}

Table: Measured values. {{#tbl:check}}

| Parameter | Min | Typ | Max | Unit |
|-----------|----:|----:|----:|------|
| Gain      | 18  | 20  | 22  | dB   |
| NF        |     | 2.1 | 3   | dB   |

$$ G = 10 \\log_{{10}} \\frac{{P_{{out}}}}{{P_{{in}}}} $$ {{#eq:check}}

```python {{#code:check}}
gain = 10 * log10(p_out / p_in)
```

> A quote, for remarks.

# References

::: bibliography
:::

::: appendices
:::

# Raw data {{#sec:raw}}

![A picture: the appendix's figures are numbered like the others.](check.png){{#fig:check width=40%}}

## Sweep

Appendix text.
"""


def _png() -> bytes:
    """A small checkered PNG, built without any library: the picture in the check document."""
    import struct
    import zlib

    w_, h_ = 160, 90
    rows = []
    for y in range(h_):
        row = bytearray([0])
        for x in range(w_):
            row += bytes((40 + x, 90 + y, 200)) if (x // 20 + y // 15) % 2 else bytes((230, 235, 245))
        rows.append(bytes(row))

    def chunk(kind, data):
        """One PNG chunk: length, type, data, CRC."""
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xffffffff)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w_, h_, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"".join(rows))) + chunk(b"IEND", b""))


def write_check(prof, out: str) -> str:
    """A document that uses every element through the profile, to look at in Word."""
    import json
    import shutil
    import tempfile

    from .export import export

    tmp = tempfile.mkdtemp(prefix="nbreport-check-")
    try:
        extra = "".join("%s: Example %s\n" % (k, k) for k in prof.fields
                        if k not in ("title", "subtitle", "docno", "revision", "author", "approver", "date"))
        lists = "" if getattr(prof, "_template_lists", False) else (
            "::: toc\n:::\n\n::: figures\n:::\n\n::: tables\n:::\n\n::: pagebreak\n:::\n\n")
        md = CHECK_MD.format(extra=extra, lists=lists)
        front, body = md.split("\n---\n", 1)
        with open(os.path.join(tmp, "check.png"), "wb") as fh:
            fh.write(_png())
        with open(os.path.join(tmp, "references.yaml"), "w", encoding="utf-8") as fh:
            fh.write("- id: check-ds\n  title: Example amplifier data sheet\n  company: Example Corp.\n  revision: C\n"
                     "  year: 2024\n- id: check-std\n  title: Example test standard\n  organization: IEC\n"
                     "  number: IEC 00000-1\n  edition: 2\n  year: 2020\n")
        nb = {"cells": [{"cell_type": "raw", "metadata": {}, "source": front + "\n---"},
                        {"cell_type": "markdown", "metadata": {}, "source": body}],
              "metadata": {}, "nbformat": 4, "nbformat_minor": 5}
        path = os.path.join(tmp, "check.ipynb")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(nb, fh)
        written, log = export(path, os.path.splitext(out)[0], prof.path)
        shutil.copyfile(written[0], out) if written[0] != out else None
        out_log = [line for line in log if "is empty" not in line]
        write_check.log = out_log  # type: ignore[attr-defined]
        return out
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def summary(prof, rep: Report, check_path: Optional[str]) -> List[str]:
    """The lines the template command prints: the profile, where the report text goes, each field and where it is
    (placeholders, content controls, document properties), fields not in the template, lists, the revision
    table, styles, warnings and the check document.
    """
    from pyreport.export.profile import KNOWN_FIELDS

    lines = ["Profile %r: %s" % (prof.name, prof.path), "Template: %s" % prof.template_path(), ""]
    lines.append("Report text: " + rep.body + (" (%d paragraphs/tables removed)" % rep.removed_paragraphs
                                              if rep.removed_paragraphs else ""))
    if prof.fields:
        lines.append("Fields (front-matter key <- place in the template):")
        for k, spec in prof.fields.items():
            places = list(rep.fields.get(k, []))
            if not places and (spec.get("content_control_tag") or spec.get("content_control_title")):
                places.append("content control %s" % (spec.get("content_control_tag") or spec.get("content_control_title")))
            if spec.get("document_property"):
                prop = spec["document_property"]
                places.append(("custom property %r" % prop) if prop in rep.properties else "file property %s" % prop)
            where = ", ".join(places)
            lines.append("  %-*s <- %s%s" % (max(10, max(len(f) for f in prof.fields)), k, where, "  (required)" if spec.get("required") else ""))
    def placed(k):
        """True if the template has a place for field *k* (a content control or a custom property)."""
        spec = prof.fields.get(k) or {}
        return bool(spec.get("content_control_tag") or spec.get("content_control_title")
                    or spec.get("document_property") in rep.properties)
    missing = [k for k in KNOWN_FIELDS if not placed(k)]
    if missing:
        lines.append("Not in the template (add {{%s}} where they should go if you want them): %s"
                     % (missing[0], ", ".join(missing)))
    if rep.lists:
        lines.append("Lists in the template: " + ", ".join(rep.lists) + " (Word fields, filled with the report's headings, figures and tables by every export)")
    if prof.revision_table:
        lines.append("Revision history: the table titled %r, columns %s"
                     % (prof.revision_table.get("table_caption") or prof.revision_table.get("table_tag"),
                        ", ".join(c or "(empty)" for c in prof.revision_table.get("columns", []))))
    else:
        lines.append("Revision history: none (a table row with {{rev}} {{date}} {{text}} makes one)")
    lines.append("Styles: " + ", ".join("%s=%s" % (k, v) for k, v in prof.styles.items() if k != "heading")
                 + "  (change them in the profile .json)")
    for wmsg in rep.warnings:
        lines.append("warning: " + wmsg)
    for line in getattr(write_check, "log", []) if check_path else []:
        if line.startswith(("warning", "error")):
            lines.append("check: " + line)
    if check_path:
        lines += ["", "Check document (open it in Word and press F9 / Ctrl+A, F9 to update fields): %s" % check_path]
    lines += ["", "Use it in a report's front matter:  template: %s" % prof.name]
    return lines


def list_lines() -> List[str]:
    """The lines of template --list: each profile and its template file, * for the default."""
    from pyreport.export.profile import list_profiles

    default = default_profile_name()
    out = []
    for p in list_profiles():
        out.append("%s %-24s %s" % ("*" if p.name == default else " ", p.name, p.template_path()))
    if not out:
        return ["No template profiles yet: python -m nbreport template \"My template.docx\""]
    return out + ([] if not default else ["", "* the default (used when a report names no template)"])
