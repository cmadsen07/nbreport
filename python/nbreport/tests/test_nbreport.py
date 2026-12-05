"""nbreport proof of concept: notebook -> Word, notebook helpers, annotation, packing."""

import base64
import json
import os
import zipfile

import pytest

from nbreport import MEASUREMENT_MIME, SHEET_MIME, files, measurement_table, sheet
from nbreport.convert import cell_options, convert, html_table
from nbreport.export import export
from pyreport.pictures import blank_png

import sheetgen


def nb_file(folder, cells):
    nb = {"cells": cells, "metadata": {}, "nbformat": 4, "nbformat_minor": 5}
    path = os.path.join(str(folder), "report.ipynb")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(nb, fh)
    return path


def md(text, **extra):
    return {"cell_type": "markdown", "metadata": {}, "source": text, **extra}


def code(text, outputs=(), count=1):
    return {"cell_type": "code", "metadata": {}, "source": text, "outputs": list(outputs), "execution_count": count}


def png_output(png):
    return {"output_type": "display_data", "metadata": {}, "data": {"image/png": base64.b64encode(png).decode(),
                                                                     "text/plain": "<Figure>"}}


def result(bundle):
    return {"output_type": "execute_result", "execution_count": 1, "metadata": {}, "data": bundle}


# ----------------------------------------------------------------- converting

def test_options_and_html_tables():
    opts, rest = cell_options('#| label: fig:gain\n#| caption: "Gain."\n#| show: code+output\nx = 1\n#| not an option')
    assert opts == {"label": "fig:gain", "caption": "Gain.", "show": "code+output"} and rest.startswith("x = 1")
    import pandas as pd

    df = pd.DataFrame({"a": [1, 2], "b": ["x", "y"]}, index=["r1", "r2"])
    t = html_table(df.to_html())
    assert t["columns"] == ["a", "b"] and t["index"] == ["r1", "r2"] and t["rows"] == [["1", "x"], ["2", "y"]]


def test_notebook_becomes_a_report(tmp_path):
    os.makedirs(tmp_path / "images")
    (tmp_path / "images" / "setup.png").write_bytes(blank_png(200, 100))
    path = nb_file(tmp_path, [
        {"cell_type": "raw", "metadata": {}, "source": "---\ntitle: Amp test\ndocno: TR-9\n---"},
        md("# Intro {#sec:intro}\n\nSee @fig:setup and @fig:gain.\n\n![The setup.](images/setup.png){#fig:setup width=50%}"),
        code("#| export: false\nimport numpy"),
        code("import math"),                                   # no output: not exported
        code("#| label: fig:gain\n#| caption: Gain.\nplot()", [png_output(blank_png(120, 80))]),
        code("print('hello')\n6 * 7", [{"output_type": "stream", "name": "stdout", "text": "hello\n"},
                                       result({"text/plain": "42"})]),
        md("Pasted:\n\n![A probe.](attachment:image.png)",
           attachments={"image.png": {"image/png": base64.b64encode(blank_png(50, 50)).decode()}}),
    ])
    conv = convert(path)
    assert not conv.warnings, conv.warnings
    doc = conv.bundle.document
    assert doc.meta == {"title": "Amp test", "docno": "TR-9"}
    types = [b["type"] for b in doc.doc["content"]]
    assert types.count("figure") == 2 and types.count("codeBlock") == 2
    assert "import" not in conv.markdown                    # setup cells are left out
    assert conv.bundle.outputs["fig:gain"].data["items"][0]["type"] == "image"
    assert len(conv.bundle.assets.ids()) == 2
    assert "{#fig:setup}" in conv.markdown and "width=50%" in conv.markdown


def test_missing_picture_and_bad_label_warn(tmp_path):
    path = nb_file(tmp_path, [md("![x](images/nope.png)"), code("#| label: gain\n1", [result({"text/plain": "1"})])])
    conv = convert(path)
    assert any("nope.png" in w for w in conv.warnings) and any("not a label" in w for w in conv.warnings)


# ----------------------------------------------------------------- notebook helpers

