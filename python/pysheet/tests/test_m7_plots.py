"""Milestone 7: plots (rendering, refresh, resize/zoom), rich values."""

import time

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("matplotlib")

from pysheet.core import commands as C
from pysheet.core.cell import CalcState, CellContent, CellType
from pysheet.core.charts import chart_of, iter_charts
from pyshared.kernel.plotting import ChartError, normalize_chart, png_size, render
from pyshared.kernel.values import ImageValue, roundtrip
from pysheet.persistence.workbook_file import load_workbook, save_workbook

from test_engine import Harness

PLOT = (
    "from matplotlib.figure import Figure\n"
    "fig = Figure()\n"
    "ax = fig.subplots()\n"
    "ax.plot(cells('A1:A5'), cells('B1:B5'), 'o-', label='gain')\n"
    "ax.set_title('Gain')\n"
    "fig"
)


@pytest.fixture
def h():
    harness = Harness()
    yield harness
    harness.close()


def setup_data(h, scale=1):
    h.set_many([("A%d" % (i + 1), str(i + 1)) for i in range(5)] +
               [("B%d" % (i + 1), str((i + 1) * scale)) for i in range(5)])


def series_y(img):
    return img.meta["axes"][0]["series"][0]["y"]


def test_m7_acceptance_plot_updates_when_inputs_change(h, tmp_path):
    """Spec M7: plot spreadsheet data, change inputs, refresh plot, display LaTeX cell."""
    setup_data(h)
    h.set("D1", "=" + PLOT)
    h.stack.push(C.SetFlags([(h.k("D1"), {"chart": normalize_chart({"width": 400, "height": 300, "anchor": [0, 4]})})]))
    h.stack.push(C.SetContents([(h.k("D10"), CellContent(CellType.LATEX, r"Z_{\mathrm{in}} = R + jX"))]))
    h.engine.initialize()
    h.idle()
    img = h.value("D1")
    assert isinstance(img, ImageValue) and img.format == "png"
    assert (img.width, img.height) == (400, 300) and png_size(img.data) == (800, 600)  # 2x for HiDPI
    assert series_y(img) == [1, 2, 3, 4, 5]
    ax = img.meta["axes"][0]
    assert ax["title"] == "Gain" and ax["series"][0]["label"] == "gain"
    l, t, r, b = ax["bbox"]
    assert 0 < l < r <= 400 and 0 < t < b <= 300
    h.set("B3", "30")                           # change an input ...
    h.idle()
    assert series_y(h.value("D1"))[2] == 30     # ... the plot refreshed automatically
    # formulas reading the chart cell get the live Figure
    h.set("F1", "=type(cell('D1')).__name__")
    h.idle()
    assert h.value("F1") == "Figure"
    # LaTeX cell keeps its source; the GUI renders it (see test_m7_gui)
    assert h.cell("D10").source.startswith("Z_")
    # cached image survives save/reopen without running code
    path = str(tmp_path / "plot.pysheet")
    save_workbook(h.wb, path)
    wb2 = load_workbook(path)
    cell2 = wb2.cell(wb2.key("D1", wb2.sheets[0].id))
    assert isinstance(cell2.value, ImageValue) and cell2.state is CalcState.CACHED
    assert chart_of(cell2)["anchor"] == [0, 4]
    assert [k for k, _ in iter_charts(wb2)] == [wb2.key("D1", wb2.sheets[0].id)]


def test_resize_rerenders_without_rerunning_code(h):
    setup_data(h)
    h.stack.push(C.SetCode("global", None, "runs = []\n"))
    h.set("D1", "=runs.append(1)\n" + PLOT)
    h.stack.push(C.SetFlags([(h.k("D1"), {"chart": normalize_chart({})})]))
    h.engine.initialize()
    h.idle()
    gen = h.engine.gen[h.k("D1")]
    h.stack.push(C.SetFlags([(h.k("D1"), {"chart": normalize_chart({"width": 640, "height": 200})})]))
    deadline = time.monotonic() + 10
    while h.value("D1").width != 640 and time.monotonic() < deadline:
        h.engine.process_messages(0.05)
    assert (h.value("D1").width, h.value("D1").height) == (640, 200)
    assert h.engine.gen[h.k("D1")] == gen  # no recalculation
    h.engine.run_console("len(runs)", h.sid)
    h.idle()
    assert h.console().strip().endswith("1")
    # moving / resizing is undoable and does not dirty the formula
    h.stack.undo()
    assert chart_of(h.cell("D1"))["width"] == 480


