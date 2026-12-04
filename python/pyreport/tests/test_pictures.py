"""Annotations, sketches and picture grids."""

import io
import os
import zipfile

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QDialog, QMessageBox

from pyreport import pictures as P
from pyreport.model.markdown_in import parse
from pyreport.model.structure import structure


def png(w, h, color="#ff0000"):
    return P.blank_png(w, h, color)


def pixel(data, x, y):
    img = P.load_image(data)
    return img.pixelColor(x, y).name()


# ----------------------------------------------------------------- model and compositing

def test_layer_validation():
    with pytest.raises(P.LayerError):
        P.normalize_layer({"shapes": [{"type": "laser", "points": [[1, 2]]}]})
    with pytest.raises(P.LayerError):
        P.normalize_layer({"shapes": [{"type": "rect", "points": [[1, "x"]]}]})
    with pytest.raises(P.LayerError):
        P.normalize_layer({"shapes": [{"type": "rect", "points": [[1, 2], [3, 4]], "color": "red"}]})
    layer = P.normalize_layer({"crop": [1, 2, 3, 4], "shapes": [{"type": "text", "points": [[1, 2]], "text": "x" * 5000}]})
    assert len(layer["shapes"][0]["text"]) == 2000 and layer["crop"] == [1, 2, 3, 4]
    assert P.is_empty(P.empty_layer()) and not P.is_empty(layer)
    assert P.next_marker({"shapes": [{"type": "marker", "n": 4, "points": [[0, 0]]}]}) == 5


def test_composite_crop_blur_and_original_untouched(tmp_path):
    # fine detail (1-pixel stripes) is what a redaction blur must wash out
    from PySide6.QtGui import QColor, QPainter

    img = P.load_image(png(200, 100, "#ffffff"))
    p = QPainter(img)
    for x in range(0, 200, 2):
        p.fillRect(x, 0, 1, 100, QColor("#000000"))
    p.end()
    base = P.image_png(img)
    blurred = P.composite(base, P.normalize_layer({"shapes": [{"type": "blur", "points": [[50, 0], [150, 100]]}]}))
    assert pixel(blurred, 10, 50) == pixel(base, 10, 50) and pixel(blurred, 190, 50) == pixel(base, 190, 50)
    inside = {pixel(blurred, x, 50) for x in range(60, 140)}
    assert not inside & {"#000000", "#ffffff"}  # only greys remain inside the blurred box
    cropped = P.composite(base, P.normalize_layer({"crop": [10, 20, 50, 30], "shapes": []}))
    img = P.load_image(cropped)
    assert (img.width(), img.height()) == (50, 30)
    assert P.composite(base, P.empty_layer()) is base


def test_compositor_caches_by_layer():
    from pyreport.persistence.bundle import new_bundle

    b = new_bundle()
    aid = b.assets.add(png(40, 30), "p.png", "image/png", "picture")
    c = P.Compositor()
    assert c.picture(b, aid)[0] == b.assets.get(aid).data and c.version(b, aid) == ""
    b.annotations[aid] = P.normalize_layer({"crop": [0, 0, 20, 10], "shapes": []})
    data, mime = c.picture(b, aid)
    assert mime == "image/png" and P.load_image(data).width() == 20 and c.version(b, aid)
    assert c.picture(b, aid)[0] is data  # cached


def test_subfigure_numbers():
    s = structure(parse("::: grid {#fig:pcb cols=2}\n![Top](asset:ab12cd34)\n![Bottom](asset:ab12cd35)\n\nBoards.\n:::\n\n"
                        "See @fig:pcb.b.\n").doc)
    assert s["numbering"]["fig:pcb.a"] == "Figure 1a" and s["numbers"]["fig:pcb.b"] == "1b"
    assert [l["id"] for l in s["labels"]] == ["fig:pcb", "fig:pcb.a", "fig:pcb.b"]
    assert s["problems"] == []


# ----------------------------------------------------------------- the canvas

