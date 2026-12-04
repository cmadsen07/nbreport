"""Document structure in the window: numbers, @ menu, labels, problems, properties, references."""

import pytest

pytest.importorskip("PySide6.QtWebEngineWidgets")

from PySide6.QtWidgets import QInputDialog, QMessageBox

from pyreport.app.controller import DocumentController, recovery_manager
from pyreport.app.settings import AppSettings
from pyreport.gui.main_window import MainWindow
from pyreport.model import schema as S
from pyreport.persistence.bundle import Outputs, load_bundle

from test_gui import app, fetch, js, wait_until

DOC = """---
title: Structure test
---

[TOC]

# Introduction {#sec:intro}

See @fig:a, @tbl:t, @eq:e, @fig:nope and [@smith2020, p. 4].

::: figure {#fig:a}
![](asset:ab12cd34)

The setup.
:::

::: figure
![](asset:ab12cd35)

Unlabelled.
:::

$$ x = 1 $$ {#eq:e}

# Results

::: table {#tbl:t}
| a |
| --- |
| 1 |

Values.
:::

```python {#code:c}
x = 1
```

::: bibliography
:::
"""


@pytest.fixture
def win(tmp_path, monkeypatch):
    app()
    w = MainWindow(AppSettings(str(tmp_path / "s.json")), recovery_manager(str(tmp_path / "rec")), check_recovery=False)
    w.show()
    wait_until(lambda: w.editor.is_ready)
    yield w
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Discard)
    w.close()


def show(win, md=DOC):
    ctl = DocumentController()
    ctl.set_markdown(md)
    ctl._saved_content = S.normalize(ctl.document.doc)
    ctl._saved_meta = dict(ctl.document.meta)
    loaded = []
    win.editor.loaded.connect(lambda: loaded.append(1))
    win._replace_controller(ctl)
    wait_until(lambda: loaded)


def texts(win, selector):
    return js(win, "Array.from(document.querySelectorAll(%r)).map(e => e.textContent)" % selector)


def test_numbers_toc_and_problems(win):
    show(win)
    wait_until(lambda: texts(win, ".pr-crossRef") == ["Figure 1", "Table 1", "(1)", "@fig:nope"])
    assert "pr-broken" in js(win, "document.querySelectorAll('.pr-crossRef')[3].className")
    prefixes = js(win, "Array.from(document.querySelectorAll('.pr-figure')).map(e => e.style.getPropertyValue('--pr-prefix'))")
    assert prefixes[:2] == ['"Figure 1: "', '"Figure 2: "'] and prefixes[2] == '"Table 1: "'
    assert texts(win, ".pr-eqno") == ["(1)"]
    assert texts(win, ".pr-toc-entry") == ["1 Introduction", "2 Results"]
    msgs = win.structure.problems.messages()
    assert any("@fig:nope" in m for m in msgs) and any("[smith2020]" in m for m in msgs)
    assert texts(win, ".pr-citation") == ["[1, p. 4]"]
    assert texts(win, ".pr-bib-entry") == ["[1] smith2020 (not in the reference list)"]


def test_numbers_follow_edits(win):
    show(win)
    wait_until(lambda: texts(win, ".pr-crossRef")[0] == "Figure 1")
    # a new captioned figure before fig:a renumbers it
    js(win, "(() => { const ed = pyreportEditor; let pos = null; ed.state.doc.descendants((n, p) => {"
            " if (pos === null && n.type.name === 'figure') pos = p; });"
            " ed.chain().insertContentAt(pos, {type: 'figure', attrs: {src: 'asset:ab12cd99'},"
            " content: [{type: 'caption', content: [{type: 'text', text: 'New first figure'}]}]}).run(); })()")
    wait_until(lambda: texts(win, ".pr-crossRef")[0] == "Figure 2", 10)


def test_at_menu_inserts_cross_reference(win):
    show(win, "# A {#sec:a}\n\n::: figure {#fig:pic}\n![](asset:ab12cd34)\n\nPicture.\n:::\n\nText\n")
    wait_until(lambda: win.structure.last and win.structure.last["labels"])
    js(win, "pyreportEditor.chain().focus('end').insertContent(' @pic').run()")
    items = js(win, "new Promise(r => setTimeout(() => r(Array.from(document.querySelectorAll('.pr-menu-item'))"
                    ".map(e => e.textContent)), 150))")
    assert len(items) == 1 and items[0].startswith("Figure 1") and "fig:pic" in items[0]
    js(win, "pyreportEditor.view.dom.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true}))")
    wait_until(lambda: any(n.get("type") == "crossRef" for n in win.ctl.document.doc["content"][-1].get("content") or []))
    wait_until(lambda: texts(win, ".pr-crossRef") == ["Figure 1"])


