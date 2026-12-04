"""The reference list, appendices and template profiles made from a Word document.

Run from the nbreport folder:  python -m pytest -q tests/test_references_appendices_templates.py
"""

import json
import os
import re
import zipfile

import pytest

from nbreport import references as R
from nbreport.convert import convert


def _nb(folder, cells, front="title: T\ndocno: X"):
    raw = [{"cell_type": "raw", "metadata": {}, "source": "---\n%s\n---" % front}] if front is not None else []
    nb = {"cells": raw + [{"cell_type": "markdown", "metadata": {}, "source": c} for c in cells],
          "metadata": {}, "nbformat": 4, "nbformat_minor": 5}
    path = os.path.join(str(folder), "report.ipynb")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(nb, fh)
    return path


def _structure(c):
    from pyreport.model.structure import structure

    return structure(c.bundle.document.doc, c.bundle.library)


def _paragraphs(docx_path, part="word/document.xml"):
    xml = zipfile.ZipFile(docx_path).read(part).decode("utf-8")
    out = []
    for p in re.findall(r"<w:p[ >].*?</w:p>", xml, re.S):
        style = re.search(r'<w:pStyle w:val="([^"]+)"', p)
        text = "".join(re.findall(r"<w:(?:t|instrText)(?: [^>]*)?>([^<]*)<", p))
        out.append((style.group(1) if style else "", text, "<w:numId" in p))
    return out


# ----------------------------------------------------------------------- references

def test_friendly_entries():
    it = R.to_csl({"id": "ds", "title": "Data sheet", "company": "Acme", "revision": "C", "date": "2024-03",
                   "url": "https://x", "author": "Smith, J. and Ann Lee"})
    assert it["publisher"] == "Acme" and it["version"] == "C" and it["URL"] == "https://x"
    assert it["issued"] == {"date-parts": [[2024, 3]]} and it["type"] == "document"
    assert it["author"] == [{"family": "Smith", "given": "J."}, {"literal": "Ann Lee"}]
    assert R.to_csl({"id": "s", "number": "IEC 61000-4-2"})["type"] == "standard"
    from pyreport.model.structure import reference_text

    assert reference_text(it) == "J. Smith and Ann Lee, Data sheet, rev. C, Acme, 2024. https://x"
    for bad in ({"title": "no id"}, {"id": "a b"}, {"id": "fig:x"}, {"id": "x."}):
        with pytest.raises(R.ReferenceError):
            R.to_csl(bad)


def test_sources_front_matter_files_and_bib(tmp_path):
    (tmp_path / "references.yaml").write_text("- {id: a, title: From YAML}\n", encoding="utf-8")
    (tmp_path / "more.bib").write_text("@manual{b, title={From BibTeX}, organization={Org}, year={2020}}\n"
                                       "@manual{a, title={Twice}}\n", encoding="utf-8")
    items, warnings, files = R.load({}, str(tmp_path))                      # found next to the notebook
    assert [i["id"] for i in items] == ["a"] and warnings == []
    items, warnings, files = R.load({"references": ["references.yaml", "more.bib", {"id": "c", "title": "Inline"}]},
                                    str(tmp_path))
    assert [i["id"] for i in items] == ["a", "b", "c"]
    assert any("defined twice" in w for w in warnings)
    items, warnings, _ = R.load({"references": "missing.yaml"}, str(tmp_path))
    assert items == [] and "missing.yaml" in warnings[0]


def test_citations_numbered_and_listed(tmp_path):
    path = _nb(tmp_path, ["# Intro\n\nSee [@b; @a, p. 4] and @a. Mail x@y.com.", "# Results\n\nText."],
               front="title: T\nreferences:\n- {id: a, title: Doc A, organization: Org}\n- {id: b, title: Doc B}")
    c = convert(path)
    assert c.warnings == []
    assert "references" not in c.bundle.document.meta                      # not a document field
    st = _structure(c)
    assert st["citations"] == {"b": "1", "a": "2"}
    assert [e["text"] for e in st["bibliography"]] == ["Doc B.", "Doc A, Org."]
    # no ::: bibliography: one is added at the end, with a heading
    assert c.markdown.rstrip().endswith("# References\n\n::: bibliography\n:::")
    assert [t["text"] for t in st["toc"]] == ["Intro", "Results", "References"]


