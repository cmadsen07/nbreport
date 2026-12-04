"""Picture grids, tables, notebook captions, Excel named ranges and ==highlight==.

Run from the nbreport folder:  python -m pytest -q tests/test_new_features.py
(no Jupyter kernel needed; test_kernel_run_and_export runs one if nbclient is installed)
"""

import base64
import json
import os
import struct
import zlib

import pytest

from nbreport import figures as F
from nbreport.convert import convert


def _png(w=4, h=3, rgb=(200, 30, 30)) -> bytes:
    raw = b"".join(b"\x00" + bytes(rgb) * w for _ in range(h))

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xffffffff)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def _output(obj):
    data = obj._repr_mimebundle_()
    if isinstance(data, tuple):
        data = data[0]
    return {"output_type": "display_data", "data": data, "metadata": {}}


def _code(source, outputs):
    return {"cell_type": "code", "id": os.urandom(4).hex(), "metadata": {}, "source": source,
            "execution_count": 1, "outputs": outputs}


def _md(source):
    return {"cell_type": "markdown", "id": os.urandom(4).hex(), "metadata": {}, "source": source}


def _write(folder, cells):
    nb = {"cells": cells, "metadata": {}, "nbformat": 4, "nbformat_minor": 5}
    path = os.path.join(folder, "report.ipynb")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(nb, fh)
    return path


@pytest.fixture
def report(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "images").mkdir()
    (tmp_path / "images" / "top.png").write_bytes(_png())
    (tmp_path / "data").mkdir()
    return tmp_path


def test_grid_table_captions_and_aliases(report):
    grid = F.figure_grid(("top", "Top side"), (_png(rgb=(0, 0, 255)), "Plot", "fig:plot"), cols=2)
    tbl = F.table([["Name", "Value"], ["a*b", 1.23456789], ["x|y", None]])
    cap = F.Caption("fig:board", "The board.")
    path = _write(str(report), [
        _md("See @fig:board, @fig:board.a and @fig:plot. ==Look== here.\n\n"
            "Table: Typed. {#tbl:md}\n\n| A | B |\n|---|---|\n| 1 | 2 |"),
        _code("#| label: fig:board\n#| caption: The board.\nfigure_grid(...)", [_output(grid), _output(cap)]),
        _code("#| label: tbl:t\n#| caption: Values.\ntable(...)", [_output(F.Caption("tbl:t", "Values.")), _output(tbl)]),
        _code("#| label: fig:onlycaption\nx = 1", [_output(F.Caption("fig:onlycaption", "x"))]),
    ])
    c = convert(path)
    assert c.warnings == ["cell 4: fig:onlycaption has no output to export (run the cell and save the notebook); "
                          "references to it will not work"]
    md = c.markdown
    assert "@fig:board.b" in md and "@fig:plot" not in md            # the sub-label became fig:board.b
    assert "::: grid {#fig:board cols=2}" in md
    assert "![Top side](asset:" in md and "![Plot](asset:" in md
    assert "::: table {#tbl:t}" in md and "a\\*b" in md and "x\\|y" in md and "1.23457" in md
    assert "::: table {#tbl:md}" in md and "\nTyped.\n" in md
    assert "onlycaption" not in md                                     # a notebook caption alone exports nothing
    from pyreport.model.structure import structure

    nums = structure(c.bundle.document.doc)["numbering"]
    assert nums["fig:board"] == "Figure 1" and nums["fig:board.b"] == "Figure 1b"
    assert nums["tbl:md"] == "Table 1" and nums["tbl:t"] == "Table 2"


def test_figure_grid_inputs(report):
    plt = pytest.importorskip("matplotlib.pyplot")
    fig, ax = plt.subplots()
    ax.plot([1, 2])
    g = F.figure_grid([("top", "a"), ax], labels=[None, "gain"])
    assert g.cols == 2
    assert g.images[0] == {"path": "images/top.png", "caption": "a", "label": None}
    assert g.images[1]["label"] == "fig:gain" and base64.b64decode(g.images[1]["data"]).startswith(b"\x89PNG")
    assert not plt.get_fignums()                                       # the figure was closed: not shown twice
    with pytest.raises(F.GridError):
        F.figure_grid("missing-picture")
    with pytest.raises(F.GridError):
        F.figure_grid(("top", "a", "fig:x"), ("top", "b", "fig:x"))
    with pytest.raises(F.GridError):
        F.figure_grid("top", cols=7)