def test_zoom_render_and_reset(h):
    setup_data(h)
    h.set("D1", "=" + PLOT)
    h.engine.initialize()
    h.idle()
    got = {}
    h.engine.render_chart(h.k("D1"), 300, 200, limits={0: [2, 4, 0, 10]}, store=False,
                          callback=lambda img, err: got.update(img=img, err=err))
    deadline = time.monotonic() + 10
    while "img" not in got and time.monotonic() < deadline:
        h.engine.process_messages(0.05)
    assert got["err"] is None and got["img"].meta["axes"][0]["xlim"] == [2, 4] and got["img"].meta["zoomed"]
    assert h.value("D1").meta["axes"][0]["xlim"] != [2, 4]  # cached chart untouched (store=False)
    got.clear()
    h.engine.render_chart(h.k("D1"), 300, 200, reset=True, store=False, callback=lambda img, err: got.update(img=img))
    while "img" not in got and time.monotonic() < deadline:
        h.engine.process_messages(0.05)
    xl = got["img"].meta["axes"][0]["xlim"]
    assert xl[0] < 1 and xl[1] > 5


def test_manual_refresh_chart(h):
    setup_data(h)
    h.set("D1", "=" + PLOT)
    h.stack.push(C.SetFlags([(h.k("D1"), {"chart": normalize_chart({"refresh": "manual"})})]))
    h.engine.initialize()
    h.idle()
    assert series_y(h.value("D1"))[0] == 1  # initial render happens on Run
    h.set("B1", "100")
    h.idle()
    assert h.cell("D1").state is CalcState.PENDING      # stale, waiting for refresh
    assert series_y(h.value("D1"))[0] == 1
    h.engine.refresh_chart(h.k("D1"))
    h.idle()
    assert series_y(h.value("D1"))[0] == 100


def test_pyplot_figures_are_closed(h):
    setup_data(h)
    h.set("D1", "=import matplotlib.pyplot as plt\nfig, ax = plt.subplots()\nax.bar([1, 2], [3, 4])\nfig")
    h.set("D2", "=import matplotlib.pyplot as plt\nlen(plt.get_fignums())")
    h.engine.initialize()
    h.idle()
    for i in range(3):
        h.set("A1", str(10 + i))
        h.idle()
    h.engine.recalculate([h.k("D2")])
    h.idle()
    assert isinstance(h.value("D1"), ImageValue) and h.value("D2") == 0


def test_render_errors_and_adapters():
    class SvgThing:
        def _repr_svg_(self):
            return '<svg xmlns="http://www.w3.org/2000/svg" width="120" height="60"><rect width="10" height="10"/></svg>'

    img = render(SvgThing())
    assert img.format == "svg" and (img.width, img.height) == (120, 60)
    assert render([1, 2, 3]) is None and render("text") is None
    v = roundtrip(img)
    assert v == img
    with pytest.raises(ChartError):
        normalize_chart({"width": 5})
    with pytest.raises(ChartError):
        normalize_chart({"refresh": "sometimes"})


def test_script_add_chart(h):
    setup_data(h)
    h.stack.push(C.SetContents([(h.k("Z1"), CellContent(CellType.SCRIPT,
        "sheet.add_chart('H1', '''" + PLOT + "''', anchor='J2', width=300, height=220, title='Gain plot')\n"
        "assert sheet['H1'].chart['anchor'] == [1, 9]\n"))]))
    h.engine.initialize()
    h.idle()
    h.engine.run_script(h.k("Z1"))
    h.idle()
    ch = chart_of(h.cell("H1"))
    assert ch == {"width": 300, "height": 220, "refresh": "auto", "placement": "sheet", "anchor": [1, 9], "title": "Gain plot"}
    assert (h.value("H1").width, h.value("H1").height) == (300, 220)
    hist = h.stack.history()
    assert hist[-1].label.endswith("chart H1") and hist[-1].exec_id == hist[-2].exec_id


def test_dataframe_and_array_values_roundtrip(h, tmp_path):
    h.set("A1", "=import pandas as pd, numpy as np\npd.DataFrame({'f': np.linspace(1, 2, 50), 'g': np.arange(50)})")
    h.set("A2", "=import numpy as np\nnp.arange(12).reshape(3, 4)")
    h.engine.initialize()
    h.idle()
    assert isinstance(h.value("A1"), pd.DataFrame) and h.value("A1").shape == (50, 2)
    assert isinstance(h.value("A2"), np.ndarray) and h.value("A2").shape == (3, 4)
