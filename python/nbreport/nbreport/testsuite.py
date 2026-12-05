"""The manual test suite: ``python -m nbreport testsuite [folder] [--export-all]``.

Writes a folder of test reports from the cases in :mod:`nbreport.testsuite_cases`:

* one report folder per area (``01-front-matter`` …) whose notebook holds each test case: a heading cell with
  the case's id, what to look for and what to expect, then the cells that test it.  Run it in VS Code, look at the
  live numbers, export it, and compare the Word document with the expectations printed in it;
* ``12-errors/ERR-nn``: small broken reports, one per mistake;
* ``templates/``: Word documents for the template command, and ``templates/check/report.ipynb`` to export with
  each new profile;
* ``MANUAL-TESTS.md``: every case with its steps and expected result, as a checklist;
* ``results.xlsx`` (``results.csv`` without openpyxl): one row per case to record Pass / Fail / Missing.

``--export-all`` runs every test notebook of an existing suite folder in a fresh kernel (cells that end with an
error don't stop the run, the error cases need them), saves it with its outputs, exports it and writes
``export-log.txt`` with the messages of each run and export. The broken reports in ``12-errors`` are exported as
they are (ERR-04 must stay unrun). ``--no-run`` exports every notebook as it was saved.
"""

from __future__ import annotations

import base64
import csv
import io
import json
import os
import zipfile
from typing import Dict, List, Optional, Tuple

from .template import _cell
from .testsuite_cases import AREAS, Area, Case, ERRORS

KIND_TEXT = {"check": "check", "error": "error case", "probe": "probe: may not exist"}
RESULTS = ["Pass", "Fail", "Missing feature", "Not tested"]
DATE = "2026-12-04"

SETUP = """#| export: false
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
from nbreport import figure_grid, measurement_table, picture, table"""

BIB = r"""@article{friis1944,
  author  = {Friis, H. T.},
  title   = {Noise figures of radio receivers},
  journal = {Proceedings of the IRE},
  volume  = {32},
  number  = {7},
  pages   = {419--422},
  year    = {1944}
}

@book{pozar,
  author    = {Poz{\'a}r, David M.},
  title     = {Microwave Engineering},
  edition   = {4},
  publisher = {Wiley},
  address   = {Hoboken},
  year      = {2012},
  pages     = {1--732}
}
"""

YAML = """- id: report-yaml
  type: report
  title: Test report from a YAML file
  organization: Test Lab
  number: TR-0099
  revision: B
  year: 2025
"""

CSV = "Frequency,Gain,Noise\n100,18.2,1.21\n200,18.0,1.25\n400,17.6,1.32\n"


def _front(title: str, docno: str, extra: str = "", revisions: bool = True, template: str = "") -> str:
    """The front matter of a test report."""
    text = "---\ntitle: %s\ndocno: %s\nrevision: A\nauthor: Tester\napprover: Checker\ndate: %s\n" % (
        json.dumps(title, ensure_ascii=False), docno, DATE)
    if template:
        text += "template: %s\n" % template
    if revisions and "revisions:" not in extra:
        text += "revisions:\n- {rev: A, date: %s, text: Test run, author: Tester}\n" % DATE
    text += extra
    if "revisions:" in extra:  # the area's own revisions decide the revision letter
        text = text.replace("revision: A\n", "revision: C\n", 1)
    return text + "---"


def _quote(text: str) -> str:
    """*text* as Markdown block-quote lines."""
    return "\n".join("> " + line if line else ">" for line in text.split("\n"))


def expectation(case: Case) -> Tuple[str, str]:
    """("Expected", text) for checks and error cases; ("Write down", text without its own "Write down") for
    probes."""
    exp = case.expected
    if case.kind != "probe":
        return "Expected", exp
    if exp.startswith("Write down "):
        exp = exp[len("Write down "):]
        exp = exp[0].upper() + exp[1:]
    return "Write down", exp