def test_measurement_table_helper_and_export(tmp_path):
    import pandas as pd

    df = pd.DataFrame({"Parameter": ["Gain", "NF"], "Unit": ["dB", "dB"], "Min": [18, None], "Max": [22, 3],
                       "Measured": [19.6, 3.4]})
    t = measurement_table(df, tested_by="A. Tester")
    assert t.verdicts == ["pass", "fail"] and t.verdict == "FAIL"
    mime = t._repr_mimebundle_()
    assert "nbr-pass" in mime["text/html"] and "nbr-fail" in mime["text/html"]
    assert mime[MEASUREMENT_MIME]["roles"] == ["label", "unit", "min", "max", "measured", "result"]
    path = nb_file(tmp_path, [code("#| label: tbl:m\n#| caption: Limits.\nmeasurement_table(df)",
                                   [result({k: v for k, v in mime.items()})])])
    conv = convert(path)
    mt = next(b for b in conv.bundle.document.doc["content"] if b["type"] == "measurementTable")
    assert mt["attrs"]["id"] == "tbl:m" and mt["attrs"]["extra"]["tested_by"] == "A. Tester"
    written, log = export(path)
    xml = zipfile.ZipFile(written[0]).read("word/document.xml").decode("utf-8")
    assert "PASS" in xml and "FAIL" in xml and "1 of 2 pass, 1 fail" in xml and "Limits." in xml


def test_sheet_helper_and_export(tmp_path, monkeypatch):
    os.makedirs(tmp_path / "data")
    (tmp_path / "data" / "lab.xlsx").write_bytes(sheetgen.xlsx_bytes(chart=False, formula=False))
    monkeypatch.chdir(tmp_path)                             # the notebook's folder, as in VS Code
    s = sheet("data/lab.xlsx", "Results!A1:C3")
    mime = s._repr_mimebundle_()
    assert "19.63" in mime["text/html"] and mime[SHEET_MIME] == {"path": "data/lab.xlsx", "range": "Results!A1:C3",
                                                                  "chart": None, "as": "table"}
    bad = sheet("data/none.xlsx")._repr_mimebundle_()
    assert "No such file" in bad["text/html"] or "cannot" in bad["text/html"].lower()
    path = nb_file(tmp_path, [code("#| label: tbl:lab\n#| caption: Lab.\nsheet(...)", [result(mime)])])
    written, log = export(path)
    xml = zipfile.ZipFile(written[0]).read("word/document.xml").decode("utf-8")
    assert "19.63" in xml and 'w:fill="1F4E79"' in xml and "Lab." in xml
    with pytest.raises(ValueError):
        sheet("data/lab.xlsx", as_="chart")


# ----------------------------------------------------------------- annotation, sketches, pasted pictures

def test_annotate_keeps_the_original(tmp_path):
    pic = tmp_path / "images" / "setup.png"
    os.makedirs(pic.parent)
    original = blank_png(200, 120, "#ffffff")
    pic.write_bytes(original)

    def draw(dlg):
        dlg.result_layer = {"shapes": [{"type": "rect", "points": [[10, 10], [80, 60]], "color": "#ff0000", "width": 4}]}
        return 1  # Accepted

    assert files.annotate(str(pic), exec_dialog=draw)
    orig_path, layer_path = files.annotation_paths(str(pic))
    assert open(orig_path, "rb").read() == original and os.path.isfile(layer_path)
    assert pic.read_bytes() != original                      # the notebook shows the annotated picture
    # annotating again starts from the original and the stored shapes; clearing restores the original
    seen = {}

    def clear(dlg):
        seen["shapes"] = len(dlg.canvas.layer["shapes"])
        dlg.result_layer = {"shapes": []}
        return 1

    assert files.annotate(str(pic), exec_dialog=clear)
    assert seen["shapes"] == 1 and pic.read_bytes() == original and not os.path.exists(orig_path)


def test_sketch(tmp_path):
    def draw(dlg):
        dlg.result_layer = {"shapes": [{"type": "line", "points": [[0, 0], [100, 50]], "color": "#000000", "width": 3}]}
        return 1

    target = str(tmp_path / "images" / "block")
    assert files.new_sketch(target, exec_dialog=draw)
    assert os.path.isfile(target + ".png") and files._is_sketch(target + ".png")
    with pytest.raises(files.FilesError):
        files.new_sketch(target, exec_dialog=draw)


