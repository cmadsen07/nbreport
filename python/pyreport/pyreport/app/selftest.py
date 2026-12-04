"""Installation self-test (SPEC §13, M9).

``PyReport --self-test [--report FILE] [--python EXE]`` (or Help ▸ Run self-test)
checks that this installation works on this computer, offline: the packages,
the document format, the editor page in QtWebEngine, code in the user's own
Python, the DOCX export, sheet figures, pictures and the trust store.  Word
and Excel are reported but optional.

Code blocks run in the user's own Python, which a portable build does not
contain.  The kernel check uses ``--python``, else the Python chosen in the
settings, else the first interpreter found on this computer; with none it
is reported as skipped (not failed), since choosing one is part of setup.
"""

from __future__ import annotations

import os
import platform
import queue
import sys
import tempfile
import time
import traceback
from typing import Callable, List, Optional, Tuple

SKIP = "SKIP"


class _Report:
    def __init__(self) -> None:
        self.lines: List[str] = []
        self.ok = True

    def check(self, name: str, fn: Callable[[], Optional[str]]) -> None:
        t0 = time.perf_counter()
        try:
            detail = fn() or ""
            tag = "SKIP" if detail.startswith(SKIP) else "PASS"
            detail = detail[len(SKIP):].lstrip(": ") if tag == "SKIP" else detail
            self.lines.append("%s  %-22s %s (%.2f s)" % (tag, name, detail, time.perf_counter() - t0))
        except Exception as exc:
            self.ok = False
            self.lines.append("FAIL  %-22s %s: %s" % (name, type(exc).__name__, exc))
            self.lines.extend("      " + line for line in traceback.format_exc().splitlines()[-6:])

    def text(self) -> str:
        return "\n".join(self.lines)


SAMPLE = """---
title: Self-test
docno: ST-1
revision: A
---

# Introduction {#sec:intro}

Text with **bold**, *italic*, `code`, $x^2$ and a reference to @tbl:t.

::: table {#tbl:t}
| Parameter | Value |
| --- | --: |
| Gain | 19.6 dB |

A table.
:::

$$ E = mc^2 $$ {#eq:e}

```python {#code:a}
x = 6 * 7
x
```
"""


def _wait(predicate: Callable[[], bool], timeout: float) -> bool:
    from PySide6.QtWidgets import QApplication

    end = time.monotonic() + timeout
    while time.monotonic() < end:
        QApplication.processEvents()
        if predicate():
            return True
        time.sleep(0.02)
    return predicate()


def find_python(explicit: Optional[str] = None) -> Optional[str]:
    """The Python the kernel check uses: explicit, the settings', a discovered one, else this one (not frozen)."""
    if explicit:
        return explicit
    try:
        from pyreport.app.settings import AppSettings

        configured = AppSettings().get("python_executable")
        if configured and os.path.isfile(configured):
            return configured
    except Exception:
        pass
    if not getattr(sys, "frozen", False):
        return sys.executable
    from pyshared.runtime.environment import discover_interpreters

    found = discover_interpreters("PyReport")
    return found[0]["path"] if found else None