def case_header(case: Case) -> str:
    """The Markdown cell before a case's cells: its id, title, kind and expected result."""
    kind = "" if case.kind == "check" else " *(%s)*" % KIND_TEXT[case.kind]
    return _quote("**%s · %s**%s\n\n**%s:** %s" % ((case.id, case.title, kind) + expectation(case)))


def _nb(cells: List[dict]) -> str:
    """nbformat 4 JSON for *cells*."""
    nb = {"cells": cells, "metadata": {"kernelspec": {"display_name": "Python 3", "language": "python",
                                                      "name": "python3"}, "language_info": {"name": "python"}},
          "nbformat": 4, "nbformat_minor": 5}
    return json.dumps(nb, indent=1, ensure_ascii=False) + "\n"


def area_notebook(area: Area, attachments: Optional[Dict[str, bytes]] = None) -> str:
    """The test notebook of an area: front matter, the area's heading, the setup cell and every case."""
    cells = [_cell("raw", _front("Test %s: %s" % (area.code, area.title.lower() if area.code == "FM"
                                                  else area.title), "TEST-" + area.code, area.front))]
    intro = "This notebook is part of the nbreport manual test suite (see `MANUAL-TESTS.md`). Run All, look at " \
            "each case in VS Code, export it and compare the Word document with each case's expectation. Record " \
            "the results in `results.xlsx`."
    if area.heading:
        cells.append(_cell("markdown", "# %s {#sec:start}\n\n%s" % (area.title, intro)))
    else:
        cells.append(_cell("markdown", "*%s*" % intro))
    if area.setup:
        cells.append(_cell("code", SETUP))
    for case in area.cases:
        cells.append(_cell("markdown", case_header(case)))
        for kind, text, meta in case.cells:
            c = _cell(kind, text)
            if meta.get("tags"):
                c["metadata"]["tags"] = meta["tags"]
            name = meta.get("attachment")
            if name and attachments and name in attachments:
                c["attachments"] = {name: {"image/png": base64.b64encode(attachments[name]).decode("ascii")}}
            cells.append(c)
    return _nb(cells)


# ------------------------------------------------------------------------------------------------------- files

def _png(path: str, text: str, size: Tuple[float, float], color: str) -> None:
    """A labelled sample picture drawn with matplotlib (PNG or JPEG by the file extension)."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig = plt.figure(figsize=size, dpi=100)
    fig.patch.set_facecolor(color)
    fig.text(0.5, 0.5, text, ha="center", va="center", fontsize=16, color="#1d2b3a")
    fig.savefig(path, facecolor=color)
    plt.close(fig)


def _pictures(folder: str) -> None:
    """``images/wide.png``, ``tall.png``, ``small.png`` and ``source/photo.jpg``."""
    images = os.path.join(folder, "images")
    os.makedirs(images, exist_ok=True)
    os.makedirs(os.path.join(folder, "source"), exist_ok=True)
    _png(os.path.join(images, "wide.png"), "wide.png (8 × 3)", (8, 3), "#dbe8f6")
    _png(os.path.join(images, "tall.png"), "tall.png\n(3 × 6)", (3, 6), "#fde9c8")
    _png(os.path.join(images, "small.png"), "small", (2, 1.5), "#d9f2dc")
    _png(os.path.join(folder, "source", "photo.jpg"), "photo.jpg\n(from source/)", (5, 4), "#efd9f2")


def _attachment_png() -> bytes:
    """The picture pasted into PIC-11's Markdown cell."""
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "pasted.png")
        _png(path, "pasted into the cell", (4, 2), "#f6e3db")
        with open(path, "rb") as fh:
            return fh.read()


