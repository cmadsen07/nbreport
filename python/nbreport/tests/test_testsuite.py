"""The manual test suite generator: every case is written, the notebooks convert, the templates convert."""

import json
import os
import re

import pytest


def test_testsuite_writes_every_case(tmp_path, monkeypatch):
    pytest.importorskip("matplotlib")
    from nbreport import testsuite as T
    from nbreport.convert import convert
    from nbreport.testsuite_cases import AREAS

    root = str(tmp_path / "suite")
    written = T.new_testsuite(root)
    ids = [c.id for a in AREAS for c in a.cases]
    assert len(ids) == len(set(ids)), "duplicate case ids"
    checklist = open(os.path.join(root, "MANUAL-TESTS.md"), encoding="utf-8").read()
    assert all("**%s ·" % i in checklist for i in ids)
    assert written[-1].endswith(("results.xlsx", "results.csv"))
    for a in AREAS:
        if not a.folder or a.code == "ERR":
            continue
        path = os.path.join(root, a.folder, "report.ipynb")
        text = open(path, encoding="utf-8").read()
        assert all("**%s ·" % c.id in text for c in a.cases)
        c = convert(path)                                   # not run: the Markdown parts must still convert
        assert not [w for w in c.warnings if "front matter" in w], (a.code, c.warnings)
    # the header cells hold no live syntax: references in expectations are in backticks
    for a in AREAS:
        for case in a.cases:
            bare = re.sub(r"`[^`]*`", "", case.expected)
            assert not re.search(r"(?<![\w`])@[a-z]+:[\w-]", bare), case.id
    assert os.path.isfile(os.path.join(root, "12-errors", "ERR-09", "Måling 1.ipynb"))
    with pytest.raises(Exception, match="not empty"):
        T.new_testsuite(root)


def test_testsuite_templates_convert(tmp_path, monkeypatch):
    pytest.importorskip("matplotlib")
    import pyreport.export.profile as P

    from nbreport import testsuite as T
    from nbreport import wordtemplate as W

    profiles = tmp_path / "profiles"
    profiles.mkdir()
    monkeypatch.setattr(P, "profiles_dir", lambda: str(profiles))
    T._templates(str(tmp_path))
    prof, rep, _ = W.make_profile(str(tmp_path / "templates" / "T03-properties.docx"), "t03", check=False)
    assert rep.properties == {"ProjectNumber": "project_number", "Document Number": "docno",
                              "Classification": "classification"}
    prof, rep, _ = W.make_profile(str(tmp_path / "templates" / "T04-lists.docx"), "t04", check=False)
    assert rep.lists == ["contents", "list of figures", "list of tables"]
    prof, rep, _ = W.make_profile(str(tmp_path / "templates" / "T02-split.docx"), "t02", check=False)
    assert {"title", "docno", "revision", "date", "project"} <= set(prof.fields)
    prof, rep, _ = W.make_profile(str(tmp_path / "templates" / "T08-unknown.docx"), "t08", check=False)
    assert "customer" in prof.fields