def test_extract_pasted_pictures(tmp_path):
    png = blank_png(30, 20)
    path = nb_file(tmp_path, [md("![a](attachment:image.png) and ![b](attachment:image-1.png)", attachments={
        "image.png": {"image/png": base64.b64encode(png).decode()},
        "image-1.png": {"image/png": base64.b64encode(png).decode()}})])
    written = files.extract_attachments(path)
    assert written == ["images/report-1.png", "images/report-2.png"]
    nb = json.load(open(path, encoding="utf-8"))
    assert "attachments" not in nb["cells"][0] and "images/report-1.png" in "".join(nb["cells"][0]["source"])
    assert (tmp_path / "images" / "report-2.png").read_bytes() == png


# ----------------------------------------------------------------- report folders

def test_new_pack_and_unpack(tmp_path):
    nb_path = files.new_report(str(tmp_path / "amp-test"))
    folder = os.path.dirname(nb_path)
    nb = json.load(open(nb_path, encoding="utf-8"))
    assert nb["cells"][0]["cell_type"] == "raw" and 'title: "Amp test"' in "".join(nb["cells"][0]["source"])
    tasks = json.load(open(os.path.join(folder, ".vscode", "tasks.json"), encoding="utf-8"))
    assert {t["label"] for t in tasks["tasks"]} >= {"Annotate picture", "Export report (Word)", "Pack report into one file"}
    os.makedirs(os.path.join(folder, ".ipynb_checkpoints"))
    open(os.path.join(folder, "data", "run.csv"), "w").write("f,g\n1,2\n")
    packed = files.pack(folder)
    assert packed.endswith("amp-test.nbz")
    names = zipfile.ZipFile(packed).namelist()
    assert "amp-test/report.ipynb" in names and "amp-test/data/run.csv" in names
    assert not any(".ipynb_checkpoints" in n for n in names)
    with pytest.raises(files.FilesError):
        files.unpack(packed)                                 # the folder is still there
    restored = files.unpack(packed, str(tmp_path / "elsewhere"))
    assert open(os.path.join(restored, "data", "run.csv")).read() == "f,g\n1,2\n"
    with pytest.raises(files.FilesError):
        files.new_report(folder)


def test_unpack_refuses_unsafe_paths(tmp_path):
    bad = tmp_path / "bad.nbz"
    with zipfile.ZipFile(bad, "w") as zf:
        zf.writestr("r/report.ipynb", "{}")
        zf.writestr("r/../../evil.txt", "x")
    with pytest.raises(files.FilesError):
        files.unpack(str(bad), str(tmp_path / "out"))
    assert not (tmp_path / "evil.txt").exists()


# ----------------------------------------------------------------- the whole way, as in VS Code

def test_template_report_runs_and_exports(tmp_path):
    nbformat = pytest.importorskip("nbformat")
    nbclient = pytest.importorskip("nbclient")
    nb_path = files.new_report(str(tmp_path / "amp"))
    folder = os.path.dirname(nb_path)
    open(os.path.join(folder, "images", "setup.png"), "wb").write(blank_png(300, 200, "#88aadd"))
    nb = nbformat.read(nb_path, as_version=4)
    nbclient.NotebookClient(nb, timeout=300, kernel_name="python3", resources={"metadata": {"path": folder}}).execute()
    nbformat.write(nb, nb_path)
    written, log = export(nb_path)
    assert written == [os.path.join(folder, "report.docx")]
    assert not [line for line in log if line.startswith("error")], log
    xml = zipfile.ZipFile(written[0]).read("word/document.xml").decode("utf-8")
    for text in ("SEQ Figure", "SEQ Table", "REF _Ref", "Measured gain versus frequency.", "PASS", "TR-0000"):
        assert text in xml, text


def test_cli(tmp_path, capsys):
    from nbreport.__main__ import main

    assert main(["new", str(tmp_path / "r")]) == 0
    assert main(["pack", str(tmp_path / "r")]) == 0
    assert main(["export", str(tmp_path / "nope.ipynb")]) == 1
    assert "nbreport:" in capsys.readouterr().err


# ----------------------------------------------------------------- pictures and data from the notebook

def _clipboard(png):
    from nbreport.inputs import _qt_app
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication

    _qt_app()
    QApplication.clipboard().setImage(QImage.fromData(png))