def test_label_dialog_sets_and_moves_outputs(win, monkeypatch):
    show(win)
    win.ctl.bundle.outputs["code:c"] = Outputs({"items": [], "count": 1, "status": "ok", "code_hash": "x"}, [])
    # cursor into the code block
    js(win, "(() => { const ed = pyreportEditor; let pos = null; ed.state.doc.descendants((n, p) => {"
            " if (pos === null && n.type.name === 'codeBlock') pos = p; }); ed.commands.setTextSelection(pos + 2); })()")
    wait_until(lambda: win.structure.target and win.structure.target["type"] == "codeBlock")
    answers = iter([("code:bad label", True), ("fig:plot", True)])
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: next(answers))
    warned = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: warned.append(a[2]))
    win.structure._label_dialog()
    assert warned  # the first answer was refused
    wait_until(lambda: "fig:plot" in win.ctl.document.labels())
    assert "code:c" not in win.ctl.bundle.outputs and "fig:plot" in win.ctl.bundle.outputs
    wait_until(lambda: win.structure.last["numbering"].get("fig:plot") == "Figure 3")


def test_properties_dock_edits_front_matter(win):
    show(win)
    p = win.structure.properties
    assert p.edits["title"].text() == "Structure test"
    p.edits["docno"].setText("TR-1")
    p.edits["docno"].editingFinished.emit()
    assert win.ctl.document.meta["docno"] == "TR-1" and win.ctl.dirty
    p._add_revision()
    p.revisions.item(0, 0).setText("A")
    p.revisions.item(0, 2).setText("First issue")
    assert win.ctl.document.meta["revisions"] == [{"rev": "A", "text": "First issue"}]
    assert win.ctl.markdown().startswith("---\ntitle: Structure test\ndocno: TR-1\nrevisions:\n- rev: A\n")


def test_properties_of_a_new_report_reach_the_document(win):
    # a fresh window, nothing opened: the dock must edit this document's front matter (found by the journey suite)
    p = win.structure.properties
    p.edits["title"].setText("New report")
    p.edits["title"].editingFinished.emit()
    assert win.ctl.document.meta["title"] == "New report" and win.ctl.dirty
    assert win.ctl.markdown().startswith("---\ntitle: New report\n")


def test_bibtex_import_numbers_citations(win, tmp_path):
    show(win)
    bib = tmp_path / "refs.bib"
    bib.write_text("@article{smith2020, author = {Smith, Anna}, title = {Gain}, journal = {J}, year = 2020}\n",
                   encoding="utf-8")
    win.structure.import_bibtex(str(bib))
    assert [i["id"] for i in win.ctl.bundle.library] == ["smith2020"] and win.ctl.bundle.bib_files["refs"]
    wait_until(lambda: texts(win, ".pr-bib-entry") == ["[1] A. Smith, “Gain”, J, 2020."])
    assert not any("[smith2020]" in m for m in win.structure.problems.messages())
    assert win.structure.references.table.rowCount() == 1
    path = str(tmp_path / "s.pyreport")
    assert win._save_to(path, wait=True)
    b, _ = load_bundle(path)
    assert b.library[0]["id"] == "smith2020" and "refs" in b.bib_files


def test_add_reference_dialog(win, monkeypatch):
    show(win)

    def fake(dlg):
        dlg.key.setText("smith2020")
        dlg.authors.setPlainText("Smith, Anna\nIEC")
        dlg.fields["title"].setText("A title")
        dlg.year.setText("2021")
        dlg._accept()
        return dlg.result()

    monkeypatch.setattr(win, "_exec_dialog", fake)
    win.structure.add_reference()
    item = win.ctl.bundle.library[0]
    assert item["id"] == "smith2020" and item["author"] == [{"family": "Smith", "given": "Anna"}, {"literal": "IEC"}]
    assert item["issued"] == {"date-parts": [[2021]]}
    wait_until(lambda: texts(win, ".pr-citation") == ["[1, p. 4]"] and "pr-broken" not in
               js(win, "document.querySelector('.pr-citation').className"))
