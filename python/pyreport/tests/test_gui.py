"""The main window with the real editor (QtWebEngine, offscreen)."""

import json
import os
from hypothesis import HealthCheck, given, settings
import struct
import time
import zlib

import pytest

pytest.importorskip("PySide6.QtWebEngineWidgets")

from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication, QMessageBox

from pyreport.app.controller import DocumentController, recovery_manager
from pyreport.app.settings import AppSettings
from pyreport.gui.main_window import MainWindow
from pyreport.model import schema as S
from pyreport.model.editor_json import from_editor, to_editor
from pyreport.model.markdown_in import parse
from pyreport.persistence.bundle import load_bundle

from docgen import documents

SAMPLE = os.path.join(os.path.dirname(__file__), "data", "sample.md")


# ----------------------------------------------------------------- helpers

def app():
    return QApplication.instance() or QApplication([])


def wait_until(cond, timeout=20.0):
    a = app()
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        a.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 50)
        if cond():
            return True
        time.sleep(0.01)
    raise AssertionError("timed out")


def fetch(win):
    box = {}
    win.editor.fetch(lambda j: box.setdefault("j", j))
    wait_until(lambda: "j" in box)
    return box["j"]


def js(win, code):
    """Evaluate *code* in the page; it may return a Promise."""
    box = {}
    key = "__r" + os.urandom(4).hex()
    wrapped = ("(async () => { let v; try { v = await (async () => (%s))(); } catch (e) { v = 'ERR ' + e; }"
               " window.%s = JSON.stringify(v === undefined ? null : v); })(); 0" % (code, key))
    win.editor.page().runJavaScript(wrapped, 0, lambda _: None)
    end = time.monotonic() + 15
    while time.monotonic() < end:
        box.pop("v", None)
        win.editor.page().runJavaScript("typeof window.%s === 'string' ? window.%s : '\\u0000'" % (key, key), 0,
                                        lambda v: box.__setitem__("v", v))
        wait_until(lambda: "v" in box)
        if isinstance(box["v"], str) and box["v"] != "\u0000":
            return json.loads(box["v"])
    raise AssertionError("script did not finish: %s (last %r)" % (code, box.get("v")))


def png(w=4, h=3):
    raw = b"".join(b"\x00" + b"\xff\x00\x00" * w for _ in range(h))

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


@pytest.fixture
def win(tmp_path, monkeypatch):
    monkeypatch.setenv("PYREPORT_DATA_DIR", str(tmp_path / "userdata"))
    app()
    w = MainWindow(AppSettings(str(tmp_path / "settings.json")), recovery_manager(str(tmp_path / "rec")),
                   check_recovery=False)
    w.show()
    wait_until(lambda: w.editor.is_ready)
    yield w
    # closing must not stop at a modal "save changes?" box
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Discard)
    w.close()
    w.deleteLater()
    app().processEvents()


def load(win, doc):
    win.ctl = DocumentController()
    win.ctl.document.doc = S.normalize(doc)
    win.ctl._saved_content = S.normalize(doc)
    loaded = []
    win.editor.loaded.connect(lambda: loaded.append(1))
    win._show_controller()
    wait_until(lambda: loaded)


# ----------------------------------------------------------------- tests

def test_sample_document_survives_the_editor(win):
    d = parse(open(SAMPLE, encoding="utf-8").read()).doc
    load(win, d)
    assert from_editor(fetch(win)) == S.normalize(d)
    assert win.editor.errors == []


@settings(max_examples=40, deadline=None, derandomize=True,
          suppress_health_check=[HealthCheck.function_scoped_fixture, HealthCheck.too_slow, HealthCheck.data_too_large])
@given(d=documents)
def test_generated_documents_survive_the_editor(win, d):
    d = S.normalize(d)
    load(win, d)
    got = from_editor(fetch(win))
    assert got == d, json.dumps(d)[:2000]
    assert win.editor.errors == []


def test_typing_updates_the_document_and_title(win):
    assert not win.ctl.dirty
    js(win, "pyreportEditor.chain().focus().insertContent('Hello **not bold** world').run()")
    wait_until(lambda: win.ctl.dirty)
    assert "*" in win.windowTitle()
    text = win.ctl.document.doc["content"][0]["content"][0]["text"]
    assert text.startswith("Hello")
    js(win, "pyreportEditor.commands.undo()")
    wait_until(lambda: not win.ctl.dirty)