def run_self_test(python: Optional[str] = None, timeout: float = 90.0) -> Tuple[bool, str]:
    from pyreport import __version__

    rep = _Report()
    rep.lines.append("PyReport %s self-test on %s, %s, Python %s%s" % (
        __version__, platform.platform(), platform.machine(), platform.python_version(),
        " (portable build)" if getattr(sys, "frozen", False) else ""))
    tmp = tempfile.mkdtemp(prefix="pyreport-selftest-")

    def packages():
        out = []
        for name, mod in (("PySide6", "PySide6"), ("QtWebEngine", "PySide6.QtWebEngineWidgets"),
                          ("python-docx", "docx"), ("lxml", "lxml"), ("openpyxl", "openpyxl"),
                          ("markdown-it-py", "markdown_it"), ("PyYAML", "yaml"), ("latex2mathml", "latex2mathml"),
                          ("citeproc-py", "citeproc")):
            m = __import__(mod, fromlist=["_"])
            out.append("%s %s" % (name, getattr(m, "__version__", "") or "ok"))
        return ", ".join(out)

    def document_format():
        from pyreport.model import schema as S
        from pyreport.model.document import ReportDocument
        from pyreport.model.markdown_in import parse
        from pyreport.model.markdown_out import to_markdown
        from pyreport.persistence.bundle import load_bundle, new_bundle, save_bundle
        from pyreport.pictures import blank_png

        b = new_bundle()
        b.document, warnings = ReportDocument.from_markdown(SAMPLE, b.document.id)
        assert not warnings, warnings
        doc = b.document.doc
        assert S.normalize(parse(to_markdown(b.document.meta, doc)).doc) == S.normalize(doc), "Markdown round trip changed the document"
        aid = b.assets.add(blank_png(40, 30), "p.png", "image/png", "picture")
        path = os.path.join(tmp, "t.pyreport")
        save_bundle(b, path)
        b2, warnings = load_bundle(path)
        assert not warnings, warnings
        assert S.normalize(b2.document.doc) == S.normalize(doc) and aid in b2.assets
        return "Markdown round trip, save and load ok"

    def editor_page():
        from PySide6.QtWidgets import QApplication

        if not isinstance(QApplication.instance(), QApplication):
            return SKIP + ": no GUI application"
        from pyreport.app.controller import DocumentController
        from pyreport.gui.editor_view import EditorView

        ctl = DocumentController()
        ctl.set_markdown(SAMPLE)
        view = EditorView(lambda aid: None)
        view.resize(800, 600)
        loaded = []
        view.loaded.connect(lambda: loaded.append(1))
        view.set_document(ctl.editor_doc())
        try:
            if not _wait(lambda: bool(loaded), 60):
                raise RuntimeError("the editor page did not load within 60 s (%s)" % "; ".join(view.errors))
            got = []
            view.fetch(got.append)
            if not _wait(lambda: bool(got), 15):
                raise RuntimeError("the editor did not answer")
            if view.errors:
                raise RuntimeError("editor errors: %s" % "; ".join(view.errors))
            blocks = len(got[0].get("content") or [])
            return "TipTap editor loaded offline, %d blocks" % blocks
        finally:
            from PySide6.QtCore import QEvent

            view.close()
            view.deleteLater()  # destroyed now, before the application: QtWebEngine crashes otherwise
            QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            QApplication.processEvents()

    def python_kernel():
        exe = find_python(python)
        if not exe:
            return SKIP + ": no Python found on this computer (choose one with Kernel ▸ Choose Python…)"
        from pyreport.kernel import protocol as P
        from pyreport.kernel.client import KERNEL_SPEC
        from pyshared.runtime.environment import PythonEnvironment, probe
        from pyshared.runtime.process import WorkerProcess

        info = probe(exe, spec=KERNEL_SPEC)
        if not info.ok:
            raise RuntimeError("%s cannot run code blocks: %s" % (exe, info.error))
        inbox: "queue.Queue" = queue.Queue()
        env = PythonEnvironment(exe, "global", KERNEL_SPEC)
        proc = WorkerProcess(env.worker_command(), "session", lambda p, h, b: inbox.put(h), lambda p, c, t: inbox.put(None))
        proc.start()
        try:
            proc.wait_ready(timeout)
            proc.send({"type": P.RUN, "exec_id": "st", "block_id": "code:st",
                       "code": "import sys\nprint('stdout ok')\n6 * 7"})
            seen, end = [], time.monotonic() + timeout
            while time.monotonic() < end:
                try:
                    h = inbox.get(timeout=0.2)
                except queue.Empty:
                    continue
                if h is None:
                    raise RuntimeError("the kernel exited")
                seen.append(h)
                if h.get("type") == P.RUN_DONE:
                    break
            else:
                raise RuntimeError("the code did not finish within %.0f s" % timeout)
            assert seen[-1].get("status") == "ok", seen[-1]
            assert any(h.get("type") == P.OUTPUT and h["item"].get("text") == "42" for h in seen), seen
            return "Python %s at %s" % (info.version, exe)
        finally:
            proc.shutdown()

    def docx_export():
        import zipfile

        from pyreport.export.docx_writer import export_docx
        from pyreport.export.sample_template import build_sample_template
        from pyreport.model.document import ReportDocument
        from pyreport.persistence.bundle import new_bundle

        prof = build_sample_template(os.path.join(tmp, "t.dotx"))
        b = new_bundle()
        b.document, _ = ReportDocument.from_markdown(SAMPLE, b.document.id)
        out = os.path.join(tmp, "t.docx")
        log = export_docx(b, prof, out)
        if log.errors:
            raise RuntimeError("; ".join(log.errors))
        xml = zipfile.ZipFile(out).read("word/document.xml").decode("utf-8")
        from pyreport.export.docx_writer import _mml2omml

        assert "SEQ Table" in xml, "captions missing"
        if _mml2omml() is None:   # Office's MML2OMML.XSL is not here: equations are written as text
            return "DOCX with template and captions ok; equations as text (Office's MML2OMML.XSL not found)"
        assert "oMath" in xml, "equations missing"
        return "DOCX with template, captions and equations ok"

    def sheet_figures():
        import io

        import openpyxl

        from pyreport import sheets as SH

        wb = openpyxl.Workbook()
        ws = wb.active
        ws["A1"], ws["B1"] = "Gain", 19.634
        ws["B1"].number_format = '0.0" dB"'
        buf = io.BytesIO()
        wb.save(buf)
        book = SH.load_book(buf.getvalue(), "xlsx")
        assert book.sheet().cells[(0, 1)].text == "19.6 dB"
        assert "19.6 dB" in SH.render_html(book, "A1:B1")["html"]
        png = SH.render_png(book.sheet(), (0, 0, 0, 1))
        assert png[:4] == b"\x89PNG"
        return "xlsx read and rendered"

    def pictures():
        from pyreport import pictures as P

        layer = P.normalize_layer({"shapes": [{"type": "arrow", "points": [[2, 2], [30, 20]], "color": "#ff0000"}]})
        out = P.composite(P.blank_png(40, 30), layer)
        assert out[:4] == b"\x89PNG"
        return "annotation drawn"

    def office():
        from pyreport.export.excel_charts import excel_available
        from pyreport.export.word_pdf import word_available

        word, excel = word_available(), excel_available()
        text = "Word %s (PDF export), Excel %s (Excel charts)" % (
            "found" if word else "not found", "found" if excel else "not found")
        return text if word and excel else SKIP + ": " + text + "; both are optional"

    def trust_store():
        from pyshared.security.trust import TrustStore

        from pyreport.app.paths import user_data_dir
        from pyreport.model.document import ReportDocument

        doc, _ = ReportDocument.from_markdown(SAMPLE)
        store = TrustStore(os.path.join(tmp, "trust.json"), id_key="document_id")
        store.trust(doc)
        assert TrustStore(os.path.join(tmp, "trust.json"), id_key="document_id").is_trusted(doc)
        return "user data in %s" % user_data_dir()

    rep.check("packages", packages)
    rep.check("document format", document_format)
    rep.check("editor page", editor_page)
    rep.check("python kernel", python_kernel)
    rep.check("docx export", docx_export)
    rep.check("sheet figures", sheet_figures)
    rep.check("pictures", pictures)
    rep.check("word and excel", office)
    rep.check("trust store", trust_store)
    rep.lines.append("RESULT: %s" % ("OK" if rep.ok else "FAILED"))
    import shutil

    shutil.rmtree(tmp, ignore_errors=True)
    return rep.ok, rep.text()


def main(argv: List[str]) -> int:
    def arg(name: str) -> Optional[str]:
        if name in argv:
            i = argv.index(name)
            return argv[i + 1] if i + 1 < len(argv) else None
        return None

    report_path, python = arg("--report"), arg("--python")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-background-networking --disable-component-update")
    from pyreport.gui.editor_view import register_schemes

    register_schemes()
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication(sys.argv[:1])
    ok, text = run_self_test(python)
    app.processEvents()
    if report_path:
        with open(report_path, "w", encoding="utf-8") as fh:
            fh.write(text + "\n")
    if sys.stdout is not None:
        try:
            print(text)
        except Exception:
            pass
    return 0 if ok else 1