def test_bibliography_heading_and_place(tmp_path):
    front = "title: T\nreferences:\n- {id: a, title: Doc A}"
    c = convert(_nb(tmp_path, ["# Intro\n\n[@a]", "::: bibliography\n:::", "::: appendices\n:::\n\n# Data"], front))
    assert [t["text"] for t in _structure(c)["toc"]] == ["Intro", "References", "Data"]
    c = convert(_nb(tmp_path, ["# Intro\n\n[@a]", "# Sources\n\n::: bibliography\n:::"], front))
    assert [t["text"] for t in _structure(c)["toc"]] == ["Intro", "Sources"]   # its own heading is kept
    c = convert(_nb(tmp_path, ["# Intro\n\n[@a]", "::: appendices\n:::\n\n# Data"], front), bibliography_heading=None)
    assert "::: bibliography\n:::\n\n::: appendices" in c.markdown            # before the appendices, no heading


def test_references_command(tmp_path, capsys):
    from nbreport.__main__ import main

    path = _nb(tmp_path, ["x"], front="title: T\nreferences:\n- {id: a, title: Doc A, author: Smith, J.}")
    assert main(["references", "--json", path]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["references"][0]["key"] == "a" and data["references"][0]["author"] == "Smith"


# ----------------------------------------------------------------------- appendices

def test_appendix_numbering(tmp_path):
    from pyreport.model.structure import appendix_letter

    assert [appendix_letter(k) for k in (1, 2, 26, 27)] == ["A", "B", "Z", "AA"]
    c = convert(_nb(tmp_path, ["# Intro {#sec:intro}\n\nSee @sec:raw, @sec:sweep and @sec:raw[number].",
                               "::: appendices\n:::\n\n# Raw data {#sec:raw}\n\n## Sweep {#sec:sweep}",
                               "# Photos {#sec:photos}\n\n![A photo.](p.png){#fig:p}"]))
    st = _structure(c)
    assert st["numbering"]["sec:raw"] == "Appendix A" and st["numbering"]["sec:sweep"] == "Appendix A.1"
    assert st["numbering"]["sec:photos"] == "Appendix B" and st["numbers"]["sec:raw"] == "A"
    assert [t["number"] for t in st["toc"]] == ["1", "A", "A.1", "B"]
    assert st["appendices"] == {"sec:raw": 1, "sec:sweep": 2, "sec:photos": 1}


def _export(tmp_path, numbered):
    """Export with the sample template (numbered headings) or with headings that are not numbered."""
    from pyreport.export.docx_writer import export_docx
    from pyreport.export.sample_template import build_sample_template

    prof = build_sample_template(str(tmp_path / "sample.dotx"))
    if not numbered:
        import docx
        from pyreport.export.profile import template_bytes_as_docx
        import io

        d = docx.Document(io.BytesIO(template_bytes_as_docx(prof.template_path())))
        for st in d.styles:
            e = st.element.find(".//{http://schemas.openxmlformats.org/wordprocessingml/2006/main}numPr")
            if e is not None:
                e.getparent().remove(e)
        d.save(str(tmp_path / "plain.docx"))
        prof.template = str(tmp_path / "plain.docx")
    (tmp_path / "p.png").write_bytes(__import__("base64").b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGP4z8AAAAMBAQDJ/pLvAAAAAElFTkSuQmCC"))
    c = convert(_nb(tmp_path, ["# Intro {#sec:intro}\n\nSee @sec:raw and @sec:sweep, @sec:raw[number].",
                               "::: appendices\n:::\n\n# Raw data {#sec:raw}\n\n## Sweep {#sec:sweep}"]))
    out = str(tmp_path / ("n.docx" if numbered else "u.docx"))
    export_docx(c.bundle, prof, out)
    return _paragraphs(out), zipfile.ZipFile(out).read("word/numbering.xml").decode("utf-8")


def test_appendices_in_word_numbered_headings(tmp_path):
    paras, numbering = _export(tmp_path, True)
    raw = next(p for p in paras if p[1] == "Raw data")
    assert raw[2]                                                           # its own numbering: Appendix A
    assert '<w:numFmt w:val="upperLetter"/><w:suff w:val="space"/><w:lvlText w:val="Appendix %1"/>' in numbering
    intro = next(p for p in paras if p[1].startswith("See "))[1]
    assert "REF" in intro and "Appendix A" in intro and "Section Appendix" not in intro
    assert intro.rstrip(".").endswith(", A")                                # [number]: the letter


def test_appendices_in_word_plain_headings(tmp_path):
    paras, numbering = _export(tmp_path, False)
    assert any(p[1] == "Appendix A: Raw data" for p in paras)               # the letter is written as text
    assert "Appendix %1" not in numbering


# ----------------------------------------------------------------------- templates from Word

@pytest.fixture
def profiles(tmp_path, monkeypatch):
    folder = tmp_path / "profiles"
    folder.mkdir()
    import pyreport.export.profile as P

    monkeypatch.setattr(P, "profiles_dir", lambda: str(folder))
    return folder


def _word_template(path):
    import docx

    doc = docx.Document()
    p = doc.add_paragraph(style="Title")
    p.add_run("{{ti")
    p.add_run("tle}}").bold = True                                          # a placeholder over two formats
    doc.add_paragraph("Project {{project}}, document {{ DocNo }}.")
    t = doc.add_table(rows=3, cols=3)
    for i, h in enumerate(["Rev", "Date", "Description"]):
        t.cell(0, i).text = h
    for i, h in enumerate(["{{rev}}", "{{date}}", "{{description}}"]):
        t.cell(1, i).text = h
    t.cell(2, 0).text = "an example row"
    doc.add_paragraph("Introduction", style="Heading 1")
    doc.add_paragraph("Example text that the report replaces.")
    sec = doc.sections[0]
    sec.header.is_linked_to_previous = False
    sec.header.paragraphs[0].text = "{{docno}} rev. {{revision}}"
    doc.save(path)


def test_template_from_word(tmp_path, profiles):
    from nbreport import wordtemplate as T

    src = str(tmp_path / "Company.docx")
    _word_template(src)
    prof, rep, check = T.make_profile(src, "company", default=True)
    assert set(prof.fields) == {"title", "project", "docno", "revision", "author"}
    assert prof.fields["author"] == {"document_property": "author"}                   # the file's own Author
    assert prof.fields["title"]["required"] and prof.body == {"content_control_tag": "body"}
    assert prof.revision_table == {"table_caption": "Revisions", "columns": ["rev", "date", "text"]}
    assert rep.removed_paragraphs == 2 and rep.warnings == []
    assert os.path.isfile(os.path.join(str(profiles), "company.json")) and T.default_profile_name() == "company"
    tpl = zipfile.ZipFile(prof.template_path()).read("word/document.xml").decode("utf-8")
    assert '<w:tag w:val="title"/>' in tpl and '<w:tag w:val="body"/>' in tpl and "Example text" not in tpl
    assert "{{" not in re.sub(r"<w:sdt>.*?</w:sdt>", "", tpl, flags=re.S)  # all placeholders are controls now
    # the check document has everything filled in
    texts = [p[1] for p in _paragraphs(check)]
    assert "Template check" in texts and any("Example project" in t for t in texts)
    assert "Limits updated" in texts and "an example row" not in texts
    assert any(t.startswith("[1]") for t in texts)
    assert _paragraphs(check, "word/header1.xml")[0][1] == "DOC-0001 rev. B"
    # several profiles: the default one is used when the report names none
    T.make_profile(src, "other", check=False)
    from nbreport.export import find_profile

    assert find_profile(None).name == "company" and find_profile("other").name == "other"


def test_template_command_messages(tmp_path, profiles, capsys):
    from nbreport.__main__ import main

    assert main(["template", "--list"]) == 0
    assert "No template profiles" in capsys.readouterr().out
    assert main(["template", str(tmp_path / "missing.docx")]) == 1
    assert "no such file" in capsys.readouterr().err
    src = str(tmp_path / "T.docx")
    _word_template(src)
    assert main(["template", src, "--no-check"]) == 0
    out = capsys.readouterr().out
    assert "template: T" in out and "title" in out and "Revision history: the table titled 'Revisions'" in out


# ----------------------------------------------------------------------- contents, lists, properties, the tour

def test_contents_and_lists_in_word(tmp_path):
    from pyreport.export.docx_writer import export_docx
    from pyreport.export.sample_template import build_sample_template

    prof = build_sample_template(str(tmp_path / "sample.dotx"))
    (tmp_path / "p.png").write_bytes(__import__("base64").b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGP4z8AAAAMBAQDJ/pLvAAAAAElFTkSuQmCC"))
    c = convert(_nb(tmp_path, ["::: toc {levels=1}\n:::\n\n::: figures {title=\"Figures\"}\n:::\n\n::: tables {title=\"\"}\n:::",
                               "# Intro\n\n![A pic.](p.png){#fig:a}\n\n## Sub\n\nTable: T. {#tbl:t}\n\n| a |\n|---|\n| 1 |",
                               "::: appendices\n:::\n\n# Raw"]))
    out = str(tmp_path / "l.docx")
    export_docx(c.bundle, prof, out)
    xml = zipfile.ZipFile(out).read("word/document.xml").decode("utf-8")
    assert 'TOC \\o "1-1" \\h \\z \\u' in xml and 'TOC \\h \\z \\c "Figure"' in xml and 'TOC \\h \\z \\c "Table"' in xml
    texts = [p[1] for p in _paragraphs(out)]
    assert "Contents" in texts and "Figures" in texts and "List of tables" not in texts      # title="" : none
    assert any(t.endswith("1  Intro") for t in texts) and not any("1.1  Sub" in t for t in texts)  # levels=1
    assert any(t.endswith("Appendix A  Raw") for t in texts)
    assert any(t.endswith("Figure 1: A pic.") for t in texts) and any(t.endswith("Table 1: T.") for t in texts)
    title = re.search(r"<w:p>(?:(?!</w:p>).)*Contents</w:t>", xml, re.S).group(0)
    assert '<w:numId w:val="0"/>' in title                                                # titles are not numbered


def _with_custom_properties(path, props):
    import io

    data = open(path, "rb").read()
    zin = zipfile.ZipFile(io.BytesIO(data))
    out = io.BytesIO()
    zout = zipfile.ZipFile(out, "w")
    body = "".join('<property fmtid="{D5CDD505-2E9C-101B-9397-08002B2CF9AE}" pid="%d" name="%s"><vt:lpwstr>x</vt:lpwstr>'
                   '</property>' % (k + 2, n) for k, n in enumerate(props))
    for i in zin.infolist():
        d = zin.read(i.filename)
        if i.filename == "[Content_Types].xml":
            d = d.replace(b"</Types>", b'<Override PartName="/docProps/custom.xml" ContentType="application/'
                          b'vnd.openxmlformats-officedocument.custom-properties+xml"/></Types>')
        if i.filename == "_rels/.rels":
            d = d.replace(b"</Relationships>", b'<Relationship Id="rIdC" Type="http://schemas.openxmlformats.org/'
                          b'officeDocument/2006/relationships/custom-properties" Target="docProps/custom.xml"/>'
                          b"</Relationships>")
        zout.writestr(i, d)
    zout.writestr("docProps/custom.xml", '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Properties xmlns='
                  '"http://schemas.openxmlformats.org/officeDocument/2006/custom-properties" xmlns:vt="http://schemas.'
                  'openxmlformats.org/officeDocument/2006/docPropsVTypes">%s</Properties>' % body)
    zout.close()
    open(path, "wb").write(out.getvalue())


def test_template_properties_and_lists(tmp_path, profiles):
    import docx
    from lxml import etree

    from nbreport import wordtemplate as T

    src = str(tmp_path / "Props.docx")
    _word_template(src)
    d = docx.Document(src)
    first_h1 = [p for p in d.paragraphs if p.style.name == "Heading 1"][0]
    first_h1.insert_paragraph_before("{{toc}}")
    first_h1.insert_paragraph_before("{{list_of_tables}}")
    W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    p = d.sections[0].footer.paragraphs[0]._p
    for kind, instr, text in (("begin", None, None), (None, ' DOCPROPERTY "Classification" ', None),
                              ("separate", None, None), (None, None, "old"), ("end", None, None)):
        r = etree.SubElement(p, W + "r")
        if kind:
            etree.SubElement(r, W + "fldChar").set(W + "fldCharType", kind)
        if instr:
            etree.SubElement(r, W + "instrText").text = instr
        if text:
            etree.SubElement(r, W + "t").text = text
    d.save(src)
    _with_custom_properties(src, ["ProjectNumber", "Document Number"])
    prof, rep, check = T.make_profile(src, "props")
    assert rep.properties == {"ProjectNumber": "project_number", "Document Number": "docno", "Classification": "classification"}
    assert prof.fields["project_number"] == {"document_property": "ProjectNumber"}
    assert prof.fields["docno"]["document_property"] == "Document Number" and prof.fields["docno"]["content_control_tag"]
    assert prof.fields["title"]["document_property"] == "title"
    assert rep.lists == ["contents", "list of tables"]
    z = zipfile.ZipFile(check)
    custom = z.read("docProps/custom.xml").decode("utf-8")
    assert ">Example project_number<" in custom and ">DOC-0001<" in custom and ">Example classification<" in custom
    assert "Template check" in z.read("docProps/core.xml").decode("utf-8")
    assert any("Example classification" in t for _s, t, _n in _paragraphs(check, "word/footer1.xml"))  # DOCPROPERTY
    texts = [p[1] for p in _paragraphs(check)]
    assert any(t.endswith("1  Introduction") or t.endswith("Introduction") for t in texts[:20])
    assert any(t.endswith("Table 1: Measured values.") for t in texts)               # the template's own list
    assert not any("filled in when the report is exported" in t for t in texts)
    assert "Contents" not in texts                       # the template has its lists: the check adds none


def test_list_placeholders_in_any_form(tmp_path, profiles):
    """{{toc}} next to text or a page break, {{List of Figures}}, {{table_of_contents}}: lists, never fields."""
    import docx
    from docx.enum.text import WD_BREAK

    from nbreport import wordtemplate as T

    src = str(tmp_path / "Lists.docx")
    _word_template(src)
    d = docx.Document(src)
    h1 = [p for p in d.paragraphs if p.style.name == "Heading 1"][0]
    p = h1.insert_paragraph_before("Contents {{toc}}")
    p.add_run().add_break(WD_BREAK.PAGE)
    h1.insert_paragraph_before("{{List of Figures}}")
    h1.insert_paragraph_before("{{ table-of-tables }}")
    d.save(src)
    prof, rep, check = T.make_profile(src, "lists")
    assert rep.lists == ["contents", "list of figures", "list of tables"] and rep.warnings == []
    assert not {"toc", "List", "table_of_contents"} & set(prof.fields)
    texts = [t for _s, t, _n in _paragraphs(prof.template_path())]
    i = texts.index("Contents ")                                      # the text stays, the field follows it
    assert texts[i + 1].strip().startswith('TOC \\o "1-3"')
    tpl = zipfile.ZipFile(prof.template_path()).read("word/document.xml").decode("utf-8")
    assert 'w:type="page"' in tpl and "{{toc}}" not in tpl and "{{List" not in tpl


def test_old_profile_with_a_toc_field(tmp_path, profiles):
    """A profile made by 0.3.0, where {{toc}} became the field 'toc': the export makes it the contents."""
    import docx

    from nbreport import wordtemplate as T
    from nbreport.export import find_profile
    from pyreport.export.docx_writer import export_docx

    src = str(tmp_path / "Old.docx")
    _word_template(src)
    prof, _rep, _check = T.make_profile(src, "old", check=False)
    d = docx.Document(prof.template_path())
    q = d.paragraphs[1].insert_paragraph_before("")._p                   # after the title
    sdt, content = T._new_sdt("toc")
    r = T.el("r")
    T._set_run_text(r, "{{toc}}")
    content.append(r)
    q.append(sdt)
    d.save(prof.template_path())
    path = os.path.join(str(profiles), "old.json")
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    data["fields"]["toc"] = {"content_control_tag": "toc"}
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh)
    c = convert(_nb(tmp_path, ["# Intro\n\nText.\n\n## Sub\n\nMore."]))
    out = str(tmp_path / "o.docx")
    log = export_docx(c.bundle, find_profile("old"), out)
    assert not [m for m in log.warnings if "toc" in m], log.warnings
    assert any("filled with the contents" in m for _lv, m in log.entries)
    texts = [t for _s, t, _n in _paragraphs(out)]
    assert "{{toc}}" not in " ".join(texts)
    i = next(i for i, t in enumerate(texts) if "TOC \\o" in t)
    assert texts[i].endswith("Intro") and texts[i + 1] == "Sub"            # the contents' entries


def test_unclosed_list_directive_keeps_the_text(tmp_path):
    """'::: toc' without ':::' after it used to swallow the rest of the report; now the text stays."""
    c = convert(_nb(tmp_path, ["::: toc\n\n# Intro {#sec:intro}\n\nText", "# Two {#sec:two}\n\nMore",
                               "Before\n:::: figures\n::::"]))
    types = [n["type"] for n in c.bundle.document.doc["content"]]
    assert types[:3] == ["directive", "heading", "paragraph"] and types.count("heading") == 2
    assert _structure(c)["numbering"]["sec:two"] == "Section 2"
    assert any("should be closed" in w for w in c.warnings)
    assert c.bundle.document.doc["content"][-1]["attrs"]["name"] == "figures"   # right after text, four colons


def test_tour(tmp_path, monkeypatch):
    pytest.importorskip("matplotlib")
    from nbreport.tour import new_tour

    path = new_tour(str(tmp_path / "tour"))
    folder = os.path.dirname(path)
    for f in ("images/setup.png", "images/board-top.png", "images/board-bottom.png", "data/example.xlsx",
              "references.bib", ".vscode/settings.json"):
        assert os.path.isfile(os.path.join(folder, f)), f
    c = convert(path)                                       # before running: Markdown parts and references
    assert [w for w in c.warnings if "not found" in w] == []
    st = _structure(c)
    assert {"lna200-ds", "tp-lna200", "iec61000-4-2", "friis1944"} <= set(st["citations"])
    assert all(e["known"] for e in st["bibliography"])
    assert st["numbering"]["sec:raw"] == "Appendix A" and st["numbering"]["sec:cheatsheet"] == "Appendix B"
    nbclient = pytest.importorskip("nbclient")
    nbformat = pytest.importorskip("nbformat")
    nb = nbformat.read(path, 4)
    nbclient.NotebookClient(nb, timeout=240, kernel_name="python3", resources={"metadata": {"path": folder}}).execute()
    errors = [o for cell in nb.cells if cell.cell_type == "code" for o in cell.outputs if o.output_type == "error"]
    assert errors == []
    nbformat.write(nb, path)
    st = _structure(convert(path))
    for label in ("fig:setup", "fig:gain", "fig:overview", "tbl:conditions", "tbl:limits", "tbl:sweep", "tbl:results",
                  "tbl:raw", "code:nf", "eq:friis"):
        assert label in st["numbering"], label