@pytest.fixture
def qapp():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def test_canvas_drawing_with_the_mouse(qapp):
    from PySide6.QtTest import QTest

    from pyreport.gui.annotate_dialog import AnnotateDialog

    dlg = AnnotateDialog(png(400, 300, "#ffffff"), None)
    dlg.resize(900, 700)
    dlg.show()
    c = dlg.canvas
    qapp.processEvents()
    s, ox, oy = c._fit()
    at = lambda x, y: QPoint(int(ox + x * s), int(oy + y * s))
    # an arrow (the default tool)
    QTest.mousePress(c, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, at(20, 20))
    QTest.mouseMove(c, at(100, 80))
    QTest.mouseRelease(c, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, at(150, 120))
    assert [sh["type"] for sh in c.layer["shapes"]] == ["arrow"]
    a = c.layer["shapes"][0]["points"]
    assert abs(a[0][0] - 20) < 2 and abs(a[1][0] - 150) < 2
    # a click without dragging adds nothing
    QTest.mouseClick(c, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, at(300, 200))
    assert len(c.layer["shapes"]) == 1
    # crop
    dlg._tool("crop")
    QTest.mousePress(c, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, at(10, 10))
    QTest.mouseMove(c, at(100, 100))
    QTest.mouseRelease(c, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, at(210, 160))
    assert c.layer["crop"] and abs(c.layer["crop"][2] - 200) < 2
    # select and delete the arrow, then undo
    dlg._tool("select")
    QTest.mouseClick(c, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, at(85, 70))
    assert c.selected == 0
    QTest.keyClick(c, Qt.Key.Key_Delete)
    assert c.layer["shapes"] == []
    c.undo()
    assert len(c.layer["shapes"]) == 1
    # text through the (replaced) question
    c.ask_text = lambda current: ("Probe", True)
    dlg._tool("text")
    QTest.mouseClick(c, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, at(50, 200))
    assert c.layer["shapes"][-1]["type"] == "text" and c.layer["shapes"][-1]["text"] == "Probe"
    dlg._accept()
    assert dlg.result_layer["crop"] and len(dlg.result_layer["shapes"]) == 2
    dlg.close()


# ----------------------------------------------------------------- in the window

pytest.importorskip("PySide6.QtWebEngineWidgets")

from pyreport.app.controller import DocumentController, recovery_manager  # noqa: E402
from pyreport.app.settings import AppSettings  # noqa: E402
from pyreport.gui.main_window import MainWindow  # noqa: E402

from test_gui import app, js, wait_until  # noqa: E402


@pytest.fixture
def win(tmp_path, monkeypatch):
    app()
    w = MainWindow(AppSettings(str(tmp_path / "s.json")), recovery_manager(str(tmp_path / "rec")), check_recovery=False)
    w.show()
    wait_until(lambda: w.editor.is_ready)
    yield w
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Discard)
    w.close()


def blocks(win):
    return win.ctl.document.doc.get("content") or []


def test_annotating_a_figure(win, monkeypatch):
    win.insert_picture(png(300, 200, "#00ff00"), "shot.png", "image/png")
    wait_until(lambda: any(b["type"] == "figure" for b in blocks(win)))
    aid = next(b for b in blocks(win) if b["type"] == "figure")["attrs"]["src"][6:]
    shown = []

    def fake(dlg):
        shown.append(dlg)
        dlg.canvas.add_shape({"type": "rect", "points": [[10, 10], [100, 80]], "color": "#2563eb", "width": 4})
        dlg.canvas.layer["crop"] = [0, 0, 150, 100]
        dlg._accept()
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(win, "_exec_dialog", fake)
    # double-clicking the picture opens the annotation editor
    js(win, "document.querySelector('.pr-figure-body').dispatchEvent(new MouseEvent('dblclick', {bubbles: true}))")
    wait_until(lambda: aid in win.ctl.bundle.annotations)
    assert len(shown) == 1 and not shown[0].sketch
    assert win.ctl.bundle.annotations[aid]["shapes"][0]["type"] == "rect" and win.ctl.dirty
    # the editor reloads the picture and shows it cropped
    wait_until(lambda: "?v=" in js(win, "document.querySelector('.pr-figure img').src"))
    width = js(win, "new Promise(r => { const i = document.querySelector('.pr-figure img');"
                    " const done = () => r(i.naturalWidth); if (i.complete && i.naturalWidth) done(); else i.onload = done; })")
    assert width == 150


