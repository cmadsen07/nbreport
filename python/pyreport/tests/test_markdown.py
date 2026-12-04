"""PyReport Markdown: parsing, canonical writing and the round-trip guarantee."""

import json

import pytest
from hypothesis import HealthCheck, given, settings

from pyreport.model import schema as S
from pyreport.model.markdown_in import MarkdownError, parse
from pyreport.model.markdown_out import inline_md, to_markdown

from docgen import documents


def p(md):
    return parse(md, ids=False).doc["content"]


def first_inlines(md):
    return p(md)[0]["content"]


# ----------------------------------------------------------------- inline syntax

def test_math_and_prices():
    inl = first_inlines("Gain $G_0$ at $f_c$, costs $5 and $10.")
    kinds = [n["type"] for n in inl]
    assert kinds.count("mathInline") == 2
    assert inl[-1] == S.text(", costs $5 and $10.")


def test_fields():
    inl = first_inlines("G = {=gain_db:.1f} dB, d = {=d['}']}, s = {=a[1:2]}")
    fields = [n["attrs"] for n in inl if n["type"] == "field"]
    assert fields == [{"expr": "gain_db", "format": ".1f"}, {"expr": "d['}']", "format": None},
                      {"expr": "a[1:2]", "format": None}]


def test_citations_and_crossrefs():
    inl = first_inlines("See [@smith2020, p. 4; @doe], @knuth84, @fig:gain, [@tbl:meas], @eq:x[number] "
                        "and @sec:a. Mail a@b.com.")
    got = [(n["type"], n["attrs"]) for n in inl if n["type"] != "text"]
    assert got == [
        ("citation", {"items": [{"key": "smith2020", "locator": "p. 4"}, {"key": "doe", "locator": None}],
                      "inText": False}),
        ("citation", {"items": [{"key": "knuth84", "locator": None}], "inText": True}),
        ("crossRef", {"target": "fig:gain", "form": "default"}),
        ("crossRef", {"target": "tbl:meas", "form": "default"}),
        ("crossRef", {"target": "eq:x", "form": "number"}),
        ("crossRef", {"target": "sec:a", "form": "default"}),
    ]
    assert inl[-1]["text"].endswith(". Mail a@b.com.")


def test_spans_and_marks():
    inl = first_inlines("[under]{.underline} [both]{.bold .italic} ~~s~~ **b** [not a span]{.other}")
    assert inl[0] == {"type": "text", "text": "under", "marks": [{"type": "underline"}]}
    assert inl[2]["marks"] == [{"type": "bold"}, {"type": "italic"}]
    assert inl[4]["marks"] == [{"type": "strike"}]
    assert inl[-1] == S.text(" [not a span]{.other}")


# ----------------------------------------------------------------- blocks

def test_heading_attrs_and_escaped_braces():
    h = p("## Results {#sec:res}\n\n## Set \\{#x}\n")
    assert h[0]["attrs"] == {"level": 2, "id": "sec:res"} and h[0]["content"] == [S.text("Results")]
    assert h[1]["attrs"]["id"] is None and h[1]["content"] == [S.text("Set {#x}")]


def test_figure_caption_on_same_or_next_paragraph():
    a = p("::: figure {#fig:s}\n![bench](asset:3f){width=80%}\nTest *setup*.\n:::\n")[0]
    b = p("::: figure {#fig:s}\n![bench](asset:3f){width=80%}\n\nTest *setup*.\n:::\n")[0]
    assert a == b
    assert a["type"] == "figure" and a["attrs"]["width"] == "80%" and a["attrs"]["alt"] == "bench"
    assert a["content"][0]["type"] == "caption"


def test_unmatched_directive_is_kept_generic():
    d = p("::: figure {#fig:s}\nno image here\n:::\n")[0]
    assert d["type"] == "directive" and d["attrs"]["name"] == "figure"
    md = to_markdown({}, {"type": "doc", "content": [d]})
    assert p(md)[0] == d


def test_hidden_ids_for_data_blocks_and_duplicates():
    counter = iter(range(100))
    r = parse("```python\nx = 1\n```\n\n```python {#code:a}\n```\n\n```python {#code:a}\n```\n",
              id_factory=lambda: "_id%d" % next(counter))
    ids = [b["attrs"]["id"] for b in r.doc["content"]]
    assert ids == ["_id0", "code:a", "_id1"]
    assert any("duplicate id code:a" in w for w in r.warnings)


def test_front_matter():
    r = parse("---\ntitle: T\ndate: 2026-11-28\nrev: [A, B]\n---\n\nBody\n")
    assert r.meta == {"title": "T", "date": "2026-11-28", "rev": ["A", "B"]}
    with pytest.raises(MarkdownError):
        parse("---\n[unclosed\n---\n")
    with pytest.raises(MarkdownError):
        parse("---\n- a list\n---\n")


def test_yaml_tags_are_not_executed():
    with pytest.raises(MarkdownError):
        parse("---\nx: !!python/object/apply:os.system ['echo hi']\n---\n")