def test_picture_from_clipboard_file_and_replace(tmp_path, monkeypatch):
    from nbreport import picture

    monkeypatch.chdir(tmp_path)
    _clipboard(blank_png(120, 80, "#336699"))
    pic = picture("setup", width=300)
    assert pic.path.replace(os.sep, "/") == "images/setup.png" and os.path.isfile(pic.path)
    bundle, meta = pic._repr_mimebundle_()
    assert bundle["image/png"] and meta == {"image/png": {"width": 300}}
    # later runs show the saved file even when the clipboard changes
    first = open(pic.path, "rb").read()
    _clipboard(blank_png(60, 60, "#ff0000"))
    assert open(picture("setup").path, "rb").read() == first
    # replace takes the clipboard again and drops old annotations
    open("images/setup.annot.json", "w").write("{}")
    open("images/setup.orig.png", "wb").write(first)
    picture("setup", replace=True)
    assert open("images/setup.png", "rb").read() != first and not os.path.exists("images/setup.annot.json")
    # a picture file instead of the clipboard
    src = tmp_path / "photo.jpg"
    src.write_bytes(b"\xff\xd8\xff\xe0 not really a jpeg")
    assert picture("bench", source=str(src)).path.replace(os.sep, "/") == "images/bench.jpg"
    with pytest.raises(Exception):
        picture("x", source=str(tmp_path / "data.csv"))


def test_picture_without_clipboard_says_what_to_do(tmp_path, monkeypatch):
    from nbreport import inputs

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(inputs, "clipboard_png", lambda: None)
    with pytest.raises(inputs.InputError, match=r"Win\+Shift\+S"):
        inputs.picture("setup")


def test_annotate_from_the_notebook(tmp_path, monkeypatch):
    from nbreport import inputs

    monkeypatch.chdir(tmp_path)
    os.makedirs("images")
    open("images/setup.png", "wb").write(blank_png(100, 60))

    def draw(dlg):
        dlg.result_layer = {"shapes": [{"type": "arrow", "points": [[5, 5], [60, 40]], "color": "#e11d48", "width": 4}]}
        return 1

    monkeypatch.setattr(inputs, "_exec_on_top", draw)
    pic = inputs.annotate("setup")
    assert os.path.isfile("images/setup.orig.png") and os.path.isfile("images/setup.annot.json")
    assert pic.path.replace(os.sep, "/") == "images/setup.png"
    with pytest.raises(inputs.InputError, match=r"picture\('nope'\)"):
        inputs.annotate("nope")


def test_add_data(tmp_path, monkeypatch):
    from nbreport import add_data, inputs

    downloads = tmp_path / "downloads"
    os.makedirs(downloads)
    (downloads / "run3.csv").write_text("f,g\n1,2\n")
    (downloads / "amp.s2p").write_text("# GHz S MA R 50\n")
    report = tmp_path / "report"
    os.makedirs(report)
    monkeypatch.chdir(report)
    assert add_data(str(downloads / "run3.csv")) == "data/run3.csv"
    assert (report / "data" / "run3.csv").read_text() == "f,g\n1,2\n"
    monkeypatch.setattr(inputs, "choose_files", lambda title="": [str(downloads / "run3.csv"), str(downloads / "amp.s2p")])
    added = add_data()                                       # the file dialog
    assert added == ["data/run3.csv", "data/amp.s2p"] and "Added to the report" in repr(added)
    (downloads / "run3.csv").write_text("changed\n")
    with pytest.raises(inputs.InputError, match="replace=True"):
        add_data(str(downloads / "run3.csv"))
    assert add_data(str(downloads / "run3.csv"), replace=True) == "data/run3.csv"
    os.remove(downloads / "run3.csv")                        # the original is gone: the copy is used
    assert add_data(str(downloads / "run3.csv")) == "data/run3.csv"


def test_paste_and_add_data_commands(tmp_path, capsys):
    from nbreport.__main__ import main

    folder = tmp_path / "rep"
    os.makedirs(folder)
    _clipboard(blank_png(40, 40))
    cwd = os.getcwd()
    try:
        assert main(["paste", str(folder), "probe"]) == 0
        src = tmp_path / "x.csv"
        src.write_text("a\n1\n")
        assert main(["add-data", str(folder), str(src)]) == 0
    finally:
        os.chdir(cwd)
    out = capsys.readouterr().out
    assert "images/probe.png" in out and "data/x.csv" in out
    assert (folder / "images" / "probe.png").is_file() and (folder / "data" / "x.csv").is_file()


