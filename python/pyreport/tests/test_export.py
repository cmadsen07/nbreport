"""DOCX export through a template; PDF through Word (opt-in: PYREPORT_TEST_WORD=1)."""

import io
import os
import zipfile

import pytest

pytest.importorskip("docx")
from lxml import etree

from pyreport.app.runner import Runner
from pyreport.export.docx_writer import ExportError, _mml2omml, export_docx, omml
from pyreport.export.profile import Profile, ProfileError, inspect_template, list_profiles, suggest_profile
from pyreport.export.sample_template import build_sample_template
from pyreport.kernel.session import NotebookSession
from pyreport.model.document import ReportDocument
from pyreport.persistence.bundle import new_bundle

# Word equations come from Office's MML2OMML.XSL (or PYREPORT_MML2OMML); without it equations are written as text.
HAVE_OMML = _mml2omml() is not None

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
MATH = "{http://schemas.openxmlformats.org/officeDocument/2006/math}"

DOC = r"""---
title: Gain verification
docno: TR-7
revision: B
author: Tester
revisions:
- rev: A
  date: '2026-10-01'
  text: First issue
- rev: B
  text: Measurements added
---

[TOC]

# Introduction {#sec:intro}

See @fig:setup, @fig:plot, @tbl:sum, @eq:friis, @sec:res, page @fig:setup[page] and [@smith2020, p. 4]. The gain is
{=gain:.1f} dB. A [link](http://example.com) and **bold *both*** text.

- first
- second
  1. nested
- [x] not a task in a bullet list

1. one
2. two

::: figure {#fig:setup}
![](asset:PIC){width=50%}

The setup.
:::

$$ P = \left(\frac{a}{b}\right)^2 $$ {#eq:friis}

# Results {#sec:res}

```python {#code:load}
gain = 19.61
print("loaded")
```

```python {#fig:plot caption="Gain plot." show=code+output}
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
plt.plot([1, 2, 3])
```

```python
hidden_code = 1
```

```python {#code:df show=output}
import pandas as pd
pd.DataFrame({"f": [1.0, 2.0], "g": [3, 4]})
```

::: table {#tbl:sum}
| Parameter | Value |
| --- | --: |
| Gain | 19.6 dB |

Summary.
:::

::: bibliography
:::
"""

def _png(w=4, h=3):
    import struct
    import zlib

    raw = b''.join(bytes([0]) + bytes([255, 0, 0]) * w for _ in range(h))

    def chunk(t, d):
        return struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d) & 0xFFFFFFFF)

    return (bytes([137]) + b'PNG' + bytes([13, 10, 26, 10]) + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(raw)) + chunk(b'IEND', b''))


PNG = _png()


def run_in_process(bundle):
    """Run all code blocks and fields like the app does (Runner + NotebookSession, no Qt)."""
    from types import SimpleNamespace

    ctl = SimpleNamespace(document=bundle.document, bundle=bundle, dirty_extra=False)
    runner = Runner(ctl)
    messages = []
    session = NotebookSession(lambda h, b=None: messages.append((h, list(b or []))))
    import contextlib

    class Forward:  # what the worker host does with print()
        def __init__(self, eid):
            self.eid = eid

        def write(self, text):
            messages.append(({"type": "stream", "name": "stdout", "text": text, "exec_id": self.eid}, []))

        def flush(self):
            pass

    for k, (_, bid, code) in enumerate(runner.code_blocks()):
        eid = "e%d" % k
        runner.start(eid, bid, code)
        with contextlib.redirect_stdout(Forward(eid)):
            session.handle({"type": "run", "exec_id": eid, "block_id": bid, "code": code}, [])
        for h, b in messages:
            runner.handle(h, b)
        messages.clear()
    runner.field_exec = "f"
    session.handle({"type": "fields", "exec_id": "f", "items": runner.field_items()}, [])
    for h, b in messages:
        runner.handle(h, b)
    return bundle


@pytest.fixture
def template(tmp_path):
    path = str(tmp_path / "Company.dotx")
    return build_sample_template(path)


