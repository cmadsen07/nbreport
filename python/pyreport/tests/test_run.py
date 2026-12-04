"""Running code from the window: real editor, real kernel (in this Python)."""

import json
import sys

import pytest

pytest.importorskip("PySide6.QtWebEngineWidgets")

from PySide6.QtWidgets import QMessageBox

from pyshared.security.trust import TrustStore

from pyreport.app.controller import DocumentController, recovery_manager
from pyreport.app.settings import AppSettings
from pyreport.gui.main_window import MainWindow
from pyreport.model import schema as S
from pyreport.model.markdown_in import parse
from pyreport.persistence.bundle import load_bundle

from test_gui import app, fetch, js, wait_until

DOC = """# Run test

The gain is {=gain:.1f} dB and the count is {=n}.

```python {#code:a}
gain = 19.61
n = 3
print("hello from a")
gain * 2
```

```python {#code:b}
import pandas as pd
pd.DataFrame({"f": [1, 2], "v": [0.5, 0.25]})
```

```python {#code:err}
1 / 0
```
"""

YES = QMessageBox.StandardButton.Yes
NO = QMessageBox.StandardButton.No


@pytest.fixture
def win(tmp_path, monkeypatch):
    app()
    settings = AppSettings(str(tmp_path / "settings.json"))
    settings.set("python_executable", sys.executable)
    w = MainWindow(settings, recovery_manager(str(tmp_path / "rec")), check_recovery=False,
                   trust=TrustStore(str(tmp_path / "trust.json"), id_key="document_id"))
    w.kernel.ask = lambda *a, **k: YES
    w.show()
    wait_until(lambda: w.editor.is_ready)
    yield w
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Discard)
    w.close()


def show(win, md, path=None):
    ctl = DocumentController()
    ctl.set_markdown(md)
    ctl.path = path
    ctl._saved_content = S.normalize(ctl.document.doc)
    loaded = []
    win.editor.loaded.connect(lambda: loaded.append(1))
    win._replace_controller(ctl)
    wait_until(lambda: loaded)


def outputs(win, bid):
    o = win.ctl.bundle.outputs.get(bid)
    return o.data if o else None


def dom(win, bid, what="text"):
    """The rendered output area of a block (by its position among code blocks)."""
    ids = [b for _, b, _ in win.kernel.runner.code_blocks()]
    k = ids.index(bid)
    expr = "document.querySelectorAll('.pr-code')[%d]" % k
    if what == "text":
        return js(win, expr + ".querySelector('.pr-output').innerText")
    if what == "count":
        return js(win, expr + ".querySelector('.pr-count').textContent")
    if what == "class":
        return js(win, expr + ".className")
    return js(win, expr + "." + what)


def test_run_button_runs_one_block(win):
    show(win, DOC)
    js(win, "document.querySelector('.pr-run').dispatchEvent(new MouseEvent('mousedown', {bubbles: true}))")
    wait_until(lambda: outputs(win, "code:a") is not None, 60)
    data = outputs(win, "code:a")
    assert data["status"] == "ok" and data["count"] == 1
    kinds = [(i["type"], i.get("text")) for i in data["items"]]
    assert ("stream", "hello from a\n") in kinds and ("text", "39.22") in kinds
    wait_until(lambda: "39.22" in dom(win, "code:a"))
    assert dom(win, "code:a", "count") == "[1]"
    assert outputs(win, "code:b") is None
    assert win.ctl.dirty  # outputs are part of the document


def test_run_all_tables_errors_and_fields(win):
    show(win, DOC)
    win.kernel.run_all()
    wait_until(lambda: outputs(win, "code:err") is not None, 60)
    assert outputs(win, "code:b")["items"][0]["type"] == "table"
    err = outputs(win, "code:err")
    assert err["status"] == "error" and "ZeroDivisionError" in err["items"][0]["text"]
    wait_until(lambda: "pr-failed" in dom(win, "code:err", "class"))
    assert js(win, "document.querySelector('.pr-code:nth-of-type(2) table') !== null || "
                   "document.querySelectorAll('.pr-output table').length === 1")
    # fields are evaluated after the last run
    wait_until(lambda: js(win, "Array.from(document.querySelectorAll('.pr-field')).map(e => e.textContent)") == ["19.6", "3"])
    assert win.ctl.bundle.fields_cache


def test_ctrl_enter_in_the_code_editor(win):
    show(win, DOC)
    js(win, "(() => { const c = document.querySelector('.pr-code .cm-content'); c.focus();"
            " c.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', ctrlKey: true, bubbles: true, cancelable: true})); })()")
    wait_until(lambda: outputs(win, "code:a") is not None, 60)


