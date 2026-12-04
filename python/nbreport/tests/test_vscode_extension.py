"""The VS Code extension (nbreport/vscode-extension): its numbering agrees with the export; it works in VS Code.

* the Node unit tests of numbering.js
* numbering.js and the Word export number the same notebook the same way
* (opt-in: NBREPORT_TEST_VSCODE=1) the extension in a real VS Code: the
  renderer draws "Figure 1" for @fig:setup, completion, warnings, live renumbering
"""

import base64
import glob
import json
import os
import shutil
import subprocess
import sys

import pytest

from nbreport.convert import convert
from pyreport.model.structure import structure
from pyreport.pictures import blank_png

EXT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "vscode-extension")
NODE = shutil.which("node")
M = "application/vnd.nbreport.measurement+json"
S = "application/vnd.nbreport.sheet+json"


def md(text):
    return {"cell_type": "markdown", "metadata": {}, "source": text}


def code(text, outputs=None):
    return {"cell_type": "code", "metadata": {}, "source": text, "execution_count": 1,
            "outputs": outputs if outputs is not None else [
                {"output_type": "execute_result", "execution_count": 1, "metadata": {}, "data": {"text/plain": "1"}}]}


def png_out():
    return [{"output_type": "display_data", "metadata": {},
             "data": {"image/png": base64.b64encode(blank_png(80, 40)).decode(), "text/plain": "<Figure>"}}]


def special(mime, spec):
    return [{"output_type": "execute_result", "execution_count": 1, "metadata": {},
             "data": {mime: spec, "text/html": "<b>x</b>", "text/plain": "x"}}]


def sample_cells():
    return [
        {"cell_type": "raw", "metadata": {}, "source": "---\ntitle: T\n---"},
        md("# Introduction {#sec:intro}\n\nSee @fig:setup, @fig:gain, @tbl:results, @sec:intro and @fig:missing."),
        md("![The setup.](images/setup.png){#fig:setup width=60%}"),
        code("#| export: false\nimport numpy"),
        code("import math", []),
        code("#| label: fig:gain\n#| caption: Gain.\nplot()", png_out()),
        md("## Results {#sec:res}\n\n![An uncaptioned label](images/b.png){#fig:b}\n\n$$ P = U I $$ {#eq:power}"),
        code("#| label: tbl:results\n#| caption: Limits.\nmeasurement_table(df)",
             special(M, {"columns": ["Parameter", "Measured", "Result"], "rows": [["Gain", "19", ""]],
                         "roles": ["label", "measured", "result"]})),
        code("#| label: code:load\n#| show: code\nload()", []),
        code("#| label: tbl:lab\n#| caption: Lab.\nsheet(...)", special(S, {"path": "data/x.xlsx", "range": "A1:B2",
                                                                           "chart": None, "as": "table"})),
        md("# Conclusion {#sec:end}\n\nAs in @eq:power."),
    ]


def write_nb(folder, cells):
    os.makedirs(os.path.join(folder, "images"), exist_ok=True)
    for name in ("setup.png", "b.png", "new.png"):
        with open(os.path.join(folder, "images", name), "wb") as fh:
            fh.write(blank_png(120, 60))
    import sheetgen

    os.makedirs(os.path.join(folder, "data"), exist_ok=True)
    with open(os.path.join(folder, "data", "x.xlsx"), "wb") as fh:
        fh.write(sheetgen.xlsx_bytes(chart=False, formula=False))
    path = os.path.join(folder, "report.ipynb")
    nb = {"cells": cells, "metadata": {"kernelspec": {"name": "python3", "display_name": "Python 3", "language": "python"}},
          "nbformat": 4, "nbformat_minor": 5}
    for k, c in enumerate(nb["cells"]):
        c["id"] = "c%03d" % k
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(nb, fh)
    return path


@pytest.mark.skipif(NODE is None, reason="Node.js is not installed")
def test_numbering_unit_tests():
    res = subprocess.run([NODE, os.path.join(EXT, "test", "numbering.test.js")], capture_output=True, text=True,
                         timeout=60)
    assert res.returncode == 0, res.stdout + res.stderr


PROFILE_NUMBERING = {"formats": {"fig": "Fig. {n}", "tbl": "Tab. {n}", "eq": "({n})", "code": "Listing {n}",
                                  "sec": "Section {n}", "appendix": "Appendix {n}"}, "chapters": True}