def test_save_and_reopen(win, tmp_path):
    js(win, "pyreportEditor.commands.setContent({type:'doc',content:[{type:'heading',attrs:{level:1,id:'sec:intro'},"
            "content:[{type:'text',text:'Intro'}]},{type:'paragraph',content:[{type:'text',text:'Body'}]}]}, {emitUpdate: true})")
    wait_until(lambda: win.ctl.dirty)
    path = str(tmp_path / "r.pyreport")
    assert win._save_to(path, wait=True)
    assert not win.ctl.dirty and win.ctl.path == path
    b, warnings = load_bundle(path)
    assert warnings == []
    assert b.document.doc["content"][0]["attrs"] == {"level": 1, "id": "sec:intro"}
    assert b.document.to_markdown() == "# Intro {#sec:intro}\n\nBody\n"
    # reopen in a fresh controller and show it
    win.ctl = DocumentController()
    win._show_controller()
    win.open_path(path)
    wait_until(lambda: win.ctl.path == path)
    wait_until(lambda: from_editor(fetch(win)) == b.document.doc)
    assert path in win.settings.get("recent_files")


def test_background_save_keeps_later_edits_unsaved(win, tmp_path):
    path = str(tmp_path / "r.pyreport")
    js(win, "pyreportEditor.chain().focus().insertContent('one').run()")
    wait_until(lambda: win.ctl.dirty)
    win._save_to(path, wait=False)  # the save starts once the editor's content has arrived
    wait_until(lambda: win.ctl.path == path and not win._saving)
    assert not win.ctl.dirty
    js(win, "pyreportEditor.chain().focus().insertContent(' two').run()")
    wait_until(lambda: win.ctl.dirty)
    assert load_bundle(path)[0].document.to_markdown() == "one\n"


def test_source_view_apply_and_undo(win):
    win.source_dock.show()
    wait_until(lambda: win.source.text.toPlainText() == "")
    md = "---\ntitle: T\n---\n\n# Heading {#sec:h}\n\nA $x^2$ formula and {=gain:.1f}.\n"
    win.apply_source(md)
    wait_until(lambda: fetch(win)["content"][0]["type"] == "heading")
    assert win.ctl.document.meta == {"title": "T"}
    assert win.source.text.toPlainText() == md
    # undo in the editor reverts the replacement in one step
    js(win, "pyreportEditor.commands.undo()")
    wait_until(lambda: fetch(win)["content"][0]["type"] == "paragraph")
    # invalid text is refused with a message and changes nothing
    win.apply_source("---\n[broken\n---\n")
    assert win.source.status.text().startswith("Error")


def test_pasted_picture_becomes_a_figure_served_from_the_document(win):
    data = png(5, 4)
    win.insert_picture(data, "shot.png", "image/png")
    wait_until(lambda: any(b["type"] == "figure" for b in win.ctl.document.doc.get("content") or []))
    fig = next(b for b in win.ctl.document.doc["content"] if b["type"] == "figure")
    aid = fig["attrs"]["src"].split(":", 1)[1]
    assert win.ctl.bundle.assets.get(aid).data == data
    size = js(win, "new Promise(r => { const i = document.querySelector('.pr-figure img');"
                   " if (i.complete) r([i.naturalWidth, i.naturalHeight]); else { i.onload = () => r([i.naturalWidth, i.naturalHeight]);"
                   " i.onerror = () => r('error'); } })")
    assert size == [5, 4]


def test_paste_event_from_the_page(win):
    b64 = __import__("base64").b64encode(png()).decode()
    win.editor._on_message({"type": "paste_image", "mime": "image/png", "name": "clip.png", "data": b64})
    wait_until(lambda: any(b["type"] == "figure" for b in win.ctl.document.doc.get("content") or []))


def test_outline_lists_headings_and_figures(win):
    load(win, parse("# A {#sec:a}\n\nx\n\n## B\n\n::: figure {#fig:f}\n![](asset:ab12cd34)\n\nCap.\n:::\n\n# C\n").doc)
    wait_until(lambda: win.outline.tree.topLevelItemCount() == 2)
    a = win.outline.tree.topLevelItem(0)
    assert a.text(0) == "A" and a.child(0).text(0) == "B" and a.child(0).child(0).text(0) == "Figure: Cap."