def test_inserting_a_sketch(win, monkeypatch):
    def fake(dlg):
        assert dlg.sketch
        dlg.canvas.add_shape({"type": "pen", "points": [[10, 10], [50, 40], [90, 20]], "color": "#111827", "width": 3})
        dlg._accept()
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(win, "_exec_dialog", fake)
    win.pictures.insert_sketch()
    wait_until(lambda: any(b["type"] == "figure" for b in blocks(win)))
    aid = next(b for b in blocks(win) if b["type"] == "figure")["attrs"]["src"][6:]
    assert win.ctl.bundle.assets.get(aid).kind == "sketch"
    assert win.ctl.bundle.annotations[aid]["shapes"][0]["type"] == "pen"


def test_inserting_and_editing_a_grid(win, monkeypatch, tmp_path):
    files = []
    for k, color in enumerate(("#ff0000", "#0000ff")):
        path = tmp_path / ("p%d.png" % k)
        path.write_bytes(png(60, 40, color))
        files.append(str(path))

    def fake_insert(dlg):
        dlg.add_files(files)
        dlg.list.setCurrentRow(0)
        dlg.caption.setText("Red side")
        dlg.caption.textEdited.emit("Red side")
        dlg.cols.setValue(2)
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(win, "_exec_dialog", fake_insert)
    win.pictures.insert_grid()
    wait_until(lambda: any(b["type"] == "gridFigure" for b in blocks(win)))
    grid = next(b for b in blocks(win) if b["type"] == "gridFigure")
    assert [im["caption"] for im in grid["attrs"]["images"]] == ["Red side", "p1"] and grid["attrs"]["cols"] == 2
    assert js(win, "document.querySelectorAll('.pr-grid img').length") == 2

    def fake_edit(dlg):
        dlg.list.setCurrentRow(1)
        dlg._move(-1)
        dlg.cols.setValue(1)
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(win, "_exec_dialog", fake_edit)
    js(win, "document.querySelector('.pr-gridFigure .pr-figure-body').dispatchEvent(new MouseEvent('dblclick', {bubbles: true}))")
    wait_until(lambda: next(b for b in blocks(win) if b["type"] == "gridFigure")["attrs"]["cols"] == 1)
    grid = next(b for b in blocks(win) if b["type"] == "gridFigure")
    assert [im["caption"] for im in grid["attrs"]["images"]] == ["p1", "Red side"]


def test_export_uses_the_annotated_picture(tmp_path):
    pytest.importorskip("docx")
    from pyreport.export.docx_writer import export_docx
    from pyreport.export.sample_template import build_sample_template
    from pyreport.model.document import ReportDocument
    from pyreport.persistence.bundle import new_bundle

    prof = build_sample_template(str(tmp_path / "t.dotx"))
    b = new_bundle()
    aid = b.assets.add(png(300, 200), "p.png", "image/png", "picture")
    b.annotations[aid] = P.normalize_layer({"crop": [0, 0, 120, 80], "shapes": [
        {"type": "arrow", "points": [[10, 10], [100, 70]]}]})
    md = ("---\ntitle: T\ndocno: D\n---\n\n::: grid {#fig:g}\n![A](asset:%s)\n![B](asset:%s)\n\nGrid.\n:::\n\n"
          "::: figure {#fig:one}\n![](asset:%s)\n\nOne.\n:::\n\nSee @fig:g.b and @fig:one.\n" % (aid, aid, aid))
    b.document, _ = ReportDocument.from_markdown(md, b.document.id)
    out = str(tmp_path / "r.docx")
    log = export_docx(b, prof, out)
    assert log.errors == []
    z = zipfile.ZipFile(out)
    media = [n for n in z.namelist() if n.startswith("word/media/")]
    assert media
    sizes = {(P.load_image(z.read(n)).width(), P.load_image(z.read(n)).height()) for n in media}
    assert sizes == {(120, 80)}  # every placement shows the cropped, annotated picture
    xml = z.read("word/document.xml").decode("utf-8")
    assert "(b) B" in xml
    import re

    assert re.search(r"REF _Ref\d+ \\h </w:instrText>.*?<w:t[^>]*>Figure 1</w:t>.*?<w:t[^>]*>b</w:t>", xml, re.S)