def _write(path: str, text: str) -> None:
    """Write *text* to *path* (UTF-8), making the folder."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def _area_folder(root: str, area: Area) -> str:
    """Write an area's report folder; returns the notebook's path."""
    from .files import write_vscode

    folder = os.path.join(root, area.folder)
    os.makedirs(os.path.join(folder, "images"), exist_ok=True)
    os.makedirs(os.path.join(folder, "data"), exist_ok=True)
    attachments = {}
    if "pictures" in area.files:
        _pictures(folder)
    if "attachment" in area.files:
        attachments["pasted.png"] = _attachment_png()
    if "csv" in area.files:
        _write(os.path.join(folder, "data", "values.csv"), CSV)
    if "bib" in area.files:
        _write(os.path.join(folder, "references.bib"), BIB)
    if "yaml" in area.files:
        _write(os.path.join(folder, "extra.yaml"), YAML)
    path = os.path.join(folder, "report.ipynb")
    _write(path, area_notebook(area, attachments))
    write_vscode(folder)
    return path


ERROR_REPORTS = {
    "ERR-01": [("markdown", "# No front matter\n\nThis report has no raw cell at the top.")],
    "ERR-02": [("raw", "---\ntitle: Broken YAML\ndocno: [TEST-ERR-02\nauthor: Tester\n---"),
               ("markdown", "# Broken YAML\n\nThe front matter has an unclosed bracket.")],
    "ERR-03": [("raw", _front("", "TEST-ERR-03")), ("markdown", "# Empty title\n\nThe title is empty.")],
    "ERR-04": [("raw", _front("Never run", "TEST-ERR-04")), ("code", SETUP),
               ("markdown", "# Never run {#sec:start}\n\nThe figure @fig:notrun and table @tbl:notrun are below."),
               ("code", "#| label: fig:notrun\n#| caption: A plot that was never run.\nplt.plot([1, 2, 3])"),
               ("code", "#| label: tbl:notrun\n#| caption: A table that was never run.\ntable([[\"a\"], [1]])")],
    "ERR-05": [],
    "ERR-06": [("raw", _front("Unclosed toc", "TEST-ERR-06")),
               ("markdown", "::: toc\n\n# First {#sec:first}\n\nThis text must be in Word."),
               ("markdown", "# Second\n\nThis text too.")],
    "ERR-07": [("raw", _front("Missing template", "TEST-ERR-07", template="no-such-profile")),
               ("markdown", "# Missing template\n\nThe front matter names a profile that does not exist.")],
    "ERR-09": [("raw", _front("Måling 1", "TEST-ERR-09")),
               ("markdown", "# Måling\n\nA notebook whose file name has a space and Danish letters.")],
    "ERR-12": [("raw", _front("Invalid labels", "TEST-ERR-12")),
               ("markdown", "# Invalid labels\n\n![Space in the label.](images/small.png){#fig:with space}\n\n"
                            "![Upper-case prefix.](images/small.png){#Fig:upper}\n\nReferences: @Fig:upper.")],
}


def _error_folders(root: str) -> List[str]:
    """The broken reports of the ERR area, each in ``12-errors/<id>/``."""
    from .files import write_vscode

    written = []
    for case in ERRORS.cases:
        folder = os.path.join(root, ERRORS.folder, case.id)
        if case.id not in ERROR_REPORTS and case.id != "ERR-10":
            continue
        os.makedirs(os.path.join(folder, "images"), exist_ok=True)
        name = "Måling 1.ipynb" if case.id == "ERR-09" else "report.ipynb"
        path = os.path.join(folder, name)
        if case.id == "ERR-10":
            _write(path, "This is not a notebook, just text with an .ipynb name.\n")
        else:
            cells = [_cell(k, t) for k, t in ERROR_REPORTS[case.id]]
            _write(path, _nb(cells))
        if case.id == "ERR-12":
            _png(os.path.join(folder, "images", "small.png"), "small", (2, 1.5), "#d9f2dc")
        write_vscode(folder)
        written.append(path)
    return written


# -------------------------------------------------------------------------------------------- Word templates

def _field_runs(p, instr: str, text: str) -> None:
    """Append a complex field (``DOCPROPERTY`` / ``TOC``) with *instr* and the cached *text* to python-docx
    paragraph *p*."""
    from docx.oxml.ns import qn
    from lxml import etree

    for kind, ins, txt in (("begin", None, None), (None, instr, None), ("separate", None, None), (None, None, text),
                           ("end", None, None)):
        r = etree.SubElement(p._p, qn("w:r"))
        if kind:
            etree.SubElement(r, qn("w:fldChar")).set(qn("w:fldCharType"), kind)
        if ins:
            t = etree.SubElement(r, qn("w:instrText"))
            t.text = ins
            t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
        if txt:
            etree.SubElement(r, qn("w:t")).text = txt


def _custom_properties(path: str, props: Dict[str, str]) -> None:
    """Add custom document properties (*File ▸ Info ▸ Properties ▸ Advanced ▸ Custom*) to a .docx."""
    from xml.sax.saxutils import escape, quoteattr

    with open(path, "rb") as fh:
        zin = zipfile.ZipFile(io.BytesIO(fh.read()))
    out = io.BytesIO()
    zout = zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED)
    body = "".join('<property fmtid="{D5CDD505-2E9C-101B-9397-08002B2CF9AE}" pid="%d" name=%s><vt:lpwstr>%s'
                   '</vt:lpwstr></property>' % (k + 2, quoteattr(n), escape(v)) for k, (n, v) in
                   enumerate(props.items()))
    for item in zin.infolist():
        data = zin.read(item.filename)
        if item.filename == "[Content_Types].xml":
            data = data.replace(b"</Types>", b'<Override PartName="/docProps/custom.xml" ContentType="application/'
                                b'vnd.openxmlformats-officedocument.custom-properties+xml"/></Types>')
        elif item.filename == "_rels/.rels":
            data = data.replace(b"</Relationships>", b'<Relationship Id="rIdCustom" Type="http://schemas.'
                                b'openxmlformats.org/officeDocument/2006/relationships/custom-properties" '
                                b'Target="docProps/custom.xml"/></Relationships>')
        zout.writestr(item, data)
    zout.writestr("docProps/custom.xml", '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Properties '
                  'xmlns="http://schemas.openxmlformats.org/officeDocument/2006/custom-properties" xmlns:vt="http://'
                  'schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes">%s</Properties>' % body)
    zout.close()
    with open(path, "wb") as fh:
        fh.write(out.getvalue())


def _base_document(heading_text: bool = True, revision_table: bool = True):
    """A python-docx document with a title page (title, number, revision, author, date) and a revision table."""
    import docx

    doc = docx.Document()
    doc.add_paragraph("{{title}}", style="Title")
    doc.add_paragraph("Document {{docno}}, revision {{revision}}")
    doc.add_paragraph("Author: {{author}}   Date: {{date}}")
    if revision_table:
        doc.add_paragraph("Revisions")
        t = doc.add_table(rows=2, cols=4)
        t.style = "Table Grid"
        for i, h in enumerate(["Rev", "Date", "Description", "Author"]):
            t.cell(0, i).text = h
        for i, h in enumerate(["{{rev}}", "{{date}}", "{{text}}", "{{author}}"]):
            t.cell(1, i).text = h
    return doc


def _templates(root: str) -> List[str]:
    """The Word documents of the TPL area and the check report; returns their paths."""
    from docx.enum.text import WD_BREAK

    folder = os.path.join(root, "templates")
    os.makedirs(folder, exist_ok=True)
    written = []

    def save(doc, name):
        """Save python-docx *doc* as templates/<name>; returns the path."""
        path = os.path.join(folder, name)
        doc.save(path)
        written.append(path)
        return path

    # T01: every basic placeholder and {{body}}
    doc = _base_document()
    doc.add_paragraph("{{body}}")
    save(doc, "T01-basic.docx")

    # T02: split by formatting, spaces, case, header, footer, table cell
    import docx

    doc = docx.Document()
    p = doc.add_paragraph(style="Title")
    p.add_run("{{ti")
    p.add_run("tle}}").bold = True
    doc.add_paragraph("Number {{ DocNo }}, revision {{Revision}}")
    t = doc.add_table(rows=1, cols=2)
    t.style = "Table Grid"
    t.cell(0, 0).text = "Project"
    t.cell(0, 1).text = "{{project}}"
    doc.add_paragraph("{{body}}")
    sec = doc.sections[0]
    sec.header.paragraphs[0].text = "{{docno}} · header"
    sec.footer.paragraphs[0].text = "Footer date {{date}}"
    save(doc, "T02-split.docx")

    # T03: custom properties and DOCPROPERTY fields
    doc = _base_document()
    doc.add_paragraph("{{body}}")
    fp = doc.sections[0].footer.paragraphs[0]
    fp.add_run("Classification: ")
    _field_runs(fp, ' DOCPROPERTY "Classification" ', "old value")
    fp.add_run("   Project: ")
    _field_runs(fp, ' DOCPROPERTY "ProjectNumber" ', "old")
    path = save(doc, "T03-properties.docx")
    _custom_properties(path, {"ProjectNumber": "P-0", "Document Number": "D-0", "Classification": "Internal"})

    # T04: list placeholders in several spellings, text and a page break next to one
    doc = _base_document()
    p = doc.add_paragraph("Contents {{toc}}")
    p.add_run().add_break(WD_BREAK.PAGE)
    doc.add_paragraph("{{List of Figures}}")
    doc.add_paragraph("{{ list-of-tables }}")
    doc.add_paragraph("{{body}}")
    save(doc, "T04-lists.docx")

    # T05: no {{body}}: example text from the first Heading 1
    doc = _base_document()
    doc.add_paragraph("Introduction", style="Heading 1")
    doc.add_paragraph("EXAMPLE TEXT that the template command removes.")
    doc.add_paragraph("Background", style="Heading 2")
    doc.add_paragraph("MORE EXAMPLE TEXT.")
    save(doc, "T05-nobody.docx")

    # T06: no body, no heading
    doc = _base_document(revision_table=False)
    doc.add_paragraph("A plain template without a {{body}}-place and without headings.".replace("{{body}}", "body"))
    save(doc, "T06-plain.docx")

    # T07: a TOC field already in the document
    doc = _base_document()
    doc.add_paragraph("Table of contents")
    _field_runs(doc.add_paragraph(), ' TOC \\o "1-3" \\h \\z \\u ', "Right-click to update the contents.")
    doc.add_paragraph("{{body}}")
    save(doc, "T07-toc-field.docx")

    # T08: placeholders that are not known fields
    doc = _base_document()
    doc.add_paragraph("Customer: {{customer}}   Prepared by: {{Prepared_by}}")
    doc.add_paragraph("{{body}}")
    save(doc, "T08-unknown.docx")

    # the report to export with each profile
    from .files import write_vscode

    check = os.path.join(folder, "check")
    _pictures(check)
    front = _front("Template check report", "TEST-TPL", extra="""\