def test_offline_everything_else_is_blocked(win):
    assert win.editor.interceptor.blocked == []
    r = js(win, "fetch('https://example.com/').then(() => 'reached').catch(() => 'blocked')")
    assert r == "blocked"
    r = js(win, "new Promise(res => { const i = new Image(); i.onload = () => res('loaded');"
                " i.onerror = () => res('blocked'); i.src = 'https://example.com/x.png'; })")
    assert r == "blocked"
    r = js(win, "new Promise(res => { const i = new Image(); i.onload = () => res('loaded');"
                " i.onerror = () => res('blocked'); i.src = 'file:///C:/Windows/win.ini'; })")
    assert r == "blocked"


def test_recovery_snapshot_is_offered_and_restored(tmp_path, monkeypatch):
    monkeypatch.setenv("PYREPORT_DATA_DIR", str(tmp_path / "userdata"))
    app()
    rec_dir = str(tmp_path / "rec")
    ctl = DocumentController()
    ctl.set_markdown("# Unsaved work\n")
    rec = recovery_manager(rec_dir)
    job = ctl.recovery_job(rec)
    job["info"]["pid"] = 999_999_999  # a process that is gone
    job["info"]["session"] = "other"
    rec.write_snapshot(job)
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    w = MainWindow(AppSettings(str(tmp_path / "s.json")), recovery_manager(rec_dir), check_recovery=True)
    w.show()
    wait_until(lambda: w.ctl.document.doc["content"] and w.ctl.document.doc["content"][0]["type"] == "heading")
    assert w.ctl.dirty
    wait_until(lambda: w.editor.is_ready)
    wait_until(lambda: from_editor(fetch(w))["content"][0]["type"] == "heading")
    w.ctl.dirty_extra = False
    w.ctl._saved_content = S.normalize(w.ctl.document.doc)
    w.close()


def test_close_asks_to_save(win, monkeypatch):
    js(win, "pyreportEditor.chain().focus().insertContent('x').run()")
    wait_until(lambda: win.ctl.dirty)
    asked = []
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: asked.append(1) or QMessageBox.StandardButton.Cancel)
    win.close()
    assert asked and win.isVisible()


def test_slash_menu_inserts_blocks(win):
    js(win, "pyreportEditor.chain().focus().insertContent('/equa').run()")
    items = js(win, "new Promise(r => setTimeout(() => r(Array.from(document.querySelectorAll('.pr-menu-item'))"
                    ".map(e => e.textContent)), 100))")
    assert items == ["Equation"]
    js(win, "pyreportEditor.view.dom.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true}))")
    wait_until(lambda: any(b["type"] == "mathBlock" for b in win.ctl.document.doc.get("content") or []))
    assert js(win, "document.querySelectorAll('.pr-menu').length") == 0
    # the typed "/equa" is gone
    assert all(b["type"] != "paragraph" or "/" not in json.dumps(b) for b in win.ctl.document.doc["content"])


def test_inline_math_input_rule(win):
    js(win, "pyreportEditor.chain().focus().insertContent('Gain ').run()")
    for ch in "$G_0$":
        js(win, "(() => { const v = pyreportEditor.view; const {from, to} = v.state.selection;"
                " if (!v.someProp('handleTextInput', f => f(v, from, to, %s))) v.dispatch(v.state.tr.insertText(%s)); })()"
                % (json.dumps(ch), json.dumps(ch)))
    wait_until(lambda: any(n.get("type") == "mathInline" for b in win.ctl.document.doc.get("content") or []
                           for n in b.get("content") or []))
    para = win.ctl.document.doc["content"][0]["content"]
    assert para[-1] == {"type": "mathInline", "attrs": {"latex": "G_0"}}


TWO_CODE = "```python {#code:a}\nx = 1\n```\n\n```python {#code:b}\ny = 2\n```\n"


def _types(win):
    return [b["type"] for b in win.ctl.document.doc["content"]]