def make_bundle(md=DOC, run=True):
    b = new_bundle()
    aid = b.assets.add(PNG, "setup.png", "image/png", "picture")
    doc, _ = ReportDocument.from_markdown(md.replace("asset:PIC", "asset:" + aid), b.document.id)
    b.document = doc
    b.library = [{"id": "smith2020", "type": "article-journal", "title": "Gain", "container-title": "J",
                  "author": [{"family": "Smith", "given": "Anna"}], "issued": {"date-parts": [[2020]]}}]
    if run:
        pytest.importorskip("matplotlib")
        pytest.importorskip("pandas")
        run_in_process(b)
    return b


def parts(path):
    z = zipfile.ZipFile(path)
    return {n: z.read(n) for n in z.namelist()}


def xml(path, name="word/document.xml"):
    return etree.fromstring(parts(path)[name])


def instrs(root):
    return ["".join(t.text or "" for t in [i]).strip() for i in root.iter(W + "instrText")]


# ----------------------------------------------------------------- profiles and inspection

def test_inspect_and_suggest(template, tmp_path):
    info = inspect_template(template.template)
    tags = {(c["tag"], c["where"]) for c in info.controls}
    assert ("Title", "body") in tags and ("DocNo", "header") in tags and ("body", "body") in tags
    assert any(t["tag"] == "RevHistory" for t in info.tables)
    assert "Code" in info.paragraph_styles and "Table Grid" in info.table_styles
    p = suggest_profile(template.template, "auto")
    assert p.fields["title"] == {"content_control_tag": "Title", "required": True}
    assert p.body == {"content_control_tag": "body"} and p.revision_table["table_tag"] == "RevHistory"
    p.save(str(tmp_path / "profiles" / "auto.json"))
    again = list_profiles(str(tmp_path / "profiles"))
    assert [x.name for x in again] == ["auto"] and again[0].fields == p.fields


def test_profile_validation():
    with pytest.raises(ProfileError):
        Profile.from_dict({"name": "x"})
    with pytest.raises(ProfileError):
        Profile.from_dict({"name": "x", "template": "t.dotx", "code_default": "sometimes"})


# ----------------------------------------------------------------- the export

def test_full_export(template, tmp_path):
    b = make_bundle()
    out = str(tmp_path / "r.docx")
    log = export_docx(b, template, out)
    assert log.errors == [], log.text()
    root = xml(out)
    text = "".join(t.text or "" for t in root.iter(W + "t"))
    # content controls and the revision table
    assert "Gain verification" in text and "TR-7" in text and "[Approver]" not in text and "[Document title]" not in text
    header = b"".join(v for k, v in parts(out).items() if k.startswith("word/header"))
    assert b"TR-7" in header and b"[DocNo]" not in header
    rev_rows = [tr for tr in root.iter(W + "tr")
                if "Measurements added" in "".join(t.text or "" for t in tr.iter(W + "t"))]
    assert len(rev_rows) == 1
    # the body replaced the body control
    assert "[The report body goes here]" not in text
    body_tags = [sdt.find(W + "sdtPr/" + W + "tag").get(W + "val") for sdt in root.iter(W + "sdt")
                 if sdt.find(W + "sdtPr/" + W + "tag") is not None]
    assert "body" not in body_tags
    # fields: TOC, SEQ, REF and PAGEREF to bookmarks that exist
    ins = instrs(root)
    bookmarks = {b.get(W + "name") for b in root.iter(W + "bookmarkStart")}
    assert any(i.startswith("TOC") for i in ins)
    assert sum(1 for i in ins if i.startswith("SEQ Figure")) == 2 and any(i.startswith("SEQ Table") for i in ins)
    assert any(i.startswith("SEQ Equation") for i in ins)
    refs = [i.split()[1] for i in ins if i.startswith(("REF ", "PAGEREF "))]
    assert len(refs) == 6 and all(r in bookmarks for r in refs)
    assert any(i.startswith("REF") and "\\r" in i for i in ins)  # section number from the heading numbering
    # field values, citations, equations, pictures, tables, code
    assert "The gain is 19.6 dB" in text.replace(" ", " ")
    assert "[1, p. 4]" in text and "[1]\tA. Smith" in "".join(
        (t.text or "") if t.tag == W + "t" else "\t" for t in root.iter(W + "t", W + "tab"))
    if HAVE_OMML:
        assert len(list(root.iter(MATH + "oMath"))) == 1 and len(list(root.iter(MATH + "d"))) == 1
    # the figure and the plot (and, without MML2OMML.XSL, the display equation drawn as a picture)
    assert len(list(root.iter(W + "drawing"))) == (2 if HAVE_OMML else 3)
    tables = list(root.iter(W + "tbl"))
    assert len(tables) == 3  # revision table, DataFrame output, summary table
    styles = [p.find(W + "pPr/" + W + "pStyle").get(W + "val") for p in root.iter(W + "p")
              if p.find(W + "pPr/" + W + "pStyle") is not None]
    assert "Heading1" in styles and "Code" in styles and "Caption" in styles
    code_text = [("".join(t.text or "" for t in p.iter(W + "t"))) for p in root.iter(W + "p")
                 if p.find(W + "pPr/" + W + "pStyle") is not None and p.find(W + "pPr/" + W + "pStyle").get(W + "val") == "Code"]
    assert "plt.plot([1, 2, 3])" in code_text  # show=code+output: the code is shown
    assert "gain = 19.61" in code_text         # a listing (code: label) shows its code
    assert "hidden_code = 1" not in code_text  # unlabelled: the profile default, output only
    # lists use numbering, links are hyperlinks, Word updates fields on open
    assert len([p for p in root.iter(W + "p") if p.find(W + "pPr/" + W + "numPr") is not None]) >= 6
    assert len(list(root.iter(W + "hyperlink"))) == 1
    settings = xml(out, "word/settings.xml")
    assert settings.find(W + "updateFields").get(W + "val") == "true"


