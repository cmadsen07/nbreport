"""Numbering, table of contents, citations, problems; BibTeX import."""

import pytest

from pyreport.model.bibtex import BibtexError, bibtex_to_csl, latex_to_text
from pyreport.model.markdown_in import parse
from pyreport.model.structure import reference_text, short_reference, structure

DOC = """# Introduction {#sec:intro}

See @fig:a, @tbl:b, @eq:e, @code:c, @sec:res and @fig:missing. [@smith2020, p. 4] and [@doe; @smith2020] and @nobody.

::: figure {#fig:a}
![](asset:ab12cd34)

First.
:::

::: figure
![](asset:ab12cd35)

Unlabelled but captioned: numbered too.
:::

::: figure
![](asset:ab12cd36)
:::

$$ x = 1 $$ {#eq:e}

$$ y = 2 $$

# Results {#sec:res}

## Detail

::: table {#tbl:b}
| a |
| --- |
| 1 |

Values.
:::

```python {#code:c caption="Loader."}
x = 1
```

```python {#fig:plot caption="A plot."}
x = 2
```
"""

LIB = [
    {"id": "smith2020", "type": "article-journal", "title": "Gain", "container-title": "Journal",
     "author": [{"family": "Smith", "given": "Anna"}, {"family": "Jones", "given": "B."}],
     "issued": {"date-parts": [[2020]]}, "volume": "3", "page": "1-9"},
    {"id": "doe", "type": "standard", "title": "EMC", "author": [{"literal": "IEC"}], "number": "61000-4-2"},
]


def test_numbering_and_toc():
    s = structure(parse(DOC).doc, LIB)
    n = s["numbering"]
    assert n["fig:a"] == "Figure 1" and n["tbl:b"] == "Table 1" and n["eq:e"] == "(1)"
    assert n["code:c"] == "Listing 1" and n["fig:plot"] == "Figure 3"
    assert n["sec:intro"] == "Section 1" and n["sec:res"] == "Section 2"
    assert s["numbers"]["sec:res"] == "2" and s["numbers"]["fig:plot"] == "3"
    assert [(t["level"], t["number"], t["text"]) for t in s["toc"]] == [
        (1, "1", "Introduction"), (1, "2", "Results"), (2, "2.1", "Detail")]
    assert s["ordinal"] == ["Figure 1", "Figure 2", None, "(1)", None, "Table 1", "Listing 1", "Figure 3"]
    assert s["authors"] == {"smith2020": "Smith and Jones", "doe": "IEC"}
    kinds = {l["id"]: l["kind"] for l in s["labels"]}
    assert kinds == {"sec:intro": "Section", "fig:a": "Figure", "eq:e": "Equation", "sec:res": "Section",
                     "tbl:b": "Table", "code:c": "Listing", "fig:plot": "Figure"}


def test_chapter_numbering_and_formats():
    s = structure(parse(DOC).doc, LIB, formats={"fig": "Fig. {n}"}, chapter_numbers=True)
    assert s["numbering"]["fig:a"] == "Fig. 1.1" and s["numbering"]["fig:plot"] == "Fig. 2.1"
    assert s["numbering"]["tbl:b"] == "Table 2.1"


def test_citations_bibliography_and_problems():
    s = structure(parse(DOC).doc, LIB)
    assert s["citations"] == {"smith2020": "1", "doe": "2", "nobody": "3"}
    bib = s["bibliography"]
    assert [b["number"] for b in bib] == ["1", "2", "3"] and not bib[2]["known"]
    assert bib[0]["text"].startswith("A. Smith and B. Jones, “Gain”, Journal, vol. 3, 2020, pp. 1\u20139")
    messages = [p["message"] for p in s["problems"]]
    assert any("@fig:missing" in m for m in messages) and any("[nobody]" in m for m in messages)
    assert len(s["problems"]) == 2
    assert {r["key"] for r in s["references"]} == {"smith2020", "doe"}


def test_reference_formatting():
    assert short_reference(LIB[0]) == "Smith et al. 2020, Gain"
    assert reference_text(LIB[1]) == "IEC, EMC, 61000-4-2."


BIB = r"""
@string{ieee = "IEEE Trans."}
@comment{ignored {nested}}
@article{smith2020,
  author = {Smith, Anna and J{\"o}nsson, Bj{\o}rn and {World Health Organization}},
  title = {Gain {B}andwidth},
  journal = ieee # " Antennas",
  year = 2020, month = mar,
  pages = {12--15},
  doi = {10.1/x}
}
@techreport{tr1, title = "A ``quoted'' report", institution = {Acme \& Co}, year = {1999}}
"""


def test_bibtex_import():
    items = bibtex_to_csl(BIB)
    a, t = items
    assert a["id"] == "smith2020" and a["type"] == "article-journal"
    assert a["author"] == [{"family": "Smith", "given": "Anna"}, {"family": "Jönsson", "given": "Bjørn"},
                           {"literal": "World Health Organization"}]
    assert a["title"] == "Gain Bandwidth" and a["container-title"] == "IEEE Trans. Antennas"
    assert a["issued"] == {"date-parts": [[2020, 3]]} and a["page"] == "12-15" and a["DOI"] == "10.1/x"
    assert t["type"] == "report" and t["publisher"] == "Acme & Co"


def test_bibtex_errors_and_latex():
    with pytest.raises(BibtexError):
        bibtex_to_csl("@article{x, title = {open")
    assert latex_to_text(r"Caf{\'e} na{\"\i}ve \textbf{bold}") .startswith("Café")