def test_picture_cell_exports_as_a_figure(tmp_path, monkeypatch):
    from nbreport import picture

    monkeypatch.chdir(tmp_path)
    _clipboard(blank_png(200, 100))
    bundle, meta = picture("setup", width=240)._repr_mimebundle_()
    path = nb_file(tmp_path, [md("See @fig:setup."),
                              code("#| label: fig:setup\n#| caption: The setup.\npicture('setup')",
                                   [{"output_type": "display_data", "data": bundle, "metadata": meta}])])
    written, log = export(path)
    xml = zipfile.ZipFile(written[0]).read("word/document.xml").decode("utf-8")
    assert "SEQ Figure" in xml and "The setup." in xml and "REF _Ref" in xml


# ----------------------------------------------------------------- VS Code: the report folder opened on its own

def test_report_folder_names_its_python_and_tasks_show_output(tmp_path):
    import sys

    nb_path = files.new_report(str(tmp_path / "rep"))
    vs = os.path.join(os.path.dirname(nb_path), ".vscode")
    settings = json.load(open(os.path.join(vs, "settings.json"), encoding="utf-8"))
    assert settings["python.defaultInterpreterPath"] == sys.executable
    tasks = json.load(open(os.path.join(vs, "tasks.json"), encoding="utf-8"))["tasks"]
    assert all(t["command"] == "${config:python.defaultInterpreterPath}" for t in tasks)
    assert all(t["presentation"]["reveal"] == "always" for t in tasks)
    build = [t for t in tasks if t.get("group", {}).get("isDefault")]
    assert [t["label"] for t in build] == ["Export report (Word)"]


def test_vscode_command_updates_and_keeps_own_settings(tmp_path):
    folder = tmp_path / "old"
    os.makedirs(folder / ".vscode")
    (folder / ".vscode" / "settings.json").write_text(json.dumps({"editor.fontSize": 15,
                                                                  "python.defaultInterpreterPath": "C:/elsewhere"}))
    files.write_vscode(str(folder), python="C:/py/python.exe")
    settings = json.load(open(folder / ".vscode" / "settings.json", encoding="utf-8"))
    assert settings["editor.fontSize"] == 15 and settings["python.defaultInterpreterPath"] == "C:/py/python.exe"
    assert (folder / ".vscode" / "tasks.json").is_file()
    (folder / ".vscode" / "settings.json").write_text("{ // a comment\n}")
    files.write_vscode(str(folder))
    assert (folder / ".vscode" / "settings.json.bak").is_file()


def test_unpack_points_the_report_at_this_python(tmp_path):
    import sys

    from nbreport.__main__ import main

    folder = os.path.dirname(files.new_report(str(tmp_path / "rep")))
    settings_path = os.path.join(folder, ".vscode", "settings.json")
    s = json.load(open(settings_path, encoding="utf-8"))
    s["python.defaultInterpreterPath"] = "C:/another/computer/python.exe"
    json.dump(s, open(settings_path, "w", encoding="utf-8"))
    packed = files.pack(folder)
    assert main(["unpack", packed, "--dest", str(tmp_path / "there")]) == 0
    s2 = json.load(open(tmp_path / "there" / "rep" / ".vscode" / "settings.json", encoding="utf-8"))
    assert s2["python.defaultInterpreterPath"] == sys.executable


def test_export_report_from_a_cell(tmp_path, monkeypatch):
    from nbreport import export_report

    path = nb_file(tmp_path, [md("# Hello {#sec:h}\n\nText."), code("#| export: false\nexport_report()")])
    monkeypatch.chdir(tmp_path)
    done = export_report()                                  # the only notebook in the folder
    assert done.written == [os.path.join(str(tmp_path), "report.docx")] and "Wrote" in repr(done)
    assert "file:///" in done._repr_html_()
    xml = zipfile.ZipFile(done.written[0]).read("word/document.xml").decode("utf-8")
    assert "Hello" in xml and "export_report" not in xml
    (tmp_path / "other.ipynb").write_text(open(path, encoding="utf-8").read())
    with pytest.raises(RuntimeError, match="which notebook"):
        export_report()
    assert export_report("report.ipynb").written