def test_stdout_is_exported(template, tmp_path):
    b = make_bundle()
    out = str(tmp_path / "r.docx")
    export_docx(b, template, out)
    text = "".join(t.text or "" for t in xml(out).iter(W + "t"))
    assert "loaded" in text


def test_problems_are_logged(template, tmp_path):
    b = make_bundle(DOC.replace("docno: TR-7\n", "").replace("@tbl:sum,", "@tbl:none,"), run=False)
    log = export_docx(b, template, str(tmp_path / "r.docx"))
    errors = "\n".join(log.errors)
    assert "'docno' is required" in errors and "@tbl:none" in errors and "{=gain}" in errors
    assert any("has not been run" in w for w in log.warnings)


def test_stale_output_warns(template, tmp_path):
    b = make_bundle()
    code = next(n for n in b.document.nodes() if n["type"] == "codeBlock" and n["attrs"]["id"] == "fig:plot")
    code["content"] = [{"type": "text", "text": "x = 1"}]
    log = export_docx(b, template, str(tmp_path / "r.docx"))
    assert any("changed since it ran" in w for w in log.warnings)


def test_chapter_numbers_and_custom_property(template, tmp_path):
    template.numbering = dict(template.numbering, chapters=True, fig="Fig. {n}")
    template.fields["revision"] = {"document_property": "Revision"}
    b = make_bundle()
    out = str(tmp_path / "r.docx")
    export_docx(b, template, out)
    ins = instrs(xml(out))
    assert any(i.startswith("STYLEREF 1 \\s") for i in ins) and any("SEQ Figure \\* ARABIC \\s 1" in i for i in ins)
    custom = parts(out)["docProps/custom.xml"]
    assert b'name="Revision"' in custom and b">B<" in custom


def test_template_without_body_control(tmp_path):
    import docx

    d = docx.Document()
    d.add_paragraph("Cover page")
    path = str(tmp_path / "plain.docx")
    d.save(path)
    prof = Profile.from_dict({"name": "plain", "template": path})
    log = export_docx(make_bundle("# Hello\n\nWorld\n", run=False), prof, str(tmp_path / "r.docx"))
    assert any("no body content control" in w for w in log.warnings)
    paras = [p.text for p in docx.Document(str(tmp_path / "r.docx")).paragraphs]
    assert paras == ["Cover page", "Hello", "World"]