def test_table_inputs():
    pd = pytest.importorskip("pandas")
    t = F.table(pd.DataFrame({"Max": [22.0, 3.0]}, index=pd.Index(["Gain", "NF"], name="Parameter")),
                fmt={"Max": "{:.1f}"})
    assert t.columns == ["Parameter", "Max"] and t.rows == [["Gain", "22.0"], ["NF", "3.0"]]
    assert t.numeric == [False, True]
    t = F.table(pd.DataFrame({"a": [1, 2]}))                           # 0, 1 index: not shown
    assert t.columns == ["a"]
    t = F.table({"x": [1, 2, 3], "y": ["a", "b"]})
    assert t.rows == [["1", "a"], ["2", "b"], ["3", ""]]


def test_caption_hook():
    class Info:
        raw_cell = "#| label: fig:gain\n#| caption: Gain.\nplot()"

    shown = []
    F._show_caption, old = (lambda opts: shown.append(dict(opts))), F._show_caption
    try:
        F._pre_run_cell(Info())
        assert shown == []                                             # figures: after the output
        F._post_run_cell(None)
        assert shown[-1]["label"] == "fig:gain"
        Info.raw_cell = "#| label: tbl:x\n#| caption: T.\ntable(df)"
        F._pre_run_cell(Info())                                        # tables: before the output
        assert shown[-1]["label"] == "tbl:x"
        F._post_run_cell(None)
        assert len(shown) == 2
        Info.raw_cell = "#| caption: c\n#| export: false\nx"
        F._pre_run_cell(Info())
        F._post_run_cell(None)
        assert len(shown) == 2
    finally:
        F._show_caption = old
    html = F.Caption("fig:gain", "Gain *now*")._repr_mimebundle_()["text/html"]
    assert "<nbr-cap label='fig:gain'" in html and "<em>now</em>" in html
    # references in a caption are live in VS Code too (not in code spans; a full stop after one is not the label's)
    html = F.inline_html("Compare with @fig:my_a. Not `@fig:b` or me@fig:c, but @fig:x.y-1")
    assert "<nbr-ref label='fig:my_a'>@fig:my_a</nbr-ref>." in html and "<code>@fig:b</code>" in html
    assert "me@fig:c" in html and "<nbr-ref label='fig:x.y-1'>" in html


def test_named_ranges(report):
    openpyxl = pytest.importorskip("openpyxl")
    from openpyxl.workbook.defined_name import DefinedName
    from openpyxl.worksheet.table import Table

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Results"
    for row in [["Parameter", "Min", "Max"], ["Gain", 18, 22], ["NF", None, 3]]:
        ws.append(row)
    wb.defined_names["Limits"] = DefinedName("Limits", attr_text="Results!$A$1:$C$3")
    ws.defined_names["Local"] = DefinedName("Local", attr_text="Results!$B$2:$C$3")
    ws2 = wb.create_sheet("Data")
    for row in [["x", "y"], [1, 1], [2, 4]]:
        ws2.append(row)
    ws2.add_table(Table(displayName="Squares", ref="A1:B3"))
    wb.save("data/lab.xlsx")

    df = F.read_range("data/lab.xlsx", "Limits")
    assert list(df.columns) == ["Parameter", "Min", "Max"] and df["Max"].tolist() == [22, 3]
    assert F.read_range("data/lab.xlsx", "Squares")["y"].tolist() == [1, 4]
    assert F.read_range("data/lab.xlsx", "Results!Local", header=False).shape == (2, 2)
    assert F.read_range("data/lab.xlsx", "Results!A1:B2").shape == (1, 2)
    from pyreport.sheets import SheetError

    with pytest.raises(SheetError, match="Limits"):                   # the message lists the names
        F.read_range("data/lab.xlsx", "Nope")

    import nbreport

    html = nbreport.sheet("data/lab.xlsx", "Limits")._repr_mimebundle_()["text/html"]
    assert "Gain" in html and "A1:C3" in html


def test_highlight_in_word(report):
    from pyreport.model import markdown_in as M
    from pyreport.model import markdown_out as O

    inl = M.parse("a ==very **big**== b, x == y, `p==q`").doc["content"][0]["content"]
    assert [n["text"] for n in inl if any(m["type"] == "highlight" for m in n.get("marks", []))] == ["very ", "big"]
    assert M.parse(O.inline_md(inl)).doc["content"][0]["content"] == inl

    from nbreport.export import export

    path = _write(str(report), [{"cell_type": "raw", "metadata": {}, "source": "---\ntitle: T\ndocno: X\n---"},
                                _md("Some ==highlighted== text.")])
    written, _log = export(path)
    import zipfile

    xml = zipfile.ZipFile(written[0]).read("word/document.xml").decode("utf-8")
    assert '<w:highlight w:val="yellow"/>' in xml