def test_restore_js(tmp_path):
    d = tmp_path / "ext"
    (d / "sub").mkdir(parents=True)
    (d / "a.js.txt").write_text("console.log(1)\n")
    (d / "sub" / "b.js.txt").write_text("export const x = 2;\n")
    (d / "keep.txt").write_text("not js\n")
    n = files.restore_js(str(d))
    assert n == 2
    assert (d / "a.js").read_text() == "console.log(1)\n" and not (d / "a.js.txt").exists()
    assert (d / "sub" / "b.js").exists() and (d / "keep.txt").exists()
    assert files.restore_js(str(d)) == 0


def test_mail_safe_kit_has_no_blocked_types_and_carries_js_as_text(tmp_path):
    import importlib.util
    import zipfile

    spec = importlib.util.spec_from_file_location("make_kit", os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.dirname(os.path.abspath(__file__))))), "tools", "make_kit.py"))
    make_kit = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(make_kit)
    out = make_kit.build(str(tmp_path / "kit.zip"), mail_safe=True)
    names = zipfile.ZipFile(out).namelist()
    assert not [n for n in names if n.lower().endswith(make_kit.MAIL_BLOCKED)]      # nothing Gmail blocks
    js_txt = [n for n in names if n.endswith(".js.txt")]
    assert any("editor.js.txt" in n for n in js_txt) and any("extension.js.txt" in n for n in js_txt)
    assert any(n.endswith("MAIL-SAFE.md") for n in names)
    # the full kit does carry a .vsix (and so is blocked by Gmail)
    full = make_kit.build(str(tmp_path / "full.zip"), mail_safe=False)
    assert [n for n in zipfile.ZipFile(full).namelist() if n.endswith(".vsix")]


# ----------------------------------------------------------------- fixed export bugs (found by the test suite)

def _export_paras(tmp_path, cells):
    """Export *cells* and return ([(text, style name)], document.xml, log lines)."""
    import docx

    path = nb_file(tmp_path, cells)
    written, log = export(path)
    d = docx.Document(written[0])
    xml = zipfile.ZipFile(written[0]).read("word/document.xml").decode("utf-8")
    return [(p.text, p.style.name) for p in d.paragraphs], xml, log, d


def test_reference_in_a_code_cell_caption(tmp_path):
    png = png_output(blank_png(80, 40))
    paras, xml, log, _ = _export_paras(tmp_path, [
        code("#| label: fig:a\n#| caption: First.\nplot()", [png]),
        code("#| label: fig:b\n#| caption: Compare with @fig:a, *not* @fig:nope.\nplot()", [png])])
    assert ("Figure 2: Compare with Figure 1, not @fig:nope.", "Caption") in paras
    assert "@fig:a" not in xml and " REF " in xml
    assert any("fig:nope" in line for line in log)              # a missing label is reported, as in Markdown


def test_caption_without_a_label_is_kept_unnumbered(tmp_path):
    png = png_output(blank_png(80, 40))
    paras, _, _, _ = _export_paras(tmp_path, [
        code("#| caption: A caption but no label.\nplot()", [png]),
        code("#| label: fig:a\n#| caption: Numbered.\nplot()", [png]),
        code("#| caption: Not run, so not exported.\nplot()")])
    assert ("A caption but no label.", "Caption") in paras
    assert ("Figure 1: Numbered.", "Caption") in paras            # the unlabelled one takes no number
    assert not any("Not run" in t for t, _ in paras)