def test_editing_code_marks_output_stale(win):
    show(win, DOC)
    win.kernel.run_blocks(["code:a"])
    wait_until(lambda: outputs(win, "code:a") is not None, 60)
    wait_until(lambda: js(win, "Array.from(document.querySelectorAll('.pr-field')).map(e => e.className).join(' ')").count("pr-field-value") == 2)
    # edit the code through the document (as typing in the block does)
    js(win, "(() => { const ed = pyreportEditor; let pos = null; ed.state.doc.descendants((n, p) => {"
            " if (pos === null && n.type.name === 'codeBlock') pos = p; });"
            " ed.chain().insertContentAt(pos + 1, 'x = 0\\n').run(); })()")
    wait_until(lambda: "pr-stale" in dom(win, "code:a", "class"))
    assert "edited since run" in dom(win, "code:a", "querySelector('.pr-code-state').textContent")
    wait_until(lambda: "pr-field-stale" in js(win, "document.querySelector('.pr-field').className"))


def test_interrupt_and_restart(win):
    show(win, "```python {#code:loop}\nimport time\nwhile True:\n    time.sleep(0.01)\n```\n\n"
              "```python {#code:after}\n1 + 1\n```\n")
    win.kernel.run_all()
    wait_until(lambda: win.kernel.runner.busy() and win.kernel.client.state == "busy", 60)
    wait_until(lambda: "running" in dom(win, "code:loop", "querySelector('.pr-code-state').textContent"), 30)
    assert dom(win, "code:after", "querySelector('.pr-code-state').textContent") == "queued"
    import time

    time.sleep(1.0)
    win.kernel.interrupt()
    wait_until(lambda: outputs(win, "code:loop") is not None, 20)
    assert outputs(win, "code:loop")["status"] == "interrupted"
    wait_until(lambda: not win.kernel.runner.busy(), 20)
    assert outputs(win, "code:after") is None  # the queued run was cancelled
    win.kernel.restart()
    wait_until(lambda: win.kernel.client.state == "idle", 60)
    win.kernel.run_blocks(["code:after"])
    wait_until(lambda: outputs(win, "code:after") is not None, 60)
    assert outputs(win, "code:after")["count"] == 1  # a fresh session


def test_plots_are_shown(win):
    pytest.importorskip("matplotlib")
    show(win, "```python {#code:p}\nimport matplotlib\nmatplotlib.use('Agg')\nimport matplotlib.pyplot as plt\n"
              "plt.plot([1, 3, 2])\nplt.title('t')\n```\n")
    win.kernel.run_all()
    wait_until(lambda: outputs(win, "code:p") is not None, 60)
    img = [i for i in outputs(win, "code:p")["items"] if i["type"] == "image"]
    assert len(img) == 1
    size = js(win, "new Promise(r => { const i = document.querySelector('.pr-output img');"
                   " if (!i) r(null); else if (i.complete) r(i.naturalWidth); else i.onload = () => r(i.naturalWidth); })")
    assert size and size > 100


def test_declining_trust_runs_nothing(win):
    show(win, DOC)
    win.kernel.ask = lambda *a, **k: NO
    win.kernel.run_all()
    app().processEvents()
    assert not win.kernel.client.running and win.ctl.bundle.outputs == {}
    assert not win.kernel.trusted


def test_outputs_and_fields_are_saved_and_shown_without_running(win, tmp_path):
    show(win, DOC)
    win.kernel.run_all()
    wait_until(lambda: outputs(win, "code:err") is not None and win.ctl.bundle.fields_cache, 60)
    wait_until(lambda: not win.kernel.runner.busy() and win.kernel.runner.field_exec is None, 30)
    path = str(tmp_path / "run.pyreport")
    assert win._save_to(path, wait=True)
    b, _ = load_bundle(path)
    assert set(b.outputs) == {"code:a", "code:b", "code:err"} and b.fields_cache
    # reopen: outputs and field values are shown, nothing runs
    win.kernel.client.shutdown()
    win.open_path(path)
    wait_until(lambda: win.ctl.path == path)
    wait_until(lambda: "39.22" in dom(win, "code:a"))
    wait_until(lambda: js(win, "Array.from(document.querySelectorAll('.pr-field')).map(e => e.textContent)") == ["19.6", "3"])
    assert not win.kernel.client.running
    assert win.kernel.trusted  # trusted and saved in this session: still trusted