def test_kernel_run_and_export(report):
    nbclient = pytest.importorskip("nbclient")
    nbformat = pytest.importorskip("nbformat")
    nb = nbformat.v4.new_notebook()
    nb.cells = [
        nbformat.v4.new_code_cell("#| export: false\nimport matplotlib.pyplot as plt\nfrom nbreport import figure_grid, table"),
        nbformat.v4.new_code_cell("#| label: fig:g\n#| caption: Grid.\nfig, ax = plt.subplots(); ax.plot([1, 2])\n"
                                  "figure_grid(('top', 'Top'), (fig, 'Plot'))"),
        nbformat.v4.new_code_cell("#| label: tbl:t\n#| caption: T.\ntable([['a', 'b'], [1, 2]])"),
    ]
    nbclient.NotebookClient(nb, timeout=120, kernel_name="python3", resources={"metadata": {"path": str(report)}}).execute()
    kinds = [[list(o.get("data", {})) for o in c.outputs] for c in nb.cells[1:]]
    assert F.GRID_MIME in kinds[0][0] and F.CAPTION_MIME in kinds[0][1] and len(kinds[0]) == 2  # no second plot
    assert F.CAPTION_MIME in kinds[1][0] and F.TABLE_MIME in kinds[1][1]                        # caption above
    nbformat.write(nb, str(report / "report.ipynb"))
    md = convert(str(report / "report.ipynb")).markdown
    assert "::: grid {#fig:g cols=2}" in md and "::: table {#tbl:t}" in md


def test_quoted_options_matplotlib_values_and_dataframe_index(tmp_path):
    """Found by the manual test suite: a caption ending in a quote, plt.plot()'s value, a DataFrame's 0, 1, 2."""
    from nbreport.convert import cell_options, html_table

    assert cell_options('#| caption: Ratio: 1:2 "quoted"\nx')[0]["caption"] == 'Ratio: 1:2 "quoted"'
    assert cell_options('#| caption: "a: b"\nx')[0]["caption"] == "a: b"
    nb = {"cells": [{"cell_type": "code", "id": "a", "metadata": {}, "execution_count": 1,
                     "source": "#| label: fig:p\n#| caption: P.\nplt.plot(x)",
                     "outputs": [{"output_type": "execute_result", "execution_count": 1, "metadata": {},
                                  "data": {"text/plain": "[<matplotlib.lines.Line2D at 0x7f2f5a39e710>]"}},
                                 {"output_type": "display_data", "metadata": {},
                                  "data": {"image/png": base64.b64encode(_png()).decode(), "text/plain": "<Figure>"}}]}],
          "metadata": {}, "nbformat": 4, "nbformat_minor": 5}
    path = tmp_path / "r.ipynb"
    path.write_text(json.dumps(nb), encoding="utf-8")
    items = convert(str(path)).bundle.outputs["fig:p"].data["items"]
    assert [i["type"] for i in items] == ["image"]
    html = ('<table class="dataframe"><thead><tr><th></th><th>A</th></tr></thead><tbody><tr><th>0</th><td>1</td></tr>'
            '<tr><th>1</th><td>2</td></tr></tbody></table>')
    assert html_table(html)["show_index"] is False
    assert html_table(html.replace("<th>0</th>", "<th>a</th>"))["show_index"] is True


def test_table_columns_and_formats_with_an_index():
    import pandas as pd

    df = pd.DataFrame({"f": [100.0], "g": [18.25]}, index=["a"])
    t = F.table(df, index=True, fmt={"f": "{:.0f}", "Gain": "{:.2f}"}, columns=["Frequency", "Gain"])
    assert t.columns == ["", "Frequency", "Gain"] and t.rows == [["a", "100", "18.25"]]


def test_reference_text_order_dashes_and_full_stops():
    from pyreport.model.structure import reference_text

    art = {"type": "article-journal", "title": "T", "container-title": "J", "volume": "32", "number": "7",
           "page": "419--422", "issued": {"date-parts": [[1944]]}}
    assert reference_text(art) == "“T”, J, vol. 32, no. 7, 1944, pp. 419–422."
    assert reference_text({"type": "book", "title": "B", "edition": "22"}) == "B, 22nd ed."
    assert reference_text({"type": "book", "title": "B", "edition": "11"}) == "B, 11th ed."