def test_html_output_that_is_not_a_dataframe(tmp_path):
    from nbreport.convert import html_paragraphs

    obj = "<IPython.core.display.HTML object>"
    paras, xml, _, d = _export_paras(tmp_path, [
        code("HTML(...)", [result({"text/html": "<p><b>HTML</b> output</p><p>Second <a href='https://x.org'>line</a>"
                                                "<script>alert(1)</script></p>", "text/plain": obj})]),
        code("HTML(table)", [result({"text/html": "<table><thead><tr><th>A</th><th>B</th></tr></thead>"
                                                  "<tbody><tr><td>1</td><td>2</td></tr></tbody></table>",
                                     "text/plain": obj})]),
        code("HTML('')", [result({"text/html": "<div></div>", "text/plain": obj})]),
        code("Thing()", [result({"text/html": "<div></div>", "text/plain": "Thing(3)"})])])
    assert "IPython.core.display" not in xml and "alert" not in xml
    texts = [t for t, _ in paras]
    assert "HTML output" in texts and "Second line" in texts and "Thing(3)" in texts
    bold = [r.text for p in d.paragraphs if p.text == "HTML output" for r in p.runs if r.bold]
    assert bold == ["HTML"]
    assert any(c.text == "B" for t in d.tables for c in t.rows[0].cells)   # an HTML table is a Word table
    assert html_paragraphs("<ul><li>one</li><li>two <i>x</i></li></ul>")[1][-1]["marks"] == [{"type": "italic"}]


def test_inline_picture_width(tmp_path):
    from pyreport.model.markdown_in import parse
    from pyreport.model.markdown_out import inline_md

    os.makedirs(tmp_path / "images")
    (tmp_path / "images" / "small.png").write_bytes(blank_png(400, 400))
    paras, xml, log, _ = _export_paras(tmp_path, [
        md("A small picture ![](images/small.png){width=1cm} inside a sentence, and ![](images/small.png){width=bad}.")])
    assert "{width" not in xml
    assert 'cx="360000"' in xml                                  # 1 cm
    assert any("width 'bad' not understood" in line for line in log)
    inl = parse("A ![](a.png){width=1cm} b").doc["content"][0]["content"]
    assert inl[1]["attrs"]["width"] == "1cm" and inl[2]["text"] == " b"
    assert inline_md(inl) == "A ![](a.png){width=1cm} b"         # written back as it was


def stream(text):
    return {"output_type": "stream", "name": "stdout", "text": text}


def test_a_label_used_twice_keeps_both_outputs(tmp_path):
    """REF-05: the second cell with a label no longer takes the first one's place (both outputs are exported)."""
    paras, _, log, _ = _export_paras(tmp_path, [
        code("#| label: tbl:twice\n#| caption: First.\nprint('FIRST')", [stream("FIRST\n")]),
        code("#| label: tbl:twice\n#| caption: Second.\nprint('SECOND')", [stream("SECOND\n")]),
        md("See @tbl:twice.")])
    texts = [t for t, _ in paras]
    assert texts.index("Table 1: First.") < texts.index("FIRST") < texts.index("SECOND") < texts.index("Second.")
    assert "See Table 1." in texts
    assert any("tbl:twice is already used by cell 1" in line for line in log)
    assert not any("changed since it ran" in line or "has not been run" in line for line in log)


def test_a_markdown_label_is_not_taken_by_a_code_cell(tmp_path):
    os.makedirs(tmp_path / "images")
    (tmp_path / "images" / "a.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    c = convert(nb_file(tmp_path, [md("![A.](images/a.png){#fig:a}"),
                                   code("#| label: fig:a\n#| caption: B.\nprint(1)", [stream("1\n")])]))
    assert any("fig:a is already used by cell 1" in w for w in c.warnings)


def test_invalid_labels_are_reported(tmp_path):
    """ERR-12: {#Fig:upper} and {#fig:with space} were ignored without a word."""
    c = convert(nb_file(tmp_path, [md("# A {#Fig:upper}\n\n# B {#fig:with space}\n\n# C {#sec:fine .unnumbered}\n\n"
                                      "`{#Fig:in code}`")]))
    bad = [w for w in c.warnings if "is not a valid label" in w]
    assert len(bad) == 2
    assert "{#Fig:upper}" in bad[0] and "lower case" in bad[0]
    assert "{#fig:with space}" in bad[1] and "spaces" in bad[1]


def test_a_file_that_is_not_a_notebook(tmp_path):
    """ERR-10: plain text named .ipynb gets a plain message, not a JSON parser error."""
    from nbreport.convert import NotebookError

    path = tmp_path / "report.ipynb"
    path.write_text("just some text", encoding="utf-8")
    with pytest.raises(NotebookError) as e:
        convert(str(path))
    assert "is not a Jupyter notebook" in str(e.value) and "Expecting value" not in str(e.value)