@pytest.mark.skipif(NODE is None, reason="Node.js is not installed")
@pytest.mark.parametrize("numbering", [None, PROFILE_NUMBERING], ids=["default words", "profile words and chapters"])
def test_extension_numbers_like_the_export(tmp_path, numbering):
    path = write_nb(str(tmp_path), sample_cells())
    script = ("const n = require(%r); const nb = JSON.parse(require('fs').readFileSync(%r, 'utf8'));"
              "const text = (s) => Array.isArray(s) ? s.join('') : (s || '');"
              "const cells = nb.cells.filter(c => c.cell_type !== 'raw').map(c => ({kind: c.cell_type, source: text(c.source),"
              " outputs: (c.outputs || []).map(o => ({data: o.data || {text: true}}))}));"
              "const r = n.computeNumbers(cells, %s); const out = {};"
              "for (const [k, v] of Object.entries(r.labels)) out[k] = v.text; console.log(JSON.stringify(out));"
              % (os.path.join(EXT, "numbering.js"), path, json.dumps(numbering)))
    res = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=60)
    assert res.returncode == 0, res.stderr
    in_editor = json.loads(res.stdout)
    conv = convert(path)
    if numbering:
        in_word = structure(conv.bundle.document.doc, None, numbering["formats"], numbering["chapters"])["numbering"]
    else:
        in_word = structure(conv.bundle.document.doc)["numbering"]
    assert in_editor == in_word
    if numbering:
        assert in_word["fig:gain"] == "Fig. 1.2" and in_word["tbl:lab"] == "Tab. 1.2" and in_word["eq:power"] == "(1.1)"
    else:
        assert in_word["fig:gain"] == "Figure 2" and in_word["tbl:lab"] == "Table 2" and in_word["eq:power"] == "(1)"


def test_references_json_carries_the_profiles_numbering(tmp_path, monkeypatch):
    """The live view gets the caption words of the report's template profile with the reference list."""
    from nbreport import export as E
    from nbreport.references import notebook_references
    from pyreport.export.profile import Profile
    from pyreport.model.structure import DEFAULT_FORMATS

    path = write_nb(str(tmp_path), sample_cells())
    prof = Profile.from_dict({"name": "p", "template": "x.dotx", "numbering": {"fig": "Fig. {n}", "chapters": True}})
    monkeypatch.setattr(E, "find_profile", lambda *a, **k: prof)
    data = notebook_references(path)
    assert data["numbering"]["formats"]["fig"] == "Fig. {n}" and data["numbering"]["formats"]["tbl"] == "Table {n}"
    assert data["numbering"]["chapters"] is True

    def missing(*a, **k):
        raise E.ExportFailed("no template profile 'x'")

    monkeypatch.setattr(E, "find_profile", missing)
    assert notebook_references(path)["numbering"] == {"formats": DEFAULT_FORMATS, "chapters": False}


def find_vscode():
    exe = os.environ.get("VSCODE_EXE")
    if exe and os.path.isfile(exe):
        return exe
    for base in (os.environ.get("ProgramFiles", r"C:\Program Files"), os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs")):
        cand = os.path.join(base, "Microsoft VS Code", "Code.exe")
        if os.path.isfile(cand):
            return cand
    cli = shutil.which("code")
    if cli:
        cand = os.path.join(os.path.dirname(os.path.dirname(cli)), "Code.exe")
        if os.path.isfile(cand):
            return cand
    return None


@pytest.mark.skipif(os.environ.get("NBREPORT_TEST_VSCODE") != "1", reason="set NBREPORT_TEST_VSCODE=1 (opens VS Code)")
def test_extension_in_vscode(tmp_path):
    exe = find_vscode()
    assert exe, "VS Code not found (set VSCODE_EXE)"
    workspace = tmp_path / "report"
    write_nb(str(workspace), sample_cells())
    result = tmp_path / "result.json"
    env = {k: v for k, v in os.environ.items() if k not in ("ELECTRON_RUN_AS_NODE", "QT_QPA_PLATFORM")}
    env["NBREPORT_TEST_RESULT"] = str(result)
    cmd = [exe, "--extensionDevelopmentPath=" + EXT, "--extensionTestsPath=" + os.path.join(EXT, "test", "suite.js"),
           "--user-data-dir=" + str(tmp_path / "user"), "--extensions-dir=" + str(tmp_path / "extensions"),
           "--disable-extensions", "--disable-workspace-trust", "--skip-welcome", "--skip-release-notes",
           "--disable-telemetry", str(workspace)]
    proc = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=240)
    assert result.exists(), "no result; VS Code output:\n" + (proc.stdout + proc.stderr)[-3000:]
    data = json.loads(result.read_text(encoding="utf-8"))
    print(json.dumps({k: data.get(k) for k in ("applied", "applied_after_edit", "completions")}, indent=1))
    assert data["ok"], json.dumps(data, indent=1)[:4000]


def test_vsix_package(tmp_path):
    import zipfile

    from nbreport import vsix

    path = vsix.build_vsix(str(tmp_path / "x.vsix"))
    names = zipfile.ZipFile(path).namelist()
    assert {"extension.vsixmanifest", "[Content_Types].xml", "extension/package.json", "extension/renderer.js",
            "extension/extension.js", "extension/numbering.js"} <= set(names)
    assert not any("test/" in n for n in names)
    manifest = zipfile.ZipFile(path).read("extension.vsixmanifest").decode("utf-8")
    assert 'Id="nbreport-references"' in manifest and 'Publisher="nbreport"' in manifest


@pytest.mark.skipif(os.environ.get("NBREPORT_TEST_VSCODE") != "1", reason="set NBREPORT_TEST_VSCODE=1 (uses VS Code)")
def test_vsix_installs_into_vscode(tmp_path):
    from nbreport import vsix

    extensions = tmp_path / "extensions"                    # not the user's own extensions folder
    out = vsix.install(str(extensions))
    assert "successfully installed" in out.lower(), out
    assert glob.glob(str(extensions / "nbreport.nbreport-references-*" / "renderer.js"))