def test_task_list_and_mixed_list():
    t = p("- [ ] a\n- [x] b\n")[0]
    assert t["type"] == "taskList" and [i["attrs"]["checked"] for i in t["content"]] == [False, True]
    m = p("- [ ] a\n- b\n")[0]
    assert m["type"] == "bulletList"


def test_toc_bibliography_pagebreak_and_escaped_toc():
    kinds = [b["type"] for b in p("[TOC]\n\n::: bibliography\n:::\n\n::: pagebreak\n:::\n\n\\[TOC\\]\n")]
    assert kinds == ["toc", "bibliography", "pageBreak", "paragraph"]


def test_display_math_forms():
    one = p("$$ a+b $$ {#eq:x}\n")[0]
    many = p("$$\na\n\\\\\nb\n$$ {#eq:y}\n")[0]
    assert one["attrs"] == {"id": "eq:x", "latex": "a+b"}
    assert many["attrs"]["latex"] == "a\n\\\\\nb"


def test_unclosed_display_math_is_text():
    assert p("$$ a\n\nb\n")[0]["type"] == "paragraph"


# ----------------------------------------------------------------- writing

def test_canonical_output_is_readable():
    md = "Text with **bold**, *it*, `code` and [a link](http://x.org \"T\").\n"
    assert to_markdown({}, parse(md).doc) == md


def test_safe_fallback_for_ambiguous_emphasis():
    d = {"type": "doc", "content": [{"type": "paragraph", "content": [
        S.text("x"), S.text("!y", [{"type": "bold"}]), S.text("z")]}]}
    md = to_markdown({}, d)
    assert parse(md, ids=False).doc == S.normalize(d)
    assert "{.bold}" in md


def test_entities_guard_math_and_refs():
    d = {"type": "doc", "content": [{"type": "paragraph", "content": [
        S.node("mathInline", latex="x"), S.text("5 and"),
        S.node("crossRef", target="fig:a", form="default"), S.text(".b"),
        S.text(" word"), S.node("citation", items=[{"key": "k", "locator": None}], inText=True)]}]}
    md = to_markdown({}, d)
    assert parse(md, ids=False).doc == S.normalize(d)


def test_table_pipes_and_code():
    d = parse("| a | `b\\|c` |\n| --- | --: |\n| x \\| y | 2 |\n", ids=False).doc
    cell = d["content"][0]["content"][0]["content"][1]["content"][0]["content"][0]
    assert cell == {"type": "text", "text": "b|c", "marks": [{"type": "code"}]}
    assert parse(to_markdown({}, d), ids=False).doc == d


def test_adjacent_lists_stay_separate():
    d = {"type": "doc", "content": [
        {"type": "bulletList", "attrs": {"tight": True}, "content": [
            {"type": "listItem", "content": [{"type": "paragraph", "content": [S.text("a")]}]}]},
        {"type": "taskList", "attrs": {"tight": True}, "content": [
            {"type": "taskItem", "attrs": {"checked": True}, "content": [{"type": "paragraph", "content": [S.text("b")]}]}]},
        {"type": "bulletList", "attrs": {"tight": True}, "content": [
            {"type": "listItem", "content": [{"type": "paragraph", "content": [S.text("c")]}]}]},
    ]}
    md = to_markdown({}, d)
    assert parse(md, ids=False).doc == S.normalize(d)


def test_invalid_documents_are_rejected():
    bad = [
        {"type": "doc", "content": [{"type": "paragraph", "content": [{"type": "text", "text": ""}]}]},
        {"type": "doc", "content": [{"type": "listItem"}]},
        {"type": "doc", "content": [S.node("codeBlock", language="py thon")]},
        {"type": "doc", "content": [{"type": "paragraph", "content": [S.node("field", expr="lambda: 1")]}]},
        {"type": "doc", "content": [{"type": "paragraph", "content": [S.node("mathInline", latex="a$b")]}]},
        {"type": "doc", "content": [S.node("heading", level=7)]},
    ]
    for d in bad:
        with pytest.raises(S.SchemaError):
            S.validate(d)


# ----------------------------------------------------------------- properties

@settings(max_examples=400, deadline=None, suppress_health_check=[HealthCheck.too_slow, HealthCheck.data_too_large])
@given(documents)
def test_roundtrip_property(d):
    S.validate(d)
    md = to_markdown({}, d)
    got = parse(md, ids=False).doc
    assert got == S.normalize(d), md
    # canonical: writing the parsed document again gives the same text
    assert to_markdown({}, got) == md


@settings(max_examples=200, deadline=None, suppress_health_check=[HealthCheck.too_slow, HealthCheck.data_too_large])
@given(documents)
def test_normalize_is_idempotent_and_valid(d):
    n = S.normalize(d)
    S.validate(n)
    assert S.normalize(n) == n
    json.dumps(n)  # plain JSON for the editor
