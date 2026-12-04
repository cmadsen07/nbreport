"""Document JSON <-> editor JSON (pure Python; the real editor is tested in test_gui.py)."""

from hypothesis import HealthCheck, given, settings

from pyreport.model import schema as S
from pyreport.model.editor_json import from_editor, to_editor

from docgen import documents


@settings(max_examples=300, deadline=None, suppress_health_check=[HealthCheck.too_slow, HealthCheck.data_too_large])
@given(documents)
def test_roundtrip_through_editor_json(d):
    assert from_editor(to_editor(d)) == S.normalize(d)


def test_editor_requirements_are_added_and_removed():
    d = {"type": "doc", "content": [
        {"type": "bulletList", "attrs": {"tight": True}, "content": [{"type": "listItem"}]},
        S.node("figure", src="asset:ab12cd34", alt="x"),
    ]}
    e = to_editor(d)
    assert e["content"][0]["content"][0]["content"] == [{"type": "paragraph"}]
    assert e["content"][1]["content"] == [{"type": "caption"}]
    assert to_editor({"type": "doc", "content": []})["content"] == [{"type": "paragraph"}]
    assert from_editor(e) == S.normalize(d)


def test_tiptap_extras_are_dropped():
    j = {"type": "doc", "content": [
        {"type": "orderedList", "attrs": {"start": 3, "type": None, "tight": True}, "content": [
            {"type": "listItem", "content": [{"type": "paragraph", "content": [
                {"type": "text", "text": "x", "marks": [{"type": "link", "attrs": {
                    "href": "http://x.org", "target": "_blank", "rel": "noopener", "class": None, "title": None}}]},
                {"type": "image", "attrs": {"src": "asset:1", "alt": None, "title": None, "width": 10}},
            ]}]}]},
        {"type": "table", "content": [
            {"type": "tableRow", "content": [
                {"type": "tableHeader", "attrs": {"colspan": 1, "rowspan": 1, "colwidth": None, "align": None},
                 "content": [{"type": "paragraph", "content": [{"type": "text", "text": "a"}]},
                             {"type": "paragraph", "content": [{"type": "text", "text": "b"}]}]}]},
            {"type": "tableRow", "content": [
                {"type": "tableHeader", "attrs": {"colspan": 1, "rowspan": 1, "colwidth": None},
                 "content": [{"type": "paragraph", "content": [
                     {"type": "text", "text": "c"}, {"type": "hardBreak"}, {"type": "text", "text": "d"}]}]}]},
        ]},
        {"type": "codeBlock", "attrs": {"language": None, "id": "_abc12345"}, "content": [{"type": "text", "text": "x"}]},
    ]}
    d = from_editor(j)
    ol, table, code = d["content"]
    assert ol["attrs"] == {"start": 3, "tight": True}
    para = ol["content"][0]["content"][0]["content"]
    assert para[0]["marks"] == [{"type": "link", "attrs": {"href": "http://x.org", "title": None}}]
    assert para[1]["attrs"] == {"src": "asset:1", "alt": "", "title": None, "width": None}   # TipTap's pixel width dropped
    j2 = {"type": "doc", "content": [{"type": "paragraph", "content": [
        {"type": "image", "attrs": {"src": "asset:1", "alt": None, "title": None, "width": "1cm"}}]}]}
    assert from_editor(j2)["content"][0]["content"][0]["attrs"]["width"] == "1cm"   # PyReport's own width kept
    assert table["content"][0]["content"][0]["content"][0]["content"] == [S.text("a b")]
    second = table["content"][1]["content"][0]
    assert second["type"] == "tableCell" and second["content"][0]["content"] == [S.text("c d")]
    assert code["attrs"]["language"] == ""