subtitle: Exported with each test profile
project: LNA-200
project_number: P-4711
classification: Confidential
customer: Example Corp.
revisions:
- {rev: A, date: 2026-10-01, text: First issue, author: Tester}
- {rev: B, date: 2026-11-01, text: Second issue, author: Tester}
- {rev: C, date: 2026-12-04, text: Template test, author: Tester}
references:
- id: ds
  title: A data sheet
  company: Acme
""")
    cells = [_cell("raw", front), _cell("code", SETUP),
             _cell("markdown", "# Introduction {#sec:intro}\n\nThe template test report: every field above is "
                               "filled, and this text is where the body goes. See @fig:check, @tbl:check and "
                               "the data sheet [@ds].\n\n## Details\n\nText on the second level."),
             _cell("code", "#| label: fig:check\n#| caption: A picture.\npicture(\"wide\")"),
             _cell("code", "#| label: tbl:check\n#| caption: A table.\ntable([[\"Item\", \"Value\"], [\"Gain\", 18.2]])"),
             _cell("markdown", "$$G = P_{out} - P_{in}$$ {#eq:check}\n\n# Results\n\nEquation @eq:check."),
             _cell("markdown", "# References\n\n::: bibliography\n:::\n\n::: appendices\n:::\n\n# Raw data\n\nText.")]
    path = os.path.join(check, "report.ipynb")
    _write(path, _nb(cells))
    write_vscode(check)
    written.append(path)
    return written


# ------------------------------------------------------------------------------------------ checklist, sheet

def _md_cell(text: str) -> str:
    """Text for a cell of a Markdown table."""
    return text.replace("|", "\\|").replace("\n", " ")


def checklist() -> str:
    """``MANUAL-TESTS.md``: how to use the suite, then every case by area."""
    n = sum(len(a.cases) for a in AREAS)
    kinds = {k: sum(1 for a in AREAS for c in a.cases if c.kind == k) for k in KIND_TEXT}
    out = ["# nbreport manual tests", "",
           "%d test cases in %d areas: %d checks, %d error cases and %d probes." % (
               n, len(AREAS), kinds["check"], kinds["error"], kinds["probe"]), "",
           "## How to use this suite", "",
           "1. Open this folder in VS Code (*File ▸ Open Folder*) and trust it. The nbreport extension must be "
           "installed (`python -m nbreport install-extension`).",
           "2. For each numbered folder: open `report.ipynb`, choose the Python with nbreport as the kernel and "
           "*Run All*. Check the VS Code part of each case in the notebook.",
           "3. Export it (*Ctrl+Shift+B*, or `python -m nbreport export <folder>/report.ipynb`). Read the messages "
           "the export prints: each error case says which message to expect.",
           "4. Open the Word document. Each case's heading cell is printed in it as a quote, with the expected "
           "result, followed by what the export made of the case.",
           "5. Record each result in `results.xlsx`: *Pass*, *Fail*, *Missing feature* or *Not tested*, with a "
           "note. For a probe, write down what happened; that is the result.",
           "6. Then the areas without notebooks: the Word templates (TPL), the commands (CLI) and the VS Code "
           "extension (VSC).", "",
           "`python -m nbreport testsuite <folder> --export-all` runs every notebook (cells that end with an error "
           "don't stop it), saves it, exports it and writes all messages to `export-log.txt`, which makes the error "
           "cases quick to check. The broken reports in `12-errors` are exported as they are. `--no-run` exports "
           "the notebooks as they were saved.", "",
           "**Kinds of case**", "",
           "- **check**: a feature that should work as described. A difference is a bug (*Fail*).",
           "- **error case**: a deliberate mistake. The expected message is the test; a crash, a traceback, a "
           "missing message or a lost document is a *Fail*.",
           "- **probe**: something that may not be supported. Write down what happens; if it should be supported, "
           "mark it *Missing feature*.", "",
           "Excel ranges (`sheet()`, `read_range()`) are not tested here.", "",
           "## Areas", ""]
    for a in AREAS:
        anchor = a.code.lower()
        where = "`%s/`" % a.folder if a.folder else "steps by hand"
        out.append("- [%s – %s](#%s) (%d cases, %s)" % (a.code, a.title, anchor, len(a.cases), where))
    for a in AREAS:
        out += ["", '<a id="%s"></a>' % a.code.lower(), "", "## %s – %s" % (a.code, a.title), "", a.intro.strip(), ""]
        if a.folder and a is not ERRORS:
            out += ["Notebook: `%s/report.ipynb`" % a.folder, ""]
        for c in a.cases:
            kind = "" if c.kind == "check" else " *(%s)*" % KIND_TEXT[c.kind]
            out += ["- [ ] **%s · %s**%s" % (c.id, c.title, kind)]
            if c.how:
                out.append("  - How: %s" % c.how)
            elif c.cells:
                out.append("  - How: the case's cells in the notebook; check VS Code and the exported document.")
            out.append("  - %s: %s" % expectation(c))
    out += ["", "## When you find a problem", "",
            "Note the case id, what you did, what happened and the export's messages. For a problem in Word, "
            "keep the `.docx`. A minimal notebook that shows the problem is the most useful thing to have when "
            "fixing it. `docs/ARCHITECTURE.md` (section 11) says where in the code each kind of change is made.", ""]
    return "\n".join(out)


def _rows() -> List[List[str]]:
    """One row per case for the results sheet."""
    rows = []
    for a in AREAS:
        for c in a.cases:
            where = c.how or ("%s/report.ipynb" % a.folder if a.folder else "")
            rows.append([c.id, a.title, KIND_TEXT[c.kind], c.title, where, c.expected, "", ""])
    return rows


HEADER = ["ID", "Area", "Kind", "Test", "Where / how", "Expected", "Result", "Notes"]


def results_sheet(path_base: str) -> str:
    """``results.xlsx`` with a Result drop-down and a summary sheet (``results.csv`` without openpyxl)."""
    rows = _rows()
    try:
        import openpyxl
        from openpyxl.formatting.rule import CellIsRule
        from openpyxl.styles import Alignment, Font, PatternFill
        from openpyxl.worksheet.datavalidation import DataValidation
    except ImportError:
        path = path_base + ".csv"
        with open(path, "w", encoding="utf-8-sig", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(HEADER)
            w.writerows(rows)
        return path
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Results"
    ws.append(HEADER)
    for r in rows:
        ws.append(r)
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="2F4A6D")
    for col, width in zip("ABCDEFGH", (10, 26, 18, 40, 45, 70, 16, 40)):
        ws.column_dimensions[col].width = width
    wrap = Alignment(wrap_text=True, vertical="top")
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = wrap
    last = len(rows) + 1
    dv = DataValidation(type="list", formula1='"%s"' % ",".join(RESULTS), allow_blank=True)
    ws.add_data_validation(dv)
    dv.add("G2:G%d" % last)
    for word, color in (("Pass", "C6EFCE"), ("Fail", "FFC7CE"), ("Missing feature", "FFEB9C"),
                        ("Not tested", "E7E6E6")):
        ws.conditional_formatting.add("G2:G%d" % last, CellIsRule(operator="equal", formula=['"%s"' % word],
                                                                  fill=PatternFill("solid", fgColor=color)))
    ws.freeze_panes = "B2"
    ws.auto_filter.ref = "A1:H%d" % last
    s = wb.create_sheet("Summary")
    s.append(["Area"] + RESULTS + ["Open", "Cases"])
    for cell in s[1]:
        cell.font = Font(bold=True)
    rng = "Results!$B$2:$B$%d" % last
    res = "Results!$G$2:$G$%d" % last
    for k, a in enumerate(AREAS, start=2):
        s.cell(k, 1, a.title)
        for j, word in enumerate(RESULTS, start=2):
            s.cell(k, j, '=COUNTIFS(%s,$A%d,%s,"%s")' % (rng, k, res, word))
        s.cell(k, len(RESULTS) + 2, '=COUNTIFS(%s,$A%d,%s,"")' % (rng, k, res))
        s.cell(k, len(RESULTS) + 3, "=COUNTIF(%s,$A%d)" % (rng, k))
    t = len(AREAS) + 2
    s.cell(t, 1, "All").font = Font(bold=True)
    for j in range(2, len(RESULTS) + 4):
        col = openpyxl.utils.get_column_letter(j)
        s.cell(t, j, "=SUM(%s2:%s%d)" % (col, col, t - 1)).font = Font(bold=True)
    s.column_dimensions["A"].width = 44
    for j in range(2, len(RESULTS) + 4):
        s.column_dimensions[openpyxl.utils.get_column_letter(j)].width = 16
    path = path_base + ".xlsx"
    wb.save(path)
    return path


# ------------------------------------------------------------------------------------------------ the commands

def new_testsuite(folder: str) -> List[str]:
    """Write the manual test suite into *folder* (new or empty); returns the main files written."""
    from .files import FilesError

    folder = os.path.abspath(folder)
    if os.path.exists(folder) and os.listdir(folder):
        raise FilesError("%s exists and is not empty" % folder)
    os.makedirs(folder, exist_ok=True)
    written = []
    for area in AREAS:
        if area.folder and area is not ERRORS:
            written.append(_area_folder(folder, area))
    written += _error_folders(folder)
    written += _templates(folder)
    md_path = os.path.join(folder, "MANUAL-TESTS.md")
    _write(md_path, checklist())
    written.append(md_path)
    written.append(results_sheet(os.path.join(folder, "results")))
    return written


def notebooks(folder: str) -> List[str]:
    """The test notebooks under a suite folder, in order (not checkpoints)."""
    found = []
    for base, dirs, files in os.walk(folder):
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))
        found += [os.path.join(base, f) for f in sorted(files) if f.endswith(".ipynb")]
    return found


def run_notebook(path: str, timeout: int = 300) -> List[str]:
    """Run every cell of the notebook at *path* in a new kernel of this Python, in the notebook's folder, as
    *Run All* would but without stopping at a cell that ends with an error, and save it with the outputs.
    Returns the lines for the log (cells that ended with an error); raises if the kernel can't be started.
    """
    import shutil
    import sys
    import tempfile

    import nbformat
    from jupyter_client.kernelspec import KernelSpecManager
    from jupyter_client.manager import KernelManager
    from nbclient import NotebookClient

    nb = nbformat.read(path, as_version=4)
    specs = tempfile.mkdtemp(prefix="nbreport-kernel-")
    try:
        # a kernel spec of its own, so the notebook runs with this Python whatever other "python3" kernels exist
        os.makedirs(os.path.join(specs, "nbreport-run"))
        _write(os.path.join(specs, "nbreport-run", "kernel.json"), json.dumps({
            "argv": [sys.executable, "-m", "ipykernel_launcher", "-f", "{connection_file}"],
            "display_name": "nbreport test run", "language": "python"}))
        km = KernelManager(kernel_name="nbreport-run", kernel_spec_manager=KernelSpecManager(kernel_dirs=[specs]))
        NotebookClient(nb, km=km, timeout=timeout, allow_errors=True,
                       resources={"metadata": {"path": os.path.dirname(os.path.abspath(path))}}).execute()
    finally:
        shutil.rmtree(specs, ignore_errors=True)
    nbformat.write(nb, path)
    lines = []
    for k, cell in enumerate(nb.cells):
        for out in cell.get("outputs") or []:
            if out.get("output_type") == "error":
                lines.append("run: cell %d ended with %s: %s" % (k + 1, out.get("ename"), out.get("evalue")))
    return lines


def export_all(folder: str, run: bool = True) -> Tuple[str, List[str]]:
    """Export every test notebook under *folder* (with *run*, run and save each first, except the broken reports
    in 12-errors); returns the path of ``export-log.txt`` and its lines.
    """
    from .export import export

    folder = os.path.abspath(folder)
    errors = os.path.join(folder, ERRORS.folder) + os.sep
    lines: List[str] = []
    for nb in notebooks(folder):
        rel = os.path.relpath(nb, folder)
        ran: List[str] = []
        if run and not nb.startswith(errors):
            try:
                ran = run_notebook(nb)
            except Exception as exc:  # the export still shows what it can
                ran = ["run: FAILED, exported as saved: %s: %s" % (type(exc).__name__, exc)]
        try:
            written, log = export(nb)
            lines.append("%s: written %s" % (rel, ", ".join(os.path.basename(w) for w in written)))
            lines += ["    " + m for m in ran + log]
        except Exception as exc:  # each failure is a result, not a reason to stop
            lines.append("%s: FAILED: %s: %s" % (rel, type(exc).__name__, exc))
            lines += ["    " + m for m in ran]
    path = os.path.join(folder, "export-log.txt")
    _write(path, "\n".join(lines) + "\n")
    return path, lines