def test_arrow_down_out_of_a_code_block_makes_a_text_line(win):
    load(win, parse(TWO_CODE).doc)
    # cursor at the end of the first code block, then the down arrow
    js(win, "(() => { const c = document.querySelector('.pr-code .cm-content'); c.focus();"
            " const v = c.cmView ? c.cmView.view : null; return 0; })()")
    js(win, "(() => { const ed = pyreportEditor; let pos = null; ed.state.doc.descendants((n, p) => {"
            " if (pos === null && n.type.name === 'codeBlock') pos = p; });"
            " ed.commands.setTextSelection(pos + 1 + 'x = 1'.length); })()")
    js(win, "(() => { const c = document.querySelector('.pr-code .cm-content'); c.focus();"
            " c.dispatchEvent(new KeyboardEvent('keydown', {key: 'ArrowDown', bubbles: true, cancelable: true})); })()")
    js(win, "pyreportEditor.commands.insertContent('Between the blocks')")
    wait_until(lambda: _types(win) == ["codeBlock", "paragraph", "codeBlock"])
    assert win.ctl.document.doc["content"][1]["content"] == [S.text("Between the blocks")]


def test_plus_button_adds_a_text_line_below_a_block(win):
    load(win, parse(TWO_CODE).doc)
    js(win, "(() => { const c = document.querySelector('.pr-code .cm-content');"
            " c.dispatchEvent(new MouseEvent('mousemove', {bubbles: true, clientX: 10, clientY: 10})); })()")
    assert js(win, "getComputedStyle(document.querySelector('.pr-add')).display") == "block"
    js(win, "document.querySelector('.pr-add').dispatchEvent(new MouseEvent('mousedown', {bubbles: true, cancelable: true}))")
    js(win, "pyreportEditor.commands.insertContent('Added with plus')")
    wait_until(lambda: _types(win) == ["codeBlock", "paragraph", "codeBlock"])
    assert win.ctl.document.doc["content"][1]["content"] == [S.text("Added with plus")]


def test_alt_enter_adds_text_lines(win):
    load(win, parse(TWO_CODE).doc)
    # Alt+Enter inside the first code block: a text line below it
    js(win, "(() => { const c = document.querySelector('.pr-code .cm-content'); c.focus();"
            " c.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', altKey: true, bubbles: true, cancelable: true})); })()")
    js(win, "pyreportEditor.commands.insertContent('below a')")
    wait_until(lambda: _types(win) == ["codeBlock", "paragraph", "codeBlock"])
    # Alt+Shift+Enter in that paragraph: a text line above it
    js(win, "pyreportEditor.view.dom.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', altKey: true, shiftKey: true,"
            " bubbles: true, cancelable: true}))")
    js(win, "pyreportEditor.commands.insertContent('above')")
    wait_until(lambda: _types(win) == ["codeBlock", "paragraph", "paragraph", "codeBlock"])
    assert [b["content"][0]["text"] for b in win.ctl.document.doc["content"][1:3]] == ["above", "below a"]
    # the menu command does the same
    win.editor.command("addLineBelow")
    js(win, "pyreportEditor.commands.insertContent('menu')")
    wait_until(lambda: _types(win).count("paragraph") == 3)


def _type(win, text):
    for ch in text:
        js(win, "(() => { const v = pyreportEditor.view; const {from, to} = v.state.selection;"
                " if (!v.someProp('handleTextInput', f => f(v, from, to, %s))) v.dispatch(v.state.tr.insertText(%s)); })()"
                % (json.dumps(ch), json.dumps(ch)))


def test_typing_a_field_makes_a_field(win):
    js(win, "pyreportEditor.chain().focus().insertContent('Gain ').run()")
    _type(win, "{=gain_db.max():.1f}")
    wait_until(lambda: any(n.get("type") == "field" for b in win.ctl.document.doc.get("content") or []
                           for n in b.get("content") or []))
    field = win.ctl.document.doc["content"][0]["content"][-1]
    assert field == {"type": "field", "attrs": {"expr": "gain_db.max()", "format": ".1f"}}


def test_insert_field_command_asks_for_the_expression(win):
    js(win, "pyreportEditor.chain().focus().insertContent('Count: ').run()")
    win.editor.command("insertField")
    wait_until(lambda: js(win, "document.querySelector('.pr-edit') !== null"))
    js(win, "(() => { const b = document.querySelector('.pr-edit'); b.value = 'd[\"a\"]';"
            " b.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true})); })()")
    wait_until(lambda: any(n.get("type") == "field" for b in win.ctl.document.doc.get("content") or []
                           for n in b.get("content") or []))
    field = win.ctl.document.doc["content"][0]["content"][-1]
    assert field["attrs"] == {"expr": 'd["a"]', "format": None}