def test_untrusted_document_asks_before_running(win, tmp_path):
    asked = []
    win.kernel.ask = lambda *a, **k: asked.append(a[2]) or YES
    show(win, DOC)
    win.kernel.run_blocks(["code:a"])
    assert asked and "3 code blocks" in asked[0] and "pandas" in asked[0]
    wait_until(lambda: outputs(win, "code:a") is not None, 60)
    win.kernel.run_blocks(["code:b"])
    assert len(asked) == 1  # trusted for the rest of the session


def test_completions_come_from_the_kernel(win):
    show(win, DOC)
    win.kernel.run_blocks(["code:a"])
    wait_until(lambda: outputs(win, "code:a") is not None, 60)
    replies = []
    win.editor.reply = lambda req, **payload: replies.append((req, payload))
    win.editor._on_message({"type": "complete", "req": "q1", "block": "code:a", "text": "gai"})
    wait_until(lambda: replies)
    req, payload = replies[0]
    assert req == "q1" and payload["prefix"] == "gai" and ["gain", "variable"] in payload["items"]


def test_console_runs_in_the_document_session(win):
    show(win, DOC)
    win.kernel.run_blocks(["code:a"])
    wait_until(lambda: outputs(win, "code:a") is not None, 60)
    win.kernel.run_console("print(gain + 1)\ngain")
    wait_until(lambda: "19.61\n" in win.kernel.console.text().split("20.61\n", 1)[-1], 30)
    assert "hello from a" in win.kernel.console.text()


def test_python_is_chosen_when_none_is_set(win, monkeypatch):
    win.settings.set("python_executable", None)
    show(win, DOC)
    shown = []

    def fake_exec(dlg):
        shown.append(dlg)
        dlg.chosen = sys.executable
        dlg.for_all.setChecked(True)
        return dlg.DialogCode.Accepted

    monkeypatch.setattr(win, "_exec_dialog", fake_exec)
    win.kernel.run_blocks(["code:a"])
    assert shown and win.settings.get("python_executable") == sys.executable
    wait_until(lambda: outputs(win, "code:a") is not None, 60)


def test_kernel_crash_is_reported(win):
    show(win, "```python {#code:die}\nimport os\nos._exit(3)\n```\n")
    win.kernel.run_all()
    wait_until(lambda: outputs(win, "code:die") is not None, 60)
    data = outputs(win, "code:die")
    assert data["status"] == "error" and "stopped unexpectedly" in data["items"][-1]["text"]
    assert win.kernel.client.state == "dead"


def test_a_new_code_block_without_a_label_runs(win):
    show(win, "Some text.\n")
    # a code block made in the editor (as the / menu does), then code typed into it
    js(win, "pyreportEditor.chain().focus('end').insertContent({type: 'codeBlock', attrs: {language: 'python'},"
            " content: [{type: 'text', text: '21 * 2'}]}).run()")
    wait_until(lambda: any(b["type"] == "codeBlock" for b in win.ctl.document.doc["content"]))
    block = next(b for b in win.ctl.document.doc["content"] if b["type"] == "codeBlock")
    bid = block["attrs"]["id"]
    assert bid and bid.startswith("_")
    # the editor has the same id as the document
    assert js(win, "(() => { let id = null; pyreportEditor.state.doc.descendants(n => {"
                   " if (n.type.name === 'codeBlock') id = n.attrs.id; }); return id; })()") == bid
    js(win, "document.querySelector('.pr-run').dispatchEvent(new MouseEvent('mousedown', {bubbles: true}))")
    wait_until(lambda: outputs(win, bid) is not None, 60)
    assert {"type": "text", "text": "42"} in outputs(win, bid)["items"]
    wait_until(lambda: "42" in js(win, "document.querySelector('.pr-output').innerText"))


def test_a_pasted_copy_of_a_code_block_gets_its_own_id(win):
    show(win, "```python {#_aaaa1111}\nx = 1\n```\n")
    js(win, "(() => { const ed = pyreportEditor; const json = ed.getJSON().content[0];"
            " ed.chain().focus('end').insertContent(json).run(); })()")
    wait_until(lambda: [b["type"] for b in win.ctl.document.doc["content"]].count("codeBlock") == 2)
    ids = [b["attrs"]["id"] for b in win.ctl.document.doc["content"] if b["type"] == "codeBlock"]
    assert ids[0] == "_aaaa1111" and ids[1] != ids[0] and ids[1].startswith("_")
