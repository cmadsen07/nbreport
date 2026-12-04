"""The .pyreport file format and ReportDocument."""

import json
import os
import zipfile

import pytest

from pyshared.security.trust import TrustStore

from pyreport.model import schema as S
from pyreport.model.document import ReportDocument
from pyreport.persistence.bundle import (
    Bundle, BundleError, Outputs, build_members, load_bundle, new_bundle, save_bundle, write_members,
)

SAMPLE = """---
title: Link budget verification
docno: TR-2026-0142
---

# Introduction {#sec:intro}

The gain is {=gain_db:.1f} dB, see @fig:setup and [@iec61000-4-2].

```python {#code:load}
gain_db = 19.6
```

```text
not executed
```

::: figure {#fig:setup}
![bench](asset:ASSET){width=80%}

Test setup.
:::

::: sheet {#tbl:budget src=workbook:WB range="Results!A1:F30"}
Link budget.
:::

See @tbl:missing.
"""


def _bundle():
    b = new_bundle()
    aid = b.assets.add(b"\x89PNG fake picture", "bench.png", "image/png", "picture")
    wid = b.add_workbook(b"PK fake workbook", "Budget.pysheet")
    doc, warnings = ReportDocument.from_markdown(SAMPLE.replace("ASSET", aid).replace("WB", wid), b.document.id)
    assert warnings == []
    b.document = doc
    b.outputs["code:load"] = Outputs({"items": [{"type": "text", "text": "ok"}, {"type": "image", "blob": 0}]},
                                     [b"\x89PNG plot"])
    b.fields_cache = {"field:0": {"text": "19.6", "fresh": True}}
    b.library = [{"id": "iec61000-4-2", "type": "standard", "title": "EMC - Part 4-2"}]
    b.bib_files["refs"] = "@misc{x, title={X}}"
    b.annotations[aid] = {"shapes": [{"type": "arrow", "from": [1, 2], "to": [3, 4]}]}
    b.settings = {"python_executable": None, "template_profile": "company-report"}
    return b, aid, wid


def test_roundtrip(tmp_path):
    b, aid, wid = _bundle()
    path = str(tmp_path / "r.pyreport")
    save_bundle(b, path)
    c, warnings = load_bundle(path)
    assert warnings == []
    assert c.document.id == b.document.id
    assert c.document.meta == b.document.meta and c.document.doc == b.document.doc
    assert c.assets.get(aid).data == b"\x89PNG fake picture" and c.assets.get(aid).ext == "png"
    assert c.workbooks[wid].data == b"PK fake workbook" and c.workbooks[wid].ext == "pysheet"
    assert c.outputs["code:load"].blobs == [b"\x89PNG plot"]
    assert c.outputs["code:load"].data == b.outputs["code:load"].data
    assert c.fields_cache == b.fields_cache and c.library == b.library and c.bib_files == b.bib_files
    assert c.annotations == b.annotations and c.settings == b.settings
    # saving again gives the same members (apart from the modification time)
    m1, m2 = build_members(b), build_members(c)
    m1.pop("manifest.json"), m2.pop("manifest.json")
    assert m1 == m2


def test_document_queries():
    b, aid, wid = _bundle()
    d = b.document
    assert d.labels() == {"sec:intro": "heading", "code:load": "codeBlock", "fig:setup": "figure",
                          "tbl:budget": "sheetFigure"}
    assert d.executable_items() == [("code:code:load", "gain_db = 19.6"), ("field:0", "gain_db")]
    assert d.has_executable_content()
    assert d.broken_refs() == ["tbl:missing"]
    assert d.citation_keys() == ["iec61000-4-2"]
    assert d.asset_refs() == {aid} and d.workbook_refs() == {wid}
    assert b.unreferenced_assets() == []


def test_trust_follows_executable_content(tmp_path):
    b, _, _ = _bundle()
    store = TrustStore(str(tmp_path / "trust.json"))
    store.trust(b.document)
    assert store.is_trusted(b.document)
    edited = b.document.copy()
    edited.doc["content"][0]["content"] = [S.text("Intro")]  # text only: still trusted
    assert store.is_trusted(edited)
    code = [n for n in edited.nodes() if n["type"] == "codeBlock"][0]
    code["content"] = [S.text("import os; os.remove('x')")]
    assert not store.is_trusted(edited)