def test_missing_template_is_an_error(tmp_path):
    prof = Profile.from_dict({"name": "x", "template": str(tmp_path / "nope.dotx")})
    with pytest.raises(ExportError):
        export_docx(make_bundle("x\n", run=False), prof, str(tmp_path / "r.docx"))


@pytest.mark.skipif(not HAVE_OMML, reason="Office's MML2OMML.XSL not found (install Office or set PYREPORT_MML2OMML)")
def test_equation_conversion():
    m = omml(r"\frac{a}{b} + \sqrt{x}", True)
    assert m is not None and m.find(".//" + MATH + "f") is not None and m.find(".//" + MATH + "rad") is not None


@pytest.mark.skipif(not HAVE_OMML, reason="Office's MML2OMML.XSL not found (install Office or set PYREPORT_MML2OMML)")
def test_equation_layout_with_office():
    """Sums and integrals hold their operand, matrix brackets grow, \\quad stays a space (EQ-04, EQ-07)."""
    m = omml(r"\int_0^\infty e^{-x}\,dx = 1", True)
    nary = m.find(".//" + MATH + "nary")
    assert nary is not None and "e" in "".join(nary.find(MATH + "e").itertext())
    m = omml(r"\begin{pmatrix} a & b \\ c & d \end{pmatrix} \quad \Omega \quad \text{if } x", True)
    assert m.find(".//" + MATH + "d") is not None
    assert "\u2003" in "".join(m.itertext())


def test_equation_mathml_and_omml_fixes():
    """The fixes around Office's converter, without Office: matrix brackets become <mfenced>, \\quad and \\, real
    spaces, and an n-ary operator with an empty box takes what follows it, up to the "="."""
    from latex2mathml.converter import convert
    from pyreport.export.docx_writer import MML, _fences, _nary_operands, _spaces

    r = etree.fromstring(convert(r"\begin{pmatrix} a & b \\ c & d \end{pmatrix} \quad x \, y", display="block").encode())
    _fences(r)
    _spaces(r)
    fenced = r.find(".//{%s}mfenced" % MML)
    assert fenced is not None and fenced.get("open") == "(" and fenced[0].tag == "{%s}mtable" % MML
    assert r.find(".//{%s}mspace" % MML) is None
    assert [t.text for t in r.iter("{%s}mtext" % MML)] == ["\u2003", "\u2009"]

    o = etree.fromstring(
        '<m:oMath xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math"><m:nary><m:naryPr/>'
        '<m:sub><m:r><m:t>0</m:t></m:r></m:sub><m:sup/><m:e><m:ctrlPr/></m:e></m:nary>'
        '<m:sSup><m:e><m:r><m:t>e</m:t></m:r></m:e></m:sSup><m:r><m:t>dx</m:t></m:r>'
        '<m:r><m:t>=</m:t></m:r><m:r><m:t>1</m:t></m:r></m:oMath>')
    _nary_operands(o)
    box = o.find(MATH + "nary/" + MATH + "e")
    assert [c.tag.split("}")[1] for c in box] == ["sSup", "r", "ctrlPr"]
    assert "".join(box.itertext()) == "edx"
    assert [c.tag.split("}")[1] for c in o] == ["nary", "r", "r"]


@pytest.mark.skipif(os.environ.get("PYREPORT_TEST_WORD") != "1", reason="set PYREPORT_TEST_WORD=1 to drive Word")
def test_pdf_through_word(template, tmp_path):
    from pyreport.export.word_pdf import convert_in_helper, word_available

    if not word_available():
        pytest.skip("Word is not installed")
    b = make_bundle()
    docx_path, pdf = str(tmp_path / "r.docx"), str(tmp_path / "r.pdf")
    export_docx(b, template, docx_path)
    convert_in_helper(docx_path, pdf)
    assert open(pdf, "rb").read(5) == b"%PDF-"
    # Word saved the updated fields into the DOCX: the TOC now lists the headings
    text = "".join(t.text or "" for t in xml(docx_path).iter(W + "t"))
    assert "Update the table of contents" not in text