def test_unknown_members_survive(tmp_path):
    b, _, _ = _bundle()
    b.extra["future/feature.json"] = b'{"x": 1}'
    path = str(tmp_path / "r.pyreport")
    save_bundle(b, path)
    c, _ = load_bundle(path)
    assert c.extra == {"future/feature.json": b'{"x": 1}'}


def _rewrite(path, change):
    with zipfile.ZipFile(path) as zf:
        members = {n: zf.read(n) for n in zf.namelist()}
    change(members)
    with zipfile.ZipFile(path, "w") as zf:
        for n, d in members.items():
            zf.writestr(n, d)


def test_damaged_caches_are_dropped_with_a_warning(tmp_path):
    b, _, _ = _bundle()
    path = str(tmp_path / "r.pyreport")
    save_bundle(b, path)

    def damage(m):
        m["outputs/code+load/outputs.json"] = b"{not json"
        m["cache/fields.json"] = b"[]"

    _rewrite(path, damage)
    c, warnings = load_bundle(path)
    assert c.outputs == {} and c.fields_cache == {}
    assert len(warnings) == 2 and all("dropped damaged" in w for w in warnings)


@pytest.mark.parametrize("change, message", [
    (lambda m: m.update({"manifest.json": b'{"format": "pysheet-workbook"}'}), "not a PyReport document"),
    (lambda m: m.update({"manifest.json": json.dumps({"format": "pyreport-document", "format_version": 9,
                                                      "min_reader_version": 9, "document_id": "ab" * 8}).encode()}),
     "newer PyReport"),
    (lambda m: m.update({"document.md": b"---\n[bad yaml\n---\n"}), "document.md"),
    (lambda m: m.update({"../evil.txt": b"x"}), "unsafe member"),
    (lambda m: m.update({"refs/library.json": b'{"items": "x"}'}), "refs/library.json"),
    (lambda m: m.update({"settings/document.json": b'{"python_executable": 3}'}), "invalid setting"),
])
def test_invalid_files_are_rejected(tmp_path, change, message):
    b, _, _ = _bundle()
    path = str(tmp_path / "r.pyreport")
    save_bundle(b, path)
    _rewrite(path, change)
    with pytest.raises(BundleError, match=message):
        load_bundle(path)


def test_checksum_mismatch_warns(tmp_path):
    b, aid, _ = _bundle()
    path = str(tmp_path / "r.pyreport")
    save_bundle(b, path)
    _rewrite(path, lambda m: m.update({"assets/%s.png" % aid: b"changed"}))
    _, warnings = load_bundle(path)
    assert any("damaged" in w for w in warnings)


def test_failed_save_keeps_the_original(tmp_path):
    b, _, _ = _bundle()
    path = str(tmp_path / "r.pyreport")
    save_bundle(b, path)
    before = open(path, "rb").read()
    members = build_members(b)
    members["document.md"] = b"---\n[bad\n---\n"  # does not load back: the save must be refused
    with pytest.raises(BundleError):
        write_members(members, path)
    assert open(path, "rb").read() == before
    assert [n for n in os.listdir(tmp_path) if n.endswith(".tmp")] == []


def test_invalid_document_is_not_saved():
    b = new_bundle()
    b.document.doc = {"type": "doc", "content": [{"type": "heading", "attrs": {"level": 9}}]}
    with pytest.raises(BundleError, match="cannot be saved"):
        build_members(b)


def test_set_content_normalises_and_assigns_ids():
    d = ReportDocument()
    warnings = d.set_content({"type": "doc", "content": [
        {"type": "paragraph", "content": [S.text("a "), S.text(" b", [{"type": "bold"}])]},
        {"type": "paragraph"},
        S.node("codeBlock", [S.text("x = 1\n\n")], language="python"),
    ]})
    assert warnings == []
    assert d.doc["content"][0]["content"] == [S.text("a  "), S.text("b", [{"type": "bold"}])]
    assert len(d.doc["content"]) == 2
    code = d.doc["content"][1]
    assert code["attrs"]["id"].startswith("_") and code["content"] == [S.text("x = 1")]
