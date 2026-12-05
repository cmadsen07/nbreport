# nbreport code reference

Every module, class and function of nbreport, the parts of PyReport it uses, and the VS Code extension. **Generated** by `tools/gen_reference.py` from the code's docstrings and comments: don't edit this file, change the docstring and run the script again.

How the parts work together is in [ARCHITECTURE.md](ARCHITECTURE.md).

33 modules, 639 classes and functions (639 described).

Names starting with `_` are internal to their module. *Called from* is found by name, so a common name (`run`, `update`) may list callers of another function with the same name; callbacks (markdown-it rules, VS Code events, `atexit`) are registered rather than called, and their docstrings say where.

## Contents

- **nbreport: what a notebook imports**: [`nbreport`](#mod-nbreport), [`nbreport.inputs`](#mod-nbreport-inputs), [`nbreport.figures`](#mod-nbreport-figures)
- **nbreport: notebook to Word**: [`nbreport.convert`](#mod-nbreport-convert), [`nbreport.references`](#mod-nbreport-references), [`nbreport.export`](#mod-nbreport-export)
- **nbreport: templates from Word**: [`nbreport.wordtemplate`](#mod-nbreport-wordtemplate)
- **nbreport: report folders and the command line**: [`nbreport.files`](#mod-nbreport-files), [`nbreport.template`](#mod-nbreport-template), [`nbreport.tour`](#mod-nbreport-tour), [`nbreport.testsuite`](#mod-nbreport-testsuite), [`nbreport.testsuite_cases`](#mod-nbreport-testsuite-cases), [`nbreport.vsix`](#mod-nbreport-vsix), [`nbreport.__main__`](#mod-nbreport-main)
- **PyReport: the document model**: [`pyreport.model.schema`](#mod-pyreport-model-schema), [`pyreport.model.attrs`](#mod-pyreport-model-attrs), [`pyreport.model.markdown_in`](#mod-pyreport-model-markdown-in), [`pyreport.model.markdown_out`](#mod-pyreport-model-markdown-out), [`pyreport.model.document`](#mod-pyreport-model-document), [`pyreport.model.structure`](#mod-pyreport-model-structure), [`pyreport.model.fields`](#mod-pyreport-model-fields), [`pyreport.model.bibtex`](#mod-pyreport-model-bibtex), [`pyreport.model.measure`](#mod-pyreport-model-measure)
- **PyReport: Word export**: [`pyreport.export.profile`](#mod-pyreport-export-profile), [`pyreport.export.docx_writer`](#mod-pyreport-export-docx-writer), [`pyreport.export.sample_template`](#mod-pyreport-export-sample-template), [`pyreport.export.word_pdf`](#mod-pyreport-export-word-pdf), [`pyreport.export.helper`](#mod-pyreport-export-helper)
- **PyReport: report files and pictures**: [`pyreport.persistence.bundle`](#mod-pyreport-persistence-bundle), [`pyreport.pictures`](#mod-pyreport-pictures)
- **VS Code extension**: [`numbering.js`](#mod-numbering-js), [`extension.js`](#mod-extension-js), [`renderer.js`](#mod-renderer-js)
- [Not covered](#not-covered)

---

## nbreport: what a notebook imports

<a id="mod-nbreport"></a>

### nbreport

`python/nbreport/nbreport/__init__.py`

nbreport: measurement reports as Jupyter notebooks in VS Code, exported to your Word template.

In a notebook::

```text
from nbreport import (add_data, annotate, figure_grid, measurement_table, picture, read_range,
                      sheet, table)

picture("setup")                             # the clipboard picture, saved as images/setup.png
annotate("setup")                            # arrows, text, blur … (the original is kept)
add_data()                                   # pick files: copied into data/
figure_grid("top", "bottom", fig, cols=3)    # pictures and plots side by side: (a), (b), (c)
table(df)                                    # a DataFrame or list of rows as a Word table
measurement_table(df)                        # PASS/FAIL from Min/Max/Measured columns
sheet("data/budget.xlsx", "Results!A1:F30")  # an Excel range as a table
sheet("data/lab.xlsx", "Limits")             # a named range (or Excel table) of the workbook
sheet("data/lab.xlsx", "Results", chart=1)   # a chart of the workbook
read_range("data/lab.xlsx", "Limits")        # a named range or range as a DataFrame

```
Once imported, ``#| caption:`` lines of code cells are also shown in the notebook.

Commands (``python -m nbreport ...``): new, export, paste, add-data, annotate, sketch, extract, pack, unpack.
See README.md.

| Name | What it does |
|---|---|
| [`load_ipython_extension`](#nbreport-load-ipython-extension) | ``%load_ext nbreport``: captions in the notebook without importing anything else. |
| [`MeasurementTable`](#nbreport-measurementtable) | A measurement table: shown with PASS/FAIL here, exported as a measurement table to Word. |
| [`MeasurementTable.__init__`](#nbreport-measurementtable-init) | Store the table and work out each row's verdict. |
| [`MeasurementTable.__repr__`](#nbreport-measurementtable-repr) | Plain-text summary shown where HTML can't be ("<MeasurementTable 5 rows: 4 pass, 1 fail>"). |
| [`MeasurementTable._repr_mimebundle_`](#nbreport-measurementtable-repr-mimebundle) | What Jupyter shows and stores: an HTML table with green/red PASS/FAIL cells for the notebook, and the table as JSON under MEASUREMENT_MIME, which convert.py reads to make the Word measurement table. |
| [`measurement_table`](#nbreport-measurement-table) | A DataFrame (or ``[header, *rows]``) as a measurement table. |
| [`_missing`](#nbreport-missing) | True for None and NaN (an empty cell in a DataFrame). |
| [`_fmt`](#nbreport-fmt) | A cell value as text; floats with up to 6 significant digits. |
| [`_default_index`](#nbreport-default-index) | True if a DataFrame index is just 0, 1, 2 ... (then it isn't shown as a column). |
| [`SheetFigure`](#nbreport-sheetfigure) | A range or chart of a workbook next to the notebook: shown here, a sheet figure in Word. |
| [`SheetFigure.__init__`](#nbreport-sheetfigure-init) | Remember what to show: a workbook path and a range, or a chart. The workbook is read when the object is displayed. |
| [`SheetFigure.__repr__`](#nbreport-sheetfigure-repr) | Plain-text summary ("<SheetFigure data/lab.xlsx Results!A1:C5>"). |
| [`SheetFigure._repr_mimebundle_`](#nbreport-sheetfigure-repr-mimebundle) | Read the workbook and show the range as an HTML table (or the chart's picture) in the notebook; the spec (path, range, chart, as) goes under SHEET_MIME for the export, which reads the workbook again. |
| [`sheet`](#nbreport-sheet) | A workbook range (``"Results!A1:F30"``; empty: the print area or everything used) or chart. |
| [`_this_notebook`](#nbreport-this-notebook) | The notebook this code runs in: VS Code tells the kernel (``__vsc_ipynb_file__``), else the only one here. |
| [`_Exported`](#nbreport-exported) | The result of export_report(): the files written and the export's messages, shown as links in the notebook. |
| [`_Exported.__init__`](#nbreport-exported-init) | Keep the written paths and the log lines. |
| [`_Exported.__repr__`](#nbreport-exported-repr) | The log lines and "Wrote <path>" lines as text. |
| [`_Exported._repr_html_`](#nbreport-exported-repr-html) | The log lines and file:// links to the written files, for the notebook. |
| [`export_report`](#nbreport-export-report) | Export this notebook to Word (and PDF through Word with ``pdf=True``), next to it. |

<a id="nbreport-load-ipython-extension"></a>

#### `load_ipython_extension`

```python
load_ipython_extension(ip) -> None
```

``%load_ext nbreport``: captions in the notebook without importing anything else.

<sub>line 40</sub>

<a id="nbreport-measurementtable"></a>

#### `MeasurementTable`

```python
class MeasurementTable
```

A measurement table: shown with PASS/FAIL here, exported as a measurement table to Word.

<sub>line 53</sub>

<a id="nbreport-measurementtable-init"></a>

#### `MeasurementTable.__init__`

```python
__init__(self, columns: List[str], rows: List[List[str]], roles: List[str], **signoff: str)
```

Store the table and work out each row's verdict.

*roles* names what each column is (min, max, measured, result, or "-" for a column without a role);
a row's verdict is "pass", "fail" or "" (not checkable) from pyreport.model.measure.verdict_of. The
overall verdict is FAIL if any row fails, PASS if every row passed, INCOMPLETE if only some rows
could be checked. *signoff* (tested_by, equipment, date ...) goes into the export's sign-off lines.

*Called from:* [`pyreport.export.docx_writer.ExportError.__init__`](#pyreport-export-docx-writer-exporterror-init)

<sub>line 56</sub>

<a id="nbreport-measurementtable-repr"></a>

#### `MeasurementTable.__repr__`

```python
__repr__(self) -> str
```

Plain-text summary shown where HTML can't be ("<MeasurementTable 5 rows: 4 pass, 1 fail>").

<sub>line 77</sub>

<a id="nbreport-measurementtable-repr-mimebundle"></a>

#### `MeasurementTable._repr_mimebundle_`

```python
_repr_mimebundle_(self, include=None, exclude=None) -> Dict[str, Any]
```

What Jupyter shows and stores: an HTML table with green/red PASS/FAIL cells for the notebook, and
the table as JSON under MEASUREMENT_MIME, which convert.py reads to make the Word measurement table.

<sub>line 81</sub>

<a id="nbreport-measurement-table"></a>

#### `measurement_table`

```python
measurement_table(df: Any, roles: Optional[Sequence[str]]=None, **signoff: str) -> MeasurementTable
```

A DataFrame (or ``[header, *rows]``) as a measurement table.

Column roles are guessed from the names (Parameter, Unit, Min, Nom, Max,
Measured, Result, Note; also lower/upper, LSL/USL, value, actual …) or
given as *roles*; a Result column is added if there is none.  Sign-off
fields: ``tested_by=``, ``date=``, ``equipment=``.

<sub>line 104</sub>

<a id="nbreport-missing"></a>

#### `_missing`

```python
_missing(v: Any) -> bool
```

True for None and NaN (an empty cell in a DataFrame).

*Called from:* [`measurement_table`](#nbreport-measurement-table)

<sub>line 132</sub>

<a id="nbreport-fmt"></a>

#### `_fmt`

```python
_fmt(v: Any) -> str
```

A cell value as text; floats with up to 6 significant digits.

*Called from:* [`measurement_table`](#nbreport-measurement-table)

<sub>line 140</sub>

<a id="nbreport-default-index"></a>

#### `_default_index`

```python
_default_index(index: Any) -> bool
```

True if a DataFrame index is just 0, 1, 2 ... (then it isn't shown as a column).

*Called from:* [`measurement_table`](#nbreport-measurement-table)

<sub>line 147</sub>

<a id="nbreport-sheetfigure"></a>

#### `SheetFigure`

```python
class SheetFigure
```

A range or chart of a workbook next to the notebook: shown here, a sheet figure in Word.

<sub>line 155</sub>

<a id="nbreport-sheetfigure-init"></a>

#### `SheetFigure.__init__`

```python
__init__(self, path: str, address: Optional[str], chart: Optional[str], as_: str)
```

Remember what to show: a workbook path and a range, or a chart. The workbook is read when the object
is displayed.

*Called from:* [`pyreport.export.docx_writer.ExportError.__init__`](#pyreport-export-docx-writer-exporterror-init)

<sub>line 158</sub>

<a id="nbreport-sheetfigure-repr"></a>

#### `SheetFigure.__repr__`

```python
__repr__(self) -> str
```

Plain-text summary ("<SheetFigure data/lab.xlsx Results!A1:C5>").

<sub>line 164</sub>

<a id="nbreport-sheetfigure-repr-mimebundle"></a>

#### `SheetFigure._repr_mimebundle_`

```python
_repr_mimebundle_(self, include=None, exclude=None) -> Dict[str, Any]
```

Read the workbook and show the range as an HTML table (or the chart's picture) in the notebook; the
spec (path, range, chart, as) goes under SHEET_MIME for the export, which reads the workbook again.

<sub>line 168</sub>

<a id="nbreport-sheet"></a>

#### `sheet`

```python
sheet(path: str, range: Optional[str]=None, chart: Any=None, as_: str='table') -> SheetFigure
```

A workbook range (``"Results!A1:F30"``; empty: the print area or everything used) or chart.

*range* can also be the name of a **named range** or an **Excel table**
(``"Limits"``; ``"Results!Local"`` for a name that belongs to one sheet).

*path* is relative to the notebook (``data/lab.xlsx``).  *as_*: ``"table"``
(a Word table, up to ~400 cells) or ``"image"``.  *chart*: the chart's
position on the sheet (1, 2, …).
Values are the ones saved in the workbook; nothing is recalculated.

<sub>line 209</sub>

<a id="nbreport-this-notebook"></a>

#### `_this_notebook`

```python
_this_notebook() -> str
```

The notebook this code runs in: VS Code tells the kernel (``__vsc_ipynb_file__``), else the only one here.

*Called from:* [`export_report`](#nbreport-export-report)

<sub>line 225</sub>

<a id="nbreport-exported"></a>

#### `_Exported`

```python
class _Exported
```

The result of export_report(): the files written and the export's messages, shown as links in the notebook.

<sub>line 243</sub>

<a id="nbreport-exported-init"></a>

#### `_Exported.__init__`

```python
__init__(self, written, log)
```

Keep the written paths and the log lines.

*Called from:* [`pyreport.export.docx_writer.ExportError.__init__`](#pyreport-export-docx-writer-exporterror-init)

<sub>line 246</sub>

<a id="nbreport-exported-repr"></a>

#### `_Exported.__repr__`

```python
__repr__(self) -> str
```

The log lines and "Wrote <path>" lines as text.

<sub>line 250</sub>

<a id="nbreport-exported-repr-html"></a>

#### `_Exported._repr_html_`

```python
_repr_html_(self) -> str
```

The log lines and file:// links to the written files, for the notebook.

<sub>line 254</sub>

<a id="nbreport-export-report"></a>

#### `export_report`

```python
export_report(notebook: Optional[str]=None, pdf: bool=False, profile: Optional[str]=None) -> _Exported
```

Export this notebook to Word (and PDF through Word with ``pdf=True``), next to it.

**Save the notebook first (Ctrl+S)**: the export reads the saved file, with
the outputs as they were saved.  Put ``#| export: false`` on the cell that
calls this, so it is not part of the report.

<sub>line 265</sub>

<a id="mod-nbreport-inputs"></a>

### nbreport.inputs

`python/nbreport/nbreport/inputs.py`

Getting pictures and data into a report from the notebook itself.

Code runs in the notebook's folder, so these put files in ``images/`` and
``data/`` next to the notebook and give back the relative paths::

```text
#| label: fig:setup
#| caption: The test setup.
picture("setup")              # 1st run: saves the picture on the clipboard as images/setup.png

annotate("setup")             # draw arrows, text, blur … on it (the original is kept)

add_data()                    # pick files: copied into data/, their paths printed
add_data(r"C:\Users\me\Downloads\run3.csv")
```

| Name | What it does |
|---|---|
| [`InputError`](#nbreport-inputs-inputerror) | A picture or data file could not be read or added; the message is meant for the user. |
| [`_qt_app`](#nbreport-inputs-qt-app) | A Qt application for the clipboard and dialogs (also inside a Jupyter kernel). |
| [`_safe_name`](#nbreport-inputs-safe-name) | A picture name made safe as a Windows file name (forbidden characters become "_"; empty -> "picture"). |
| [`picture_path`](#nbreport-inputs-picture-path) | ``"setup"`` -> ``images/setup.png``; a name with a folder or extension is kept as it is. |
| [`clipboard_png`](#nbreport-inputs-clipboard-png) | The picture on the clipboard as PNG (None if there is none). |
| [`Picture`](#nbreport-inputs-picture) | A picture file of the report, shown as the cell's output (a figure in the export). |
| [`Picture.__init__`](#nbreport-inputs-picture-init) | A picture file of the report, shown in the notebook. *width*: display width in pixels; *note*: shown with it. |
| [`Picture.__repr__`](#nbreport-inputs-picture-repr) | "<Picture images/setup.png>" (text output; the export uses the image data, not this). |
| [`Picture._repr_mimebundle_`](#nbreport-inputs-picture-repr-mimebundle) | The picture as image/png or image/jpeg for the notebook (other formats are converted to PNG), with the display width as metadata. convert.py exports a code cell's image outputs as its figure. |
| [`_to_png`](#nbreport-inputs-to-png) | Convert picture bytes (GIF, BMP, WebP ...) to PNG with Qt. |
| [`_forget_annotations`](#nbreport-inputs-forget-annotations) | Delete a picture's annotation files (the .annot.json and the original copy) when the picture is replaced, so old drawings are not put on a new picture. |
| [`picture`](#nbreport-inputs-picture) | A picture of the report by name, saved in ``images/`` the first time. |
| [`annotate`](#nbreport-inputs-annotate) | Open the annotation editor on a picture of the report and show the result. |
| [`_exec_on_top`](#nbreport-inputs-exec-on-top) | Show a Qt dialog in front of VS Code and wait until it closes (the annotation window opened from a cell). |
| [`choose_files`](#nbreport-inputs-choose-files) | A file dialog (several files) from the notebook. |
| [`Added`](#nbreport-inputs-added) | The relative paths of added files (a list), shown as a short summary. |
| [`Added.__repr__`](#nbreport-inputs-added-repr) | The added files as text ("Added to the report: data/x.csv ..."). |
| [`add_data`](#nbreport-inputs-add-data) | Copy data files into ``data/`` (a file dialog when no path is given); returns their relative paths. |

<a id="nbreport-inputs-inputerror"></a>

#### `InputError`

```python
class InputError(ValueError)
```

A picture or data file could not be read or added; the message is meant for the user.

<sub>line 29</sub>

<a id="nbreport-inputs-qt-app"></a>

#### `_qt_app`

```python
_qt_app()
```

A Qt application for the clipboard and dialogs (also inside a Jupyter kernel).

*Called from:* [`clipboard_png`](#nbreport-inputs-clipboard-png), [`_to_png`](#nbreport-inputs-to-png), [`annotate`](#nbreport-inputs-annotate), [`choose_files`](#nbreport-inputs-choose-files)

<sub>line 34</sub>

<a id="nbreport-inputs-safe-name"></a>

#### `_safe_name`

```python
_safe_name(name: str) -> str
```

A picture name made safe as a Windows file name (forbidden characters become "_"; empty -> "picture").

*Called from:* [`picture_path`](#nbreport-inputs-picture-path)

<sub>line 45</sub>

<a id="nbreport-inputs-picture-path"></a>

#### `picture_path`

```python
picture_path(name: str, folder: str=IMAGES) -> str
```

``"setup"`` -> ``images/setup.png``; a name with a folder or extension is kept as it is.

*Called from:* [`picture`](#nbreport-inputs-picture), [`annotate`](#nbreport-inputs-annotate), [`nbreport.figures._find_picture`](#nbreport-figures-find-picture)

<sub>line 51</sub>

<a id="nbreport-inputs-clipboard-png"></a>

#### `clipboard_png`

```python
clipboard_png() -> Optional[bytes]
```

The picture on the clipboard as PNG (None if there is none).

*Called from:* [`picture`](#nbreport-inputs-picture)

<sub>line 61</sub>

<a id="nbreport-inputs-picture"></a>

#### `Picture`

```python
class Picture
```

A picture file of the report, shown as the cell's output (a figure in the export).

<sub>line 78</sub>

<a id="nbreport-inputs-picture-init"></a>

#### `Picture.__init__`

```python
__init__(self, path: str, width: Optional[int]=None, note: str='')
```

A picture file of the report, shown in the notebook. *width*: display width in pixels; *note*: shown
with it.

*Called from:* [`pyreport.export.docx_writer.ExportError.__init__`](#pyreport-export-docx-writer-exporterror-init)

<sub>line 81</sub>

<a id="nbreport-inputs-picture-repr"></a>

#### `Picture.__repr__`

```python
__repr__(self) -> str
```

"<Picture images/setup.png>" (text output; the export uses the image data, not this).

<sub>line 87</sub>

<a id="nbreport-inputs-picture-repr-mimebundle"></a>

#### `Picture._repr_mimebundle_`

```python
_repr_mimebundle_(self, include=None, exclude=None)
```

The picture as image/png or image/jpeg for the notebook (other formats are converted to PNG), with
the display width as metadata. convert.py exports a code cell's image outputs as its figure.

<sub>line 91</sub>

<a id="nbreport-inputs-to-png"></a>

#### `_to_png`

```python
_to_png(data: bytes) -> bytes
```

Convert picture bytes (GIF, BMP, WebP ...) to PNG with Qt.

*Called from:* [`Picture._repr_mimebundle_`](#nbreport-inputs-picture-repr-mimebundle), [`nbreport.figures._image_of`](#nbreport-figures-image-of), [`nbreport.figures.FigureGrid._src`](#nbreport-figures-figuregrid-src)

<sub>line 105</sub>

<a id="nbreport-inputs-forget-annotations"></a>

#### `_forget_annotations`

```python
_forget_annotations(path: str) -> None
```

Delete a picture's annotation files (the .annot.json and the original copy) when the picture is replaced, so
old drawings are not put on a new picture.

*Called from:* [`picture`](#nbreport-inputs-picture)

<sub>line 122</sub>

<a id="nbreport-inputs-picture"></a>

#### `picture`

```python
picture(name: str, source: Optional[str]=None, replace: bool=False, width: Optional[int]=None) -> Picture
```

A picture of the report by name, saved in ``images/`` the first time.

* the first run saves the picture on the **clipboard** (a screenshot:
  Win+Shift+S, or *Copy* in any program) as ``images/<name>.png``
* ``source=`` copies a picture file instead (``source=r"C:\photos\bench.jpg"``)
* later runs show the saved file, with its annotations
* ``replace=True`` takes the clipboard (or *source*) again, dropping old annotations
* ``width=`` the width in pixels in the notebook and the report

Give the cell ``#| label: fig:...`` and ``#| caption: ...`` to number it.

*Called from:* [`nbreport.__main__.main`](#nbreport-main-main)

<sub>line 133</sub>

<a id="nbreport-inputs-annotate"></a>

#### `annotate`

```python
annotate(name: str, width: Optional[int]=None) -> Picture
```

Open the annotation editor on a picture of the report and show the result.

Arrows, boxes, ellipses, pen, text, numbered markers, highlight, blur and
crop.  The original is kept beside the picture (``setup.orig.png``) and the
shapes stay editable (``setup.annot.json``); clearing all shapes restores
the original.  The window opens on top; the cell finishes when it closes.

*Called from:* [`nbreport.__main__.main`](#nbreport-main-main)

<sub>line 174</sub>

<a id="nbreport-inputs-exec-on-top"></a>

#### `_exec_on_top`

```python
_exec_on_top(dlg) -> int
```

Show a Qt dialog in front of VS Code and wait until it closes (the annotation window opened from a cell).

<sub>line 195</sub>

<a id="nbreport-inputs-choose-files"></a>

#### `choose_files`

```python
choose_files(title: str='Add data files to the report') -> List[str]
```

A file dialog (several files) from the notebook.

*Called from:* [`add_data`](#nbreport-inputs-add-data)

<sub>line 206</sub>

<a id="nbreport-inputs-added"></a>

#### `Added`

```python
class Added(list)
```

The relative paths of added files (a list), shown as a short summary.

<sub>line 217</sub>

<a id="nbreport-inputs-added-repr"></a>

#### `Added.__repr__`

```python
__repr__(self) -> str
```

The added files as text ("Added to the report: data/x.csv ...").

<sub>line 220</sub>

<a id="nbreport-inputs-add-data"></a>

#### `add_data`

```python
add_data(*paths: str, folder: str=DATA, replace: bool=False) -> Union[Added, str]
```

Copy data files into ``data/`` (a file dialog when no path is given); returns their relative paths.

A file already there with the same content is left as it is; one with
different content is only overwritten with ``replace=True``.

*Called from:* [`nbreport.__main__.main`](#nbreport-main-main)

<sub>line 227</sub>

<a id="mod-nbreport-figures"></a>

### nbreport.figures

`python/nbreport/nbreport/figures.py`

Captions under outputs, picture grids, tables and Excel ranges in the notebook.

Captions
    Once ``nbreport`` is imported, a code cell with option lines::

```text
    #| label: fig:gain
    #| caption: Measured gain versus frequency.

also shows its caption in the notebook: under the output for figures, above
it for tables (``tbl:`` labels), like the Word export.  With the VS Code
extension the caption reads "Figure 2: ..." with the live number.  The
caption output is only for the notebook: the export makes its own caption.

```
Picture grids
    ``figure_grid("setup", fig, "images/probe.jpg", cols=3, captions=[...])``
    shows pictures and matplotlib figures side by side with (a), (b), (c)
    sub-captions; in Word it becomes one numbered figure.  Refer to the whole
    grid with ``@fig:x`` and to one picture with ``@fig:x.a`` ("Figure 3a") or
    with its own label (``labels=["fig:front", ...]``).

Tables
    ``table(df)`` shows a DataFrame, a list of rows or a dict of columns as a
    table, and exports it as a real Word table in the template's table style.

Excel ranges
    ``read_range("data/lab.xlsx", "Limits")`` reads a named range, an Excel
    table or a range (``"Results!A1:D9"``) into a DataFrame.

| Name | What it does |
|---|---|
| [`_CellState`](#nbreport-figures-cellstate) | The ``#\|`` options of the cell that is running (set by the IPython hooks). |
| [`_CellState.__init__`](#nbreport-figures-cellstate-init) | The option lines (#\| label:, #\| caption: ...) of the cell that is running, read before it runs, and whether its caption was already shown above the output (tables). |
| [`current_options`](#nbreport-figures-current-options) | The ``#\|`` options of the cell running now ({} outside a notebook). |
| [`_exported`](#nbreport-figures-exported) | False if the cell has #\| export: false. |
| [`Caption`](#nbreport-figures-caption) | A caption shown in the notebook (not part of the export: the export writes its own). |
| [`Caption.__init__`](#nbreport-figures-caption-init) | A caption to show under (figures) or above (tables) a cell's output. |
| [`Caption.word`](#nbreport-figures-caption-word) | "Figure", "Table", "Equation" ... for the label's prefix (fig:, tbl:, eq:), or "". |
| [`Caption.__repr__`](#nbreport-figures-caption-repr) | "Figure (fig:gain): Measured gain." as text. |
| [`Caption._repr_mimebundle_`](#nbreport-figures-caption-repr-mimebundle) | The caption as HTML. With a label it starts with <nbr-cap label=...>, which the VS Code extension replaces with "Figure 2: " (the live number); without the extension the fallback text "Figure (fig:gain): " shows. Also stored under CAPTION_MIME so convert.py can recognise and drop it: the export writes its own caption. |
| [`inline_html`](#nbreport-figures-inline-html) | A caption's Markdown as HTML for the notebook: code, bold, italic, ==highlight==, and references (@fig:x) as <nbr-ref>, which the VS Code extension shows as "Figure 1" (the rest as text). |
| [`_show_caption`](#nbreport-figures-show-caption) | Display the Caption for a cell's options, if it has a label or caption. |
| [`_pre_run_cell`](#nbreport-figures-pre-run-cell) | IPython pre_run_cell hook (registered by install_captions): read the option lines of the cell about to run. Table captions (#\| label: tbl:...) are shown now, above the output, as in Word. |
| [`_post_run_cell`](#nbreport-figures-post-run-cell) | IPython post_run_cell hook: show the figure caption under the cell's output, unless it was shown above, the cell failed, or #\| captions: false / #\| show: none / #\| export: false. |
| [`install_captions`](#nbreport-figures-install-captions) | Show ``#\| caption:`` lines in the notebook from now on (done when nbreport is imported). |
| [`uninstall_captions`](#nbreport-figures-uninstall-captions) | Unregister the caption hooks from one IPython shell (or all), e.g. before installing them again. |
| [`GridError`](#nbreport-figures-griderror) | Bad input to figure_grid() (unknown picture, bad label, too many columns); the message is meant for the user. |
| [`_png_of_figure`](#nbreport-figures-png-of-figure) | A matplotlib figure as PNG bytes, and close it so the inline backend doesn't show it a second time below the grid. |
| [`_find_picture`](#nbreport-figures-find-picture) | The file for a picture name or path: "top" -> images/top.png (any picture extension), or the path itself if it exists. |
| [`_image_of`](#nbreport-figures-image-of) | {"path": ...} for a picture file, or {"png"/"jpeg": base64} for anything drawn here. |
| [`_sub_label`](#nbreport-figures-sub-label) | Check and normalise a sub-figure label: "gain" -> "fig:gain"; anything that isn't a fig: label is an error. |
| [`FigureGrid`](#nbreport-figures-figuregrid) | Pictures and plots side by side with (a), (b) … sub-captions; one numbered figure in Word. |
| [`FigureGrid.__init__`](#nbreport-figures-figuregrid-init) | The pictures (each {path or data, caption, label}) and the number of columns. |
| [`FigureGrid.__repr__`](#nbreport-figures-figuregrid-repr) | "<FigureGrid 3 pictures in 3 columns>". |
| [`FigureGrid._src`](#nbreport-figures-figuregrid-src) | (mime type, base64 data) of one grid picture, read from its file or taken from the bytes it holds. |
| [`FigureGrid._repr_mimebundle_`](#nbreport-figures-figuregrid-repr-mimebundle) | The grid as HTML (pictures with (a), (b) ... sub-captions; the tooltip says how to refer to each) and as JSON under GRID_MIME, which convert.py turns into a ::: grid directive. Warns if sub-figures have labels but the cell has no #\| label: fig:.... |
| [`figure_grid`](#nbreport-figures-figure-grid) | Pictures and matplotlib figures in a grid: one numbered figure with (a), (b) … sub-figures. |
| [`_cell_text`](#nbreport-figures-cell-text) | One table value as text: *fmt* (a format string or function) if given, floats with 6 significant digits, dates without a zero time, None/NaN as empty. |
| [`_is_number`](#nbreport-figures-is-number) | True for Python and numpy numbers (not bools): such columns are right-aligned. |
| [`Table`](#nbreport-figures-table) | A table: shown here, a Word table (in the template's table style) in the export. |
| [`Table.__init__`](#nbreport-figures-table-init) | The header, the rows as text, and which columns are numeric. |
| [`Table.__repr__`](#nbreport-figures-table-repr) | The table as aligned plain text. |
| [`Table._repr_mimebundle_`](#nbreport-figures-table-repr-mimebundle) | The table as HTML for the notebook and as JSON under TABLE_MIME; convert.py makes a Word table from the JSON. |
| [`Table.to_dataframe`](#nbreport-figures-table-to-dataframe) | The table back as a pandas DataFrame (all values are text). |
| [`table`](#nbreport-figures-table) | A DataFrame, a list of rows (the first row is the header) or a dict of columns as a table. |
| [`read_range`](#nbreport-figures-read-range) | A range of a workbook as a DataFrame: a **named range**, an **Excel table** or an address. |

<a id="nbreport-figures-cellstate"></a>

#### `_CellState`

```python
class _CellState
```

The ``#|`` options of the cell that is running (set by the IPython hooks).

<sub>line 56</sub>

<a id="nbreport-figures-cellstate-init"></a>

#### `_CellState.__init__`

```python
__init__(self) -> None
```

The option lines (#| label:, #| caption: ...) of the cell that is running, read before it runs, and
whether its caption was already shown above the output (tables).

*Called from:* [`pyreport.export.docx_writer.ExportError.__init__`](#pyreport-export-docx-writer-exporterror-init)

<sub>line 59</sub>

<a id="nbreport-figures-current-options"></a>

#### `current_options`

```python
current_options() -> Dict[str, str]
```

The ``#|`` options of the cell running now ({} outside a notebook).

*Called from:* [`FigureGrid._repr_mimebundle_`](#nbreport-figures-figuregrid-repr-mimebundle)

<sub>line 71</sub>

<a id="nbreport-figures-exported"></a>

#### `_exported`

```python
_exported(opts: Dict[str, str]) -> bool
```

False if the cell has #| export: false.

*Called from:* [`_pre_run_cell`](#nbreport-figures-pre-run-cell), [`_post_run_cell`](#nbreport-figures-post-run-cell)

<sub>line 76</sub>

<a id="nbreport-figures-caption"></a>

#### `Caption`

```python
class Caption
```

A caption shown in the notebook (not part of the export: the export writes its own).

<sub>line 81</sub>

<a id="nbreport-figures-caption-init"></a>

#### `Caption.__init__`

```python
__init__(self, label: Optional[str], caption: str)
```

A caption to show under (figures) or above (tables) a cell's output.

*Called from:* [`pyreport.export.docx_writer.ExportError.__init__`](#pyreport-export-docx-writer-exporterror-init)

<sub>line 84</sub>

<a id="nbreport-figures-caption-word"></a>

#### `Caption.word`

```python
word(self) -> str
```

"Figure", "Table", "Equation" ... for the label's prefix (fig:, tbl:, eq:), or "".

*Called from:* [`Caption.__repr__`](#nbreport-figures-caption-repr), [`Caption._repr_mimebundle_`](#nbreport-figures-caption-repr-mimebundle)

<sub>line 88</sub>

<a id="nbreport-figures-caption-repr"></a>

#### `Caption.__repr__`

```python
__repr__(self) -> str
```

"Figure (fig:gain): Measured gain." as text.

<sub>line 93</sub>

<a id="nbreport-figures-caption-repr-mimebundle"></a>

#### `Caption._repr_mimebundle_`

```python
_repr_mimebundle_(self, include=None, exclude=None)
```

The caption as HTML. With a label it starts with <nbr-cap label=...>, which the VS Code extension
replaces with "Figure 2: " (the live number); without the extension the fallback text "Figure
(fig:gain): " shows. Also stored under CAPTION_MIME so convert.py can recognise and drop it: the
export writes its own caption.

<sub>line 98</sub>

<a id="nbreport-figures-inline-html"></a>

#### `inline_html`

```python
inline_html(text: str) -> str
```

A caption's Markdown as HTML for the notebook: code, bold, italic, ==highlight==, and references
(@fig:x) as <nbr-ref>, which the VS Code extension shows as "Figure 1" (the rest as text).

*Called from:* [`Caption._repr_mimebundle_`](#nbreport-figures-caption-repr-mimebundle)

<sub>line 127</sub>

<a id="nbreport-figures-show-caption"></a>

#### `_show_caption`

```python
_show_caption(opts: Dict[str, str]) -> None
```

Display the Caption for a cell's options, if it has a label or caption.

*Called from:* [`_pre_run_cell`](#nbreport-figures-pre-run-cell), [`_post_run_cell`](#nbreport-figures-post-run-cell)

<sub>line 140</sub>

<a id="nbreport-figures-pre-run-cell"></a>

#### `_pre_run_cell`

```python
_pre_run_cell(info=None) -> None
```

IPython pre_run_cell hook (registered by install_captions): read the option lines of the cell about to run.
Table captions (#| label: tbl:...) are shown now, above the output, as in Word.

<sub>line 150</sub>

<a id="nbreport-figures-post-run-cell"></a>

#### `_post_run_cell`

```python
_post_run_cell(result=None) -> None
```

IPython post_run_cell hook: show the figure caption under the cell's output, unless it was shown above, the
cell failed, or #| captions: false / #| show: none / #| export: false.

<sub>line 170</sub>

<a id="nbreport-figures-install-captions"></a>

#### `install_captions`

```python
install_captions(ip=None) -> bool
```

Show ``#| caption:`` lines in the notebook from now on (done when nbreport is imported).

*Called from:* [`nbreport.load_ipython_extension`](#nbreport-load-ipython-extension)

<sub>line 185</sub>

<a id="nbreport-figures-uninstall-captions"></a>

#### `uninstall_captions`

```python
uninstall_captions(ip=None) -> None
```

Unregister the caption hooks from one IPython shell (or all), e.g. before installing them again.

<sub>line 203</sub>

<a id="nbreport-figures-griderror"></a>

#### `GridError`

```python
class GridError(ValueError)
```

Bad input to figure_grid() (unknown picture, bad label, too many columns); the message is meant for the
user.

<sub>line 217</sub>

<a id="nbreport-figures-png-of-figure"></a>

#### `_png_of_figure`

```python
_png_of_figure(fig: Any, dpi: int) -> bytes
```

A matplotlib figure as PNG bytes, and close it so the inline backend doesn't show it a second time below the
grid.

*Called from:* [`_image_of`](#nbreport-figures-image-of)

<sub>line 224</sub>

<a id="nbreport-figures-find-picture"></a>

#### `_find_picture`

```python
_find_picture(name: str) -> str
```

The file for a picture name or path: "top" -> images/top.png (any picture extension), or the path itself if
it exists.

*Called from:* [`_image_of`](#nbreport-figures-image-of)

<sub>line 239</sub>

<a id="nbreport-figures-image-of"></a>

#### `_image_of`

```python
_image_of(item: Any, dpi: int) -> Dict[str, Any]
```

{"path": ...} for a picture file, or {"png"/"jpeg": base64} for anything drawn here.

*Called from:* [`figure_grid`](#nbreport-figures-figure-grid)

<sub>line 257</sub>

<a id="nbreport-figures-sub-label"></a>

#### `_sub_label`

```python
_sub_label(label: Optional[str]) -> Optional[str]
```

Check and normalise a sub-figure label: "gain" -> "fig:gain"; anything that isn't a fig: label is an error.

*Called from:* [`figure_grid`](#nbreport-figures-figure-grid)

<sub>line 286</sub>

<a id="nbreport-figures-figuregrid"></a>

#### `FigureGrid`

```python
class FigureGrid
```

Pictures and plots side by side with (a), (b) … sub-captions; one numbered figure in Word.

<sub>line 301</sub>

<a id="nbreport-figures-figuregrid-init"></a>

#### `FigureGrid.__init__`

```python
__init__(self, images: List[Dict[str, Any]], cols: int)
```

The pictures (each {path or data, caption, label}) and the number of columns.

*Called from:* [`pyreport.export.docx_writer.ExportError.__init__`](#pyreport-export-docx-writer-exporterror-init)

<sub>line 304</sub>

<a id="nbreport-figures-figuregrid-repr"></a>

#### `FigureGrid.__repr__`

```python
__repr__(self) -> str
```

"<FigureGrid 3 pictures in 3 columns>".

<sub>line 308</sub>

<a id="nbreport-figures-figuregrid-src"></a>

#### `FigureGrid._src`

```python
_src(self, im: Dict[str, Any]) -> Tuple[str, str]
```

(mime type, base64 data) of one grid picture, read from its file or taken from the bytes it holds.

*Called from:* [`FigureGrid._repr_mimebundle_`](#nbreport-figures-figuregrid-repr-mimebundle)

<sub>line 312</sub>

<a id="nbreport-figures-figuregrid-repr-mimebundle"></a>

#### `FigureGrid._repr_mimebundle_`

```python
_repr_mimebundle_(self, include=None, exclude=None)
```

The grid as HTML (pictures with (a), (b) ... sub-captions; the tooltip says how to refer to each)
and as JSON under GRID_MIME, which convert.py turns into a ::: grid directive. Warns if sub-figures
have labels but the cell has no #| label: fig:....

<sub>line 325</sub>

<a id="nbreport-figures-figure-grid"></a>

#### `figure_grid`

```python
figure_grid(*items: Any, cols: Optional[int]=None, captions: Optional[Sequence[str]]=None, labels: Optional[Sequence[Optional[str]]]=None, dpi: int=200) -> FigureGrid
```

Pictures and matplotlib figures in a grid: one numbered figure with (a), (b) … sub-figures.

Each item is a picture of the report (``"setup"`` -> ``images/setup.png``),
a file path, a :func:`picture`, a matplotlib figure (or axes), PNG/JPEG
bytes or a PIL image; or a tuple ``(item, "sub-caption")`` /
``(item, "sub-caption", "fig:sub-label")``.  A single list of items works too.

* ``cols`` -- pictures per row (1 to 6; default: up to 3)
* ``captions`` -- the sub-captions, in order (instead of tuples)
* ``labels`` -- labels of the sub-figures (``"fig:front"``; ``"front"`` is
  short for that) to refer to one picture with ``@fig:front`` ("Figure 3a").
  ``@fig:grid.a``, ``@fig:grid.b`` … always work.

The caption and label of the **whole** figure are the cell's option lines::

```text
#| label: fig:board
#| caption: The board, top and bottom, and its gain.
figure_grid(("top", "Top side"), ("bottom", "Bottom side"), (fig, "Gain"), cols=3)
```

<sub>line 358</sub>

<a id="nbreport-figures-cell-text"></a>

#### `_cell_text`

```python
_cell_text(v: Any, fmt: Any) -> str
```

One table value as text: *fmt* (a format string or function) if given, floats with 6 significant digits,
dates without a zero time, None/NaN as empty.

*Called from:* [`table`](#nbreport-figures-table), [`pyreport.model.measure.header_texts`](#pyreport-model-measure-header-texts), [`pyreport.model.measure.table_values`](#pyreport-model-measure-table-values)

<sub>line 413</sub>

<a id="nbreport-figures-is-number"></a>

#### `_is_number`

```python
_is_number(v: Any) -> bool
```

True for Python and numpy numbers (not bools): such columns are right-aligned.

*Called from:* [`table`](#nbreport-figures-table)

<sub>line 437</sub>

<a id="nbreport-figures-table"></a>

#### `Table`

```python
class Table
```

A table: shown here, a Word table (in the template's table style) in the export.

<sub>line 443</sub>

<a id="nbreport-figures-table-init"></a>

#### `Table.__init__`

```python
__init__(self, columns: List[str], rows: List[List[str]], numeric: List[bool])
```

The header, the rows as text, and which columns are numeric.

*Called from:* [`pyreport.export.docx_writer.ExportError.__init__`](#pyreport-export-docx-writer-exporterror-init)

<sub>line 446</sub>

<a id="nbreport-figures-table-repr"></a>

#### `Table.__repr__`

```python
__repr__(self) -> str
```

The table as aligned plain text.

<sub>line 450</sub>

<a id="nbreport-figures-table-repr-mimebundle"></a>

#### `Table._repr_mimebundle_`

```python
_repr_mimebundle_(self, include=None, exclude=None)
```

The table as HTML for the notebook and as JSON under TABLE_MIME; convert.py makes a Word table from
the JSON.

<sub>line 457</sub>

<a id="nbreport-figures-table-to-dataframe"></a>

#### `Table.to_dataframe`

```python
to_dataframe(self)
```

The table back as a pandas DataFrame (all values are text).

<sub>line 469</sub>

<a id="nbreport-figures-table"></a>

#### `table`

```python
table(data: Any, index: Optional[bool]=None, fmt: Any=None, columns: Optional[Sequence[str]]=None) -> Table
```

A DataFrame, a list of rows (the first row is the header) or a dict of columns as a table.

* ``index`` -- show a DataFrame's index as the first column (default: when
  it is not just 0, 1, 2 …)
* ``fmt`` -- how numbers are written: a format (``"{:.2f}"``), a function,
  or a dict ``{column: format}``; default: up to 6 significant digits
* ``columns`` -- other column titles (with ``index``, the index title may be left out)

A ``fmt`` dict may name a column by its old or its new title.

Number and caption it with the cell's option lines::

```text
#| label: tbl:limits
#| caption: The limits from the datasheet.
table(limits, fmt={"Max": "{:.1f}"})

```
In Word it is a real table in the template's table style, not a picture.

*Called from:* [`pyreport.model.markdown_in._Converter.block`](#pyreport-model-markdown-in-converter-block), [`pyreport.model.markdown_out._Blocks.block`](#pyreport-model-markdown-out-blocks-block), [`pyreport.export.docx_writer.DocxWriter.block`](#pyreport-export-docx-writer-docxwriter-block), [`pyreport.export.docx_writer.DocxWriter.outputs`](#pyreport-export-docx-writer-docxwriter-outputs)

<sub>line 476</sub>

<a id="nbreport-figures-read-range"></a>

#### `read_range`

```python
read_range(path: str, range: Optional[str]=None, header: bool=True, index_col: Any=None)
```

A range of a workbook as a DataFrame: a **named range**, an **Excel table** or an address.

::

```text
limits = read_range("data/lab.xlsx", "Limits")             # a named range (or table) of the workbook
raw = read_range("data/lab.xlsx", "Raw data!A1:B30")       # a range of a sheet
local = read_range("data/lab.xlsx", "Results!LocalName")   # a name that belongs to one sheet

```
* ``header`` -- the first row holds the column titles (default); ``False``: columns 0, 1, 2 …
* ``index_col`` -- a column (title or number) to use as the index

Works for ``.xlsx``/``.xlsm`` workbooks.  Values are the ones
saved in the workbook (save it in Excel first; nothing is recalculated).
To show the range formatted as in Excel, use ``sheet(path, range)``.

<sub>line 538</sub>

---

## nbreport: notebook to Word

<a id="mod-nbreport-convert"></a>

### nbreport.convert

`python/nbreport/nbreport/convert.py`

A report notebook (and its folder) as a PyReport document, for PyReport's Word/PDF export.

The notebook is read as plain JSON (nbformat 4).  Its cells become one
PyReport Markdown document:

* a **raw cell at the top** that starts with ``---`` is the front matter
  (title, docno, revision, author, approver, date, revisions, ...)
* **markdown cells** are PyReport Markdown as they are: labels ``{#sec:x}``,
  cross-references ``@fig:x``, citations, ``$$ ... $$ {#eq:x}``.  A paragraph
  that is only a picture becomes a figure: its alt text is the caption::

```text
  ![The test setup.](images/setup.png){#fig:setup width=60%}

```
  Pictures are files relative to the notebook (``images/...``) or pasted
  attachments (``attachment:image.png``)
* **code cells** export their outputs (plots, tables, printed text, LaTeX),
  numbered and captioned with option lines at the top of the cell::

```text
  #| label: fig:gain
  #| caption: Measured gain versus frequency.
  #| show: output            (output | code+output | code | none)

```
  ``#| export: false`` leaves a cell out.  Cells without outputs export
  nothing unless they show their code.
* outputs of :func:`nbreport.measurement_table` become measurement tables
  (PASS/FAIL shading and summary in Word), outputs of :func:`nbreport.sheet`
  become sheet figures (a native Word table or a picture of an Excel
  range or chart), outputs of :func:`nbreport.figure_grid` become
  grid figures (sub-figures (a), (b) …; ``@fig:x.a`` or the sub-figure's own
  label refers to one) and outputs of :func:`nbreport.table` Word tables.
* a pipe table in a markdown cell with a paragraph ``Table: Caption. {#tbl:x}``
  right before or after it becomes a numbered table.
* the captions nbreport shows in the notebook (under outputs) are left out:
  the export writes its own.
* citations ``[@key]`` / ``@key`` are numbered [1], [2] … from the reference
  list (``references:`` in the front matter or a ``references.yaml``/``.bib``
  file next to the notebook; see :mod:`nbreport.references`).  The list is
  printed where a ``::: bibliography`` block stands (with a heading in front of
  it when there is none), or at the end (before the appendices) if the report
  cites something and has no such block.
* ``::: appendices`` (closed by ``:::``) starts the appendices: the following
  level-1 headings are "Appendix A", "Appendix B" …

Everything the notebook refers to is read from its folder; paths are always
relative to the notebook.  Nothing is executed here: the outputs are the ones
saved in the notebook (run it in VS Code first).

| Name | What it does |
|---|---|
| [`NotebookError`](#nbreport-convert-notebookerror) | The notebook can't be read or converted; the message is meant for the user. |
| [`Converted`](#nbreport-convert-converted) | The result of convert(): the PyReport bundle (document, pictures, outputs, workbooks, reference library), the PyReport Markdown it was parsed from (useful for debugging), and the warnings. |
| [`_text`](#nbreport-convert-text) | A notebook cell's source as one string (nbformat stores it as a list of lines or a string). |
| [`read_notebook`](#nbreport-convert-read-notebook) | Read a .ipynb file as JSON; NotebookError if it isn't a Jupyter notebook in format 4. |
| [`front_matter`](#nbreport-convert-front-matter) | The YAML front matter of a notebook (the raw cell at the top), or {}. |
| [`_with_bibliography`](#nbreport-convert-with-bibliography) | A heading before ``::: bibliography`` (unless one is there); the block itself if it is missing. |
| [`cell_options`](#nbreport-convert-cell-options) | ``#\| key: value`` lines at the top of a code cell, and the code without them. |
| [`_cell_id`](#nbreport-convert-cell-id) | A stable id for a code cell without a label ("_" + 8 hex digits from the cell id and position); it names the cell's outputs in the bundle. |
| [`_md_escape_cell`](#nbreport-convert-md-escape-cell) | Text for a Markdown table cell: backslashes and "\|" escaped, line breaks replaced by spaces. |
| [`_md_text`](#nbreport-convert-md-text) | Plain text for a Markdown table cell or picture caption: nothing in it is read as Markdown. |
| [`_is_pipe_table`](#nbreport-convert-is-pipe-table) | True if a paragraph is a Markdown pipe table (a header row and a ---\|--- rule). |
| [`_Converter`](#nbreport-convert-converter) | Converts one notebook. convert() goes through the cells: Markdown cells are kept (pictures become figure directives, sub-figure aliases are resolved), code cells become a code block plus their stored outputs, or a directive (table, grid, measurement, sheet) for nbreport's own outputs. The parts are joined into PyReport Markdown and parsed into the bundle's document. |
| [`_Converter.__init__`](#nbreport-convert-converter-init) | Start an empty bundle for the notebook at *nb_path*. *bibliography_heading* is the heading put in front of the reference list (from the template profile; None: no heading). |
| [`_Converter._picture`](#nbreport-convert-converter-picture) | ``asset:<id>`` for a picture file or attachment, or None (with a warning). |
| [`_Converter._apply_aliases`](#nbreport-convert-converter-apply-aliases) | Rewrite references to sub-figure labels (@fig:gain) as their place in the grid (@fig:board.c), which is what PyReport numbers. |
| [`_Converter._apply_aliases.sub`](#nbreport-convert-converter-apply-aliases-sub) | Replace one @label match if it is an alias; keep trailing punctuation. |
| [`_Converter._table_captions`](#nbreport-convert-converter-table-captions) | ``Table: Caption {#tbl:x}`` next to a pipe table -> a ``::: table`` directive. |
| [`_Converter.markdown_cell`](#nbreport-convert-converter-markdown-cell) | Add a Markdown cell to the report. A picture alone in its paragraph (![Caption](a.png){#fig:x width=70%}) becomes a ::: figure directive with the picture stored in the bundle; pictures inside text become inline pictures; "Table: ..." captions next to tables are kept with their table; fenced code and code spans are left alone. |
| [`_Converter._markdown_labels`](#nbreport-convert-converter-markdown-labels) | Note the labels a Markdown cell sets ({#fig:x}), so a code cell can't take them over, and warn about attributes that try to be a label but aren't one ({#Fig:x}, {#fig:with space}): Markdown would ignore them without a word, and references to them would be read as citations. |
| [`_Converter._outputs`](#nbreport-convert-converter-outputs) | (PyReport output items, blobs, special nbreport outputs). |
| [`_Converter._measurement`](#nbreport-convert-converter-measurement) | Write a measurement_table() output as a ::: measurement directive (a pipe table with roles, sign-off values and the caption). |
| [`_Converter._sheet`](#nbreport-convert-converter-sheet) | Write a sheet() output as a ::: sheet directive, storing the workbook in the bundle (Excel; out of scope). |
| [`_Converter._grid`](#nbreport-convert-converter-grid) | Write a figure_grid() output as a ::: grid directive: the pictures (stored in the bundle) with their sub-captions, the number of columns, the cell's label and caption. |
| [`_Converter._table`](#nbreport-convert-converter-table) | Write a table() output as a ::: table directive (a pipe table and the caption). |
| [`_Converter._collect_aliases`](#nbreport-convert-converter-collect-aliases) | Sub-figure labels of picture grids: ``fig:front`` -> ``fig:board.a``. |
| [`_Converter._excel_charts`](#nbreport-convert-converter-excel-charts) | Have Excel draw the charts of an .xlsx workbook as pictures, once, if Excel is installed (out of scope). |
| [`_Converter.code_cell`](#nbreport-convert-converter-code-cell) | Add a code cell. Skipped with #\| export: false or the tag remove-cell. nbreport outputs (measurement table, grid, table, sheet) become directives with the cell's label and caption. Otherwise the code becomes a fenced block with the label (or a generated id), show and caption, and the stored outputs go into the bundle under that id; cells without outputs are left out unless #\| show: code. |
| [`_Converter.convert`](#nbreport-convert-converter-convert) | Convert the whole notebook: front matter from the first raw cell, then every cell, then the reference list (references.load) and, if there are citations or ::: bibliography, the bibliography with its heading. Returns Converted. |
| [`_Converter._parse`](#nbreport-convert-converter-parse) | Parse front matter + body as PyReport Markdown into the bundle's document (ReportDocument.from_markdown); NotebookError if it can't be read. |
| [`_Converter._cites`](#nbreport-convert-converter-cites) | True if the document contains a citation. |
| [`convert`](#nbreport-convert-convert) | The notebook as a PyReport bundle (document, pictures, outputs, workbooks, reference list). |
| [`html_table`](#nbreport-convert-html-table) | A pandas DataFrame's HTML output as a PyReport table item (columns, index, rows). |
| [`html_paragraphs`](#nbreport-convert-html-paragraphs) | HTML output (not a table) as paragraphs of PyReport inline nodes: block elements (p, div, li, headings ...) and <br> start a new paragraph; b/strong, i/em, code, u, s, mark and links keep their formatting; scripts and styles are left out. |
| [`html_paragraphs.new_para`](#nbreport-convert-html-paragraphs-new-para) | Start a new paragraph (unless the current one is still empty). |
| [`html_paragraphs.add`](#nbreport-convert-html-paragraphs-add) | Add text with *marks* to the current paragraph, white space collapsed as a browser shows it. |
| [`html_paragraphs.visit`](#nbreport-convert-html-paragraphs-visit) | Add an element's text and its children's, with the formatting its tag adds. |
| [`html_output`](#nbreport-convert-html-output) | Rich HTML output that is not a DataFrame (IPython.display.HTML, a Styler, an object's _repr_html_) as a PyReport output item: its table as a table, else its text as paragraphs (``{"type": "text", "text", "paragraphs"}``; the text alone for anything that only reads text). None if it has no text. |

<a id="nbreport-convert-notebookerror"></a>

#### `NotebookError`

```python
class NotebookError(ValueError)
```

The notebook can't be read or converted; the message is meant for the user.

<sub>line 85</sub>

<a id="nbreport-convert-converted"></a>

#### `Converted`

```python
class Converted
```

The result of convert(): the PyReport bundle (document, pictures, outputs, workbooks, reference library),
the PyReport Markdown it was parsed from (useful for debugging), and the warnings.

<sub>line 91</sub>

<a id="nbreport-convert-text"></a>

#### `_text`

```python
_text(source: Any) -> str
```

A notebook cell's source as one string (nbformat stores it as a list of lines or a string).

*Called from:* [`front_matter`](#nbreport-convert-front-matter), [`_Converter.markdown_cell`](#nbreport-convert-converter-markdown-cell), [`_Converter._outputs`](#nbreport-convert-converter-outputs), [`_Converter._collect_aliases`](#nbreport-convert-converter-collect-aliases), [`_Converter.code_cell`](#nbreport-convert-converter-code-cell), [`_Converter.convert`](#nbreport-convert-converter-convert)

<sub>line 100</sub>

<a id="nbreport-convert-read-notebook"></a>

#### `read_notebook`

```python
read_notebook(path: str) -> Dict[str, Any]
```

Read a .ipynb file as JSON; NotebookError if it isn't a Jupyter notebook in format 4.

*Called from:* [`_Converter.convert`](#nbreport-convert-converter-convert), [`nbreport.references.notebook_references`](#nbreport-references-notebook-references), [`nbreport.export.export`](#nbreport-export-export)

<sub>line 105</sub>

<a id="nbreport-convert-front-matter"></a>

#### `front_matter`

```python
front_matter(nb: Dict[str, Any]) -> Dict[str, Any]
```

The YAML front matter of a notebook (the raw cell at the top), or {}.

*Called from:* [`_Converter.convert`](#nbreport-convert-converter-convert), [`nbreport.references.notebook_references`](#nbreport-references-notebook-references), [`nbreport.export.export`](#nbreport-export-export)

<sub>line 122</sub>

<a id="nbreport-convert-with-bibliography"></a>

#### `_with_bibliography`

```python
_with_bibliography(body: str, heading: Optional[str]) -> str
```

A heading before ``::: bibliography`` (unless one is there); the block itself if it is missing.

*Called from:* [`_Converter.convert`](#nbreport-convert-converter-convert)

<sub>line 145</sub>

<a id="nbreport-convert-cell-options"></a>

#### `cell_options`

```python
cell_options(code: str) -> Tuple[Dict[str, str], str]
```

``#| key: value`` lines at the top of a code cell, and the code without them.

*Called from:* [`nbreport.figures._pre_run_cell`](#nbreport-figures-pre-run-cell), [`_Converter._collect_aliases`](#nbreport-convert-converter-collect-aliases), [`_Converter.code_cell`](#nbreport-convert-converter-code-cell)

<sub>line 163</sub>

<a id="nbreport-convert-cell-id"></a>

#### `_cell_id`

```python
_cell_id(cell: Dict[str, Any], index: int) -> str
```

A stable id for a code cell without a label ("_" + 8 hex digits from the cell id and position); it names the
cell's outputs in the bundle.

*Called from:* [`_Converter.code_cell`](#nbreport-convert-converter-code-cell)

<sub>line 180</sub>

<a id="nbreport-convert-md-escape-cell"></a>

#### `_md_escape_cell`

```python
_md_escape_cell(text: str) -> str
```

Text for a Markdown table cell: backslashes and "|" escaped, line breaks replaced by spaces.

*Called from:* [`_Converter._measurement`](#nbreport-convert-converter-measurement)

<sub>line 188</sub>

<a id="nbreport-convert-md-text"></a>

#### `_md_text`

```python
_md_text(text: str) -> str
```

Plain text for a Markdown table cell or picture caption: nothing in it is read as Markdown.

*Called from:* [`_Converter._grid`](#nbreport-convert-converter-grid), [`_Converter._table`](#nbreport-convert-converter-table)

<sub>line 197</sub>

<a id="nbreport-convert-is-pipe-table"></a>

#### `_is_pipe_table`

```python
_is_pipe_table(para: str) -> bool
```

True if a paragraph is a Markdown pipe table (a header row and a ---|--- rule).

*Called from:* [`_Converter._table_captions`](#nbreport-convert-converter-table-captions)

<sub>line 202</sub>

<a id="nbreport-convert-converter"></a>

#### `_Converter`

```python
class _Converter
```

Converts one notebook. convert() goes through the cells: Markdown cells are kept (pictures become figure
directives, sub-figure aliases are resolved), code cells become a code block plus their stored outputs, or a
directive (table, grid, measurement, sheet) for nbreport's own outputs. The parts are joined into PyReport
Markdown and parsed into the bundle's document.

<sub>line 208</sub>

<a id="nbreport-convert-converter-init"></a>

#### `_Converter.__init__`

```python
__init__(self, nb_path: str, bibliography_heading: Optional[str]='References')
```

Start an empty bundle for the notebook at *nb_path*. *bibliography_heading* is the heading put in
front of the reference list (from the template profile; None: no heading).

*Called from:* [`pyreport.export.docx_writer.ExportError.__init__`](#pyreport-export-docx-writer-exporterror-init)

<sub>line 214</sub>

<a id="nbreport-convert-converter-picture"></a>

#### `_Converter._picture`

```python
_picture(self, src: str, cell: Dict[str, Any]) -> Optional[str]
```

``asset:<id>`` for a picture file or attachment, or None (with a warning).

*Called from:* [`_Converter.markdown_cell`](#nbreport-convert-converter-markdown-cell), [`_Converter._grid`](#nbreport-convert-converter-grid)

<sub>line 233</sub>

<a id="nbreport-convert-converter-apply-aliases"></a>

#### `_Converter._apply_aliases`

```python
_apply_aliases(self, text: str) -> str
```

Rewrite references to sub-figure labels (@fig:gain) as their place in the grid (@fig:board.c), which
is what PyReport numbers.

*Called from:* [`_Converter.markdown_cell`](#nbreport-convert-converter-markdown-cell)

<sub>line 264</sub>

<a id="nbreport-convert-converter-apply-aliases-sub"></a>

#### `_Converter._apply_aliases.sub`

```python
sub(m)
```

Replace one @label match if it is an alias; keep trailing punctuation.

*Called from:* [`nbreport.inputs._safe_name`](#nbreport-inputs-safe-name), [`nbreport.figures.inline_html`](#nbreport-figures-inline-html), [`_Converter._apply_aliases`](#nbreport-convert-converter-apply-aliases), [`_Converter.markdown_cell`](#nbreport-convert-converter-markdown-cell), [`_Converter._markdown_labels`](#nbreport-convert-converter-markdown-labels), [`html_paragraphs`](#nbreport-convert-html-paragraphs), [`html_paragraphs.add`](#nbreport-convert-html-paragraphs-add), [`nbreport.wordtemplate._property_key`](#nbreport-wordtemplate-property-key), [`nbreport.files.new_report`](#nbreport-files-new-report), [`pyreport.model.markdown_in._unescape`](#pyreport-model-markdown-in-unescape), [`pyreport.model.markdown_out._Inline.node`](#pyreport-model-markdown-out-inline-node), [`pyreport.model.markdown_out._dest`](#pyreport-model-markdown-out-dest), [`pyreport.model.structure.reference_text`](#pyreport-model-structure-reference-text), [`pyreport.model.bibtex.latex_to_text`](#pyreport-model-bibtex-latex-to-text), [`pyreport.export.profile.list_field`](#pyreport-export-profile-list-field), [`pyreport.export.profile._norm`](#pyreport-export-profile-norm), [`pyreport.export.docx_writer.DocxWriter.appendix_num_id`](#pyreport-export-docx-writer-docxwriter-appendix-num-id)

<sub>line 271</sub>

<a id="nbreport-convert-converter-table-captions"></a>

#### `_Converter._table_captions`

```python
_table_captions(paras: List[str]) -> List[str]
```

``Table: Caption {#tbl:x}`` next to a pipe table -> a ``::: table`` directive.

*Called from:* [`_Converter.markdown_cell`](#nbreport-convert-converter-markdown-cell)

<sub>line 282</sub>

<a id="nbreport-convert-converter-markdown-cell"></a>

#### `_Converter.markdown_cell`

```python
markdown_cell(self, cell: Dict[str, Any], index: int=0) -> None
```

Add a Markdown cell to the report. A picture alone in its paragraph (![Caption](a.png){#fig:x
width=70%}) becomes a ::: figure directive with the picture stored in the bundle; pictures inside
text become inline pictures; "Table: ..." captions next to tables are kept with their table; fenced
code and code spans are left alone.

*Called from:* [`_Converter.convert`](#nbreport-convert-converter-convert)

<sub>line 305</sub>

<a id="nbreport-convert-converter-markdown-labels"></a>

#### `_Converter._markdown_labels`

```python
_markdown_labels(self, text: str, index: int) -> None
```

Note the labels a Markdown cell sets ({#fig:x}), so a code cell can't take them over, and warn about
attributes that try to be a label but aren't one ({#Fig:x}, {#fig:with space}): Markdown would ignore
them without a word, and references to them would be read as citations.

*Called from:* [`_Converter.markdown_cell`](#nbreport-convert-converter-markdown-cell)

<sub>line 349</sub>

<a id="nbreport-convert-converter-outputs"></a>

#### `_Converter._outputs`

```python
_outputs(self, cell: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], List[bytes], List[Dict[str, Any]]]
```

(PyReport output items, blobs, special nbreport outputs).

*Called from:* [`_Converter.code_cell`](#nbreport-convert-converter-code-cell)

<sub>line 371</sub>

<a id="nbreport-convert-converter-measurement"></a>

#### `_Converter._measurement`

```python
_measurement(self, spec: Dict[str, Any], label: Optional[str], caption: str) -> None
```

Write a measurement_table() output as a ::: measurement directive (a pipe table with roles, sign-off
values and the caption).

*Called from:* [`_Converter.code_cell`](#nbreport-convert-converter-code-cell)

<sub>line 430</sub>

<a id="nbreport-convert-converter-sheet"></a>

#### `_Converter._sheet`

```python
_sheet(self, spec: Dict[str, Any], label: Optional[str], caption: str) -> None
```

Write a sheet() output as a ::: sheet directive, storing the workbook in the bundle (Excel;
out of scope).

*Called from:* [`_Converter.code_cell`](#nbreport-convert-converter-code-cell)

<sub>line 451</sub>

<a id="nbreport-convert-converter-grid"></a>

#### `_Converter._grid`

```python
_grid(self, spec: Dict[str, Any], label: Optional[str], caption: str, index: int) -> None
```

Write a figure_grid() output as a ::: grid directive: the pictures (stored in the bundle) with their
sub-captions, the number of columns, the cell's label and caption.

*Called from:* [`_Converter.code_cell`](#nbreport-convert-converter-code-cell)

<sub>line 479</sub>

<a id="nbreport-convert-converter-table"></a>

#### `_Converter._table`

```python
_table(self, spec: Dict[str, Any], label: Optional[str], caption: str) -> None
```

Write a table() output as a ::: table directive (a pipe table and the caption).

*Called from:* [`_Converter.code_cell`](#nbreport-convert-converter-code-cell)

<sub>line 509</sub>

<a id="nbreport-convert-converter-collect-aliases"></a>

#### `_Converter._collect_aliases`

```python
_collect_aliases(self, cells: List[Dict[str, Any]]) -> None
```

Sub-figure labels of picture grids: ``fig:front`` -> ``fig:board.a``.

*Called from:* [`_Converter.convert`](#nbreport-convert-converter-convert)

<sub>line 525</sub>

<a id="nbreport-convert-converter-excel-charts"></a>

#### `_Converter._excel_charts`

```python
_excel_charts(self, wid: str) -> None
```

Have Excel draw the charts of an .xlsx workbook as pictures, once, if Excel is installed (out of
scope).

*Called from:* [`_Converter._sheet`](#nbreport-convert-converter-sheet)

<sub>line 549</sub>

<a id="nbreport-convert-converter-code-cell"></a>

#### `_Converter.code_cell`

```python
code_cell(self, cell: Dict[str, Any], index: int) -> None
```

Add a code cell. Skipped with #| export: false or the tag remove-cell. nbreport outputs (measurement
table, grid, table, sheet) become directives with the cell's label and caption. Otherwise the code
becomes a fenced block with the label (or a generated id), show and caption, and the stored outputs
go into the bundle under that id; cells without outputs are left out unless #| show: code.

*Called from:* [`_Converter.convert`](#nbreport-convert-converter-convert)

<sub>line 567</sub>

<a id="nbreport-convert-converter-convert"></a>

#### `_Converter.convert`

```python
convert(self) -> Converted
```

Convert the whole notebook: front matter from the first raw cell, then every cell, then the
reference list (references.load) and, if there are citations or ::: bibliography, the bibliography
with its heading. Returns Converted.

*Called from:* [`convert`](#nbreport-convert-convert), [`nbreport.export.export`](#nbreport-export-export), [`pyreport.export.docx_writer.omml`](#pyreport-export-docx-writer-omml), [`pyreport.export.word_pdf.main`](#pyreport-export-word-pdf-main)

<sub>line 635</sub>

<a id="nbreport-convert-converter-parse"></a>

#### `_Converter._parse`

```python
_parse(self, body: str) -> str
```

Parse front matter + body as PyReport Markdown into the bundle's document
(ReportDocument.from_markdown); NotebookError if it can't be read.

*Called from:* [`_Converter.convert`](#nbreport-convert-converter-convert)

<sub>line 672</sub>

<a id="nbreport-convert-converter-cites"></a>

#### `_Converter._cites`

```python
_cites(doc: Dict[str, Any]) -> bool
```

True if the document contains a citation.

*Called from:* [`_Converter.convert`](#nbreport-convert-converter-convert)

<sub>line 687</sub>

<a id="nbreport-convert-convert"></a>

#### `convert`

```python
convert(nb_path: str, bibliography_heading: Optional[str]='References') -> Converted
```

The notebook as a PyReport bundle (document, pictures, outputs, workbooks, reference list).

*bibliography_heading* is written in front of the reference list when the
notebook has no heading there (None: no heading).

*Called from:* [`nbreport.export.export`](#nbreport-export-export), [`pyreport.export.docx_writer.omml`](#pyreport-export-docx-writer-omml), [`pyreport.export.word_pdf.main`](#pyreport-export-word-pdf-main)

<sub>line 694</sub>

<a id="nbreport-convert-html-table"></a>

#### `html_table`

```python
html_table(html: str) -> Optional[Dict[str, Any]]
```

A pandas DataFrame's HTML output as a PyReport table item (columns, index, rows).

*Called from:* [`_Converter._outputs`](#nbreport-convert-converter-outputs), [`html_output`](#nbreport-convert-html-output)

<sub>line 705</sub>

<a id="nbreport-convert-html-paragraphs"></a>

#### `html_paragraphs`

```python
html_paragraphs(html: str) -> List[List[Dict[str, Any]]]
```

HTML output (not a table) as paragraphs of PyReport inline nodes: block elements (p, div, li, headings
...) and <br> start a new paragraph; b/strong, i/em, code, u, s, mark and links keep their
formatting; scripts and styles are left out.

*Called from:* [`html_output`](#nbreport-convert-html-output)

<sub>line 749</sub>

<a id="nbreport-convert-html-paragraphs-new-para"></a>

#### `html_paragraphs.new_para`

```python
new_para()
```

Start a new paragraph (unless the current one is still empty).

*Called from:* [`html_paragraphs`](#nbreport-convert-html-paragraphs), [`html_paragraphs.visit`](#nbreport-convert-html-paragraphs-visit)

<sub>line 764</sub>

<a id="nbreport-convert-html-paragraphs-add"></a>

#### `html_paragraphs.add`

```python
add(text, marks)
```

Add text with *marks* to the current paragraph, white space collapsed as a browser shows it.

*Called from:* [`nbreport.figures.read_range`](#nbreport-figures-read-range), [`_Converter._picture`](#nbreport-convert-converter-picture), [`_Converter._grid`](#nbreport-convert-converter-grid), [`html_paragraphs`](#nbreport-convert-html-paragraphs), [`html_paragraphs.visit`](#nbreport-convert-html-paragraphs-visit), [`nbreport.wordtemplate._parts`](#nbreport-wordtemplate-parts), [`nbreport.testsuite.results_sheet`](#nbreport-testsuite-results-sheet), [`pyreport.model.schema._inlines`](#pyreport-model-schema-inlines), [`pyreport.model.markdown_in.assign_ids`](#pyreport-model-markdown-in-assign-ids), [`pyreport.model.markdown_out._Inline.text`](#pyreport-model-markdown-out-inline-text), [`pyreport.export.profile.inspect_template`](#pyreport-export-profile-inspect-template), [`pyreport.export.docx_writer.DocxWriter.style_id`](#pyreport-export-docx-writer-docxwriter-style-id), [`pyreport.export.docx_writer.DocxWriter.heading_style`](#pyreport-export-docx-writer-docxwriter-heading-style), [`pyreport.export.docx_writer.DocxWriter._style_numpr`](#pyreport-export-docx-writer-docxwriter-style-numpr), [`pyreport.export.docx_writer.DocxWriter.bookmark_name`](#pyreport-export-docx-writer-docxwriter-bookmark-name), [`pyreport.export.docx_writer.DocxWriter.sheet_body`](#pyreport-export-docx-writer-docxwriter-sheet-body), [`pyreport.export.docx_writer.DocxWriter._all_parts`](#pyreport-export-docx-writer-docxwriter-all-parts), [`pyreport.persistence.bundle._load`](#pyreport-persistence-bundle-load)

<sub>line 769</sub>

<a id="nbreport-convert-html-paragraphs-visit"></a>

#### `html_paragraphs.visit`

```python
visit(e, marks)
```

Add an element's text and its children's, with the formatting its tag adds.

*Called from:* [`html_paragraphs`](#nbreport-convert-html-paragraphs)

<sub>line 783</sub>

<a id="nbreport-convert-html-output"></a>

#### `html_output`

```python
html_output(html: str) -> Optional[Dict[str, Any]]
```

Rich HTML output that is not a DataFrame (IPython.display.HTML, a Styler, an object's _repr_html_) as a
PyReport output item: its table as a table, else its text as paragraphs (``{"type": "text", "text",
"paragraphs"}``; the text alone for anything that only reads text). None if it has no text.

*Called from:* [`_Converter._outputs`](#nbreport-convert-converter-outputs)

<sub>line 818</sub>

<a id="mod-nbreport-references"></a>

### nbreport.references

`python/nbreport/nbreport/references.py`

The report's reference list: the documents a report cites with ``[@key]`` or ``@key``.

Where the references come from (the first that exists):

1. ``references:`` in the front matter (the raw cell at the top), either
   a list of entries::

```text
   references:
     - id: iec61000
       title: Electromagnetic compatibility (EMC) - Part 4-2
       organization: IEC
       number: IEC 61000-4-2
       year: 2008
     - id: ds-amp
       title: LNA-200 data sheet
       company: Acme
       revision: C
       url: https://example.com/lna200.pdf

```
   or a file name / a list of file names (``references: refs.yaml``);
2. a file next to the notebook named ``references.yaml``, ``references.yml``,
   ``references.json`` or ``references.bib``.

Files: YAML/JSON hold the same list of entries (or ``{references: [...]}``),
``.bib`` is BibTeX (as exported by Zotero, JabRef, Mendeley ...).

Entries use friendly names (``organization``, ``revision``, ``year``,
``docno`` ...) or CSL-JSON names directly; :func:`to_csl` maps them.

| Name | What it does |
|---|---|
| [`ReferenceError`](#nbreport-references-referenceerror) | A reference entry or file is wrong (no id, bad id, unreadable file); export and VS Code show it as a warning. |
| [`_date`](#nbreport-references-date) | A date as CSL wants it: 2008, "2008-05", a YAML date or a dict -> {"date-parts": [[2008, 5]]}; other text -> {"literal": text}. |
| [`_names`](#nbreport-references-names) | Authors as CSL names: "Smith, J." -> family/given, "A and B" -> two names, other text ("IEC") -> literal, lists and dicts as they are. |
| [`to_csl`](#nbreport-references-to-csl) | A friendly entry as a CSL-JSON item. |
| [`_read_yaml`](#nbreport-references-read-yaml) | Parse YAML with PyYAML (a clear error if PyYAML is missing). |
| [`load_file`](#nbreport-references-load-file) | CSL items from a .yaml/.yml/.json/.bib file. |
| [`load`](#nbreport-references-load) | (CSL items, warnings, files read) for a notebook's front matter and folder. |
| [`notebook_references`](#nbreport-references-notebook-references) | The reference list of a notebook as JSON-friendly data (for the VS Code extension). |

<a id="nbreport-references-referenceerror"></a>

#### `ReferenceError`

```python
class ReferenceError(ValueError)
```

A reference entry or file is wrong (no id, bad id, unreadable file); export and VS Code show it as a
warning.

<sub>line 57</sub>

<a id="nbreport-references-date"></a>

#### `_date`

```python
_date(value: Any) -> Optional[Dict[str, Any]]
```

A date as CSL wants it: 2008, "2008-05", a YAML date or a dict -> {"date-parts": [[2008, 5]]}; other text ->
{"literal": text}.

*Called from:* [`to_csl`](#nbreport-references-to-csl)

<sub>line 64</sub>

<a id="nbreport-references-names"></a>

#### `_names`

```python
_names(value: Any) -> List[Dict[str, str]]
```

Authors as CSL names: "Smith, J." -> family/given, "A and B" -> two names, other text ("IEC") -> literal,
lists and dicts as they are.

*Called from:* [`to_csl`](#nbreport-references-to-csl), [`pyreport.model.structure.short_reference`](#pyreport-model-structure-short-reference), [`pyreport.model.structure.reference_text`](#pyreport-model-structure-reference-text)

<sub>line 81</sub>

<a id="nbreport-references-to-csl"></a>

#### `to_csl`

```python
to_csl(entry: Dict[str, Any]) -> Dict[str, Any]
```

A friendly entry as a CSL-JSON item.

*Called from:* [`load_file`](#nbreport-references-load-file), [`load`](#nbreport-references-load), [`pyreport.model.bibtex.bibtex_to_csl`](#pyreport-model-bibtex-bibtex-to-csl)

<sub>line 103</sub>

<a id="nbreport-references-read-yaml"></a>

#### `_read_yaml`

```python
_read_yaml(text: str) -> Any
```

Parse YAML with PyYAML (a clear error if PyYAML is missing).

*Called from:* [`load_file`](#nbreport-references-load-file)

<sub>line 143</sub>

<a id="nbreport-references-load-file"></a>

#### `load_file`

```python
load_file(path: str) -> List[Dict[str, Any]]
```

CSL items from a .yaml/.yml/.json/.bib file.

*Called from:* [`load`](#nbreport-references-load)

<sub>line 152</sub>

<a id="nbreport-references-load"></a>

#### `load`

```python
load(meta: Dict[str, Any], folder: str) -> Tuple[List[Dict[str, Any]], List[str], List[str]]
```

(CSL items, warnings, files read) for a notebook's front matter and folder.

*Called from:* [`nbreport.convert.read_notebook`](#nbreport-convert-read-notebook), [`nbreport.convert._Converter.convert`](#nbreport-convert-converter-convert), [`notebook_references`](#nbreport-references-notebook-references), [`nbreport.export.find_profile`](#nbreport-export-find-profile), [`nbreport.files.load_annotation`](#nbreport-files-load-annotation), [`nbreport.files._is_sketch`](#nbreport-files-is-sketch), [`nbreport.files.extract_attachments`](#nbreport-files-extract-attachments), [`nbreport.files.write_vscode`](#nbreport-files-write-vscode), [`nbreport.vsix.build_vsix`](#nbreport-vsix-build-vsix), [`pyreport.export.profile.Profile.load`](#pyreport-export-profile-profile-load), [`pyreport.export.profile.list_profiles`](#pyreport-export-profile-list-profiles)

<sub>line 177</sub>

<a id="nbreport-references-notebook-references"></a>

#### `notebook_references`

```python
notebook_references(nb_path: str, front_text: Optional[str]=None) -> Dict[str, Any]
```

The reference list of a notebook as JSON-friendly data (for the VS Code extension).

*front_text*: the front matter as it is in the editor (may be unsaved); else it is read from the file.

*Called from:* [`nbreport.__main__.main`](#nbreport-main-main)

<sub>line 213</sub>

<a id="mod-nbreport-export"></a>

### nbreport.export

`python/nbreport/nbreport/export.py`

Exporting a report notebook to DOCX (through a PyReport template profile) and PDF (through Word).

| Name | What it does |
|---|---|
| [`ExportFailed`](#nbreport-export-exportfailed) | The export could not be done: no such template profile, several profiles and none chosen, the template unreadable, or Word failed to make the PDF. (Errors *in* the document, such as a reference to a missing label, don't raise this: they are in the returned log and the document is still written.) |
| [`find_profile`](#nbreport-export-find-profile) | A template profile: a profile .json path, a profile name from PyReport's profiles, or the sample template (with *sample* False: None instead of writing the sample template). |
| [`numbering_of`](#nbreport-export-numbering-of) | The caption words and chapter numbering the export will use for a notebook with front matter *meta* (its template profile's ``numbering``), for the VS Code extension: ``{"formats": {"fig": "Fig. {n}", ...}, "chapters": False}``. The default words when the profile can't be found (the export says why). |
| [`export`](#nbreport-export-export) | Write ``<out_base>.docx`` and/or ``.pdf``; returns (written files, log lines). |

<a id="nbreport-export-exportfailed"></a>

#### `ExportFailed`

```python
class ExportFailed(RuntimeError)
```

The export could not be done: no such template profile, several profiles and none chosen, the template
unreadable, or Word failed to make the PDF. (Errors *in* the document, such as a reference to a missing
label, don't raise this: they are in the returned log and the document is still written.)

<sub>line 13</sub>

<a id="nbreport-export-find-profile"></a>

#### `find_profile`

```python
find_profile(name: Optional[str], front_matter_template: Optional[str]=None, sample: bool=True)
```

A template profile: a profile .json path, a profile name from PyReport's profiles, or the sample template
(with *sample* False: None instead of writing the sample template).

*Called from:* [`numbering_of`](#nbreport-export-numbering-of), [`export`](#nbreport-export-export)

<sub>line 21</sub>

<a id="nbreport-export-numbering-of"></a>

#### `numbering_of`

```python
numbering_of(meta: Dict[str, Any]) -> Dict[str, Any]
```

The caption words and chapter numbering the export will use for a notebook with front matter *meta*
(its template profile's ``numbering``), for the VS Code extension: ``{"formats": {"fig": "Fig. {n}", ...},
"chapters": False}``. The default words when the profile can't be found (the export says why).

*Called from:* [`nbreport.references.notebook_references`](#nbreport-references-notebook-references)

<sub>line 58</sub>

<a id="nbreport-export-export"></a>

#### `export`

```python
export(nb_path: str, out_base: Optional[str]=None, profile: Optional[str]=None, pdf: bool=False, docx: bool=True) -> Tuple[List[str], List[str]]
```

Write ``<out_base>.docx`` and/or ``.pdf``; returns (written files, log lines).

*Called from:* [`nbreport.export_report`](#nbreport-export-report), [`nbreport.wordtemplate.write_check`](#nbreport-wordtemplate-write-check), [`nbreport.testsuite.export_all`](#nbreport-testsuite-export-all), [`nbreport.__main__.main`](#nbreport-main-main)

<sub>line 79</sub>

---

## nbreport: templates from Word

<a id="mod-nbreport-wordtemplate"></a>

### nbreport.wordtemplate

`python/nbreport/nbreport/wordtemplate.py`

Template profiles from an ordinary Word document: ``python -m nbreport template "My report.docx"``.

Write the report template in Word the way the report should look (cover
page, headers and footers, styles, numbered headings …) and mark where the
report's data goes with placeholders:

* ``{{title}}``, ``{{docno}}``, ``{{revision}}``, ``{{author}}``,
  ``{{approver}}``, ``{{date}}``, ``{{subtitle}}`` … anywhere: in the body,
  in tables, text boxes, headers and footers.  Any other name works too
  (``{{project}}``, ``{{customer}}``): it is filled from the front-matter key
  of that name.  A placeholder may use several Word formats; the first
  character's format is kept.
* ``{{body}}`` alone in a paragraph: where the report's text goes.  Without
  it, everything from the first "Heading 1" paragraph to the end is taken as
  example text and replaced by the report (``--keep-content`` keeps it and
  puts the report at the end).
* a table row with ``{{rev}}``, ``{{date}}``, ``{{text}}`` (or ``{{author}}``,
  ``{{description}}`` …) in its cells: the revision history; that row is
  repeated for each entry of ``revisions:`` in the front matter.

Content controls that are already in the document (tagged or titled
``Title``, ``DocNo`` …) are used as they are.

The command converts the placeholders to content controls, saves the
template and a profile (``<name>.json``) in PyReport's template folder, prints
what it found and writes a check document that uses every element (headings,
appendix, figures, tables, equation, code, references) so you can see the
result in Word at once.

| Name | What it does |
|---|---|
| [`_list_key`](#nbreport-wordtemplate-list-key) | (what, TOC instruction) if a placeholder name means the contents or a list ("toc", "List of figures" ...), else None. |
| [`w`](#nbreport-wordtemplate-w) | The Clark name of a WordprocessingML tag ("p" -> "{...wordprocessingml/2006/main}p"), for lxml. |
| [`el`](#nbreport-wordtemplate-el) | A new WordprocessingML element with w: attributes: el("fldChar", fldCharType="begin"). |
| [`TemplateError`](#nbreport-wordtemplate-templateerror) | The Word document can't be used (missing, not .docx/.dotx, open in Word ...); the message is meant for the user. |
| [`Report`](#nbreport-wordtemplate-report) | What convert_template found: the fields and where they are, how the body place was found, the revision table's columns, how many example paragraphs were removed, document properties, lists, and warnings. summary() prints it. |
| [`_simple`](#nbreport-wordtemplate-simple) | A run of only text (and its format): it can be split anywhere. |
| [`_run_text`](#nbreport-wordtemplate-run-text) | The text of a run; tabs, breaks and field characters count as one \x00 each, so a placeholder can't match across them. |
| [`_set_run_text`](#nbreport-wordtemplate-set-run-text) | Replace a run's text (keeping its formatting). |
| [`_split`](#nbreport-wordtemplate-split) | Split a simple run at *offset*; returns the second part (a new run after it). |
| [`_segments`](#nbreport-wordtemplate-segments) | (run, start, end) for each run of a paragraph: where its text sits in the paragraph's text. |
| [`_para_text`](#nbreport-wordtemplate-para-text) | The text of a paragraph's direct runs (see _run_text). |
| [`_new_sdt`](#nbreport-wordtemplate-new-sdt) | A new content control (w:sdt) tagged and titled *key*; returns (sdt, its sdtContent). |
| [`_wrap_placeholder`](#nbreport-wordtemplate-wrap-placeholder) | Make the text [start, end) of paragraph *p* an inline content control tagged *key*. |
| [`_parts`](#nbreport-wordtemplate-parts) | The parts placeholders can be in: ("body", the document) and each distinct header and footer (first-page and even-page ones too). |
| [`_field_name`](#nbreport-wordtemplate-field-name) | {{Prepared_by}} -> author (PyReport's name), {{project}} -> project. |
| [`_property_key`](#nbreport-wordtemplate-property-key) | A document property's front-matter key: "Document Number" -> docno, "ProjectNumber" -> project_number. |
| [`_style_id`](#nbreport-wordtemplate-style-id) | The style id for a style name in the document, or None if it has no such style. |
| [`_revision_table`](#nbreport-wordtemplate-revision-table) | A table with a row of {{rev}} {{date}} {{text}}: tagged by its title (alt text) "Revisions". |
| [`_isolate`](#nbreport-wordtemplate-isolate) | Move the text [start, end) of paragraph *p* into a paragraph of its own (the text before stays in *p*, the text after goes to a new paragraph after it). Returns the new paragraph, or None if it can't be split. |
| [`_blank`](#nbreport-wordtemplate-blank) | A paragraph with nothing visible: only spaces, no breaks, pictures, fields, bookmarks used by anything. |
| [`_list_fields`](#nbreport-wordtemplate-list-fields) | {{toc}}, {{list_of_figures}}, {{list_of_tables}} -> Word TOC fields, each in a paragraph of its own. |
| [`_properties`](#nbreport-wordtemplate-properties) | The custom document properties, and the ones DOCPROPERTY fields show (also when not defined yet). |
| [`_top`](#nbreport-wordtemplate-top) | The ancestor of *e* that is a direct child of *body* (the paragraph or table it belongs to). |
| [`_body_place`](#nbreport-wordtemplate-body-place) | Put a block content control tagged "body" where the report goes. |
| [`convert_template`](#nbreport-wordtemplate-convert-template) | Turn the placeholders of the Word document *src* into content controls; save it as *dest* (.docx). |
| [`default_profile_name`](#nbreport-wordtemplate-default-profile-name) | The name in default-profile.txt in the profiles folder (set by --default / --set-default), or None. |
| [`set_default`](#nbreport-wordtemplate-set-default) | Make *name* the default profile (writes default-profile.txt). |
| [`make_profile`](#nbreport-wordtemplate-make-profile) | (profile, report, check document path) for the Word document *src*. |
| [`_png`](#nbreport-wordtemplate-png) | A small checkered PNG, built without any library: the picture in the check document. |
| [`_png.chunk`](#nbreport-wordtemplate-png-chunk) | One PNG chunk: length, type, data, CRC. |
| [`write_check`](#nbreport-wordtemplate-write-check) | A document that uses every element through the profile, to look at in Word. |
| [`summary`](#nbreport-wordtemplate-summary) | The lines the template command prints: the profile, where the report text goes, each field and where it is (placeholders, content controls, document properties), fields not in the template, lists, the revision table, styles, warnings and the check document. |
| [`summary.placed`](#nbreport-wordtemplate-summary-placed) | True if the template has a place for field *k* (a content control or a custom property). |
| [`list_lines`](#nbreport-wordtemplate-list-lines) | The lines of template --list: each profile and its template file, * for the default. |

<a id="nbreport-wordtemplate-list-key"></a>

#### `_list_key`

```python
_list_key(key: str)
```

(what, TOC instruction) if a placeholder name means the contents or a list ("toc", "List of figures" ...),
else None.

*Called from:* [`_list_fields`](#nbreport-wordtemplate-list-fields), [`convert_template`](#nbreport-wordtemplate-convert-template)

<sub>line 50</sub>

<a id="nbreport-wordtemplate-w"></a>

#### `w`

```python
w(tag: str) -> str
```

The Clark name of a WordprocessingML tag ("p" -> "{...wordprocessingml/2006/main}p"), for lxml.

*Called from:* [`el`](#nbreport-wordtemplate-el), [`_simple`](#nbreport-wordtemplate-simple), [`_run_text`](#nbreport-wordtemplate-run-text), [`_set_run_text`](#nbreport-wordtemplate-set-run-text), [`_segments`](#nbreport-wordtemplate-segments), [`_para_text`](#nbreport-wordtemplate-para-text), [`_wrap_placeholder`](#nbreport-wordtemplate-wrap-placeholder), [`_revision_table`](#nbreport-wordtemplate-revision-table), [`_isolate`](#nbreport-wordtemplate-isolate), [`_blank`](#nbreport-wordtemplate-blank), [`_list_fields`](#nbreport-wordtemplate-list-fields), [`_properties`](#nbreport-wordtemplate-properties), [`_body_place`](#nbreport-wordtemplate-body-place), [`convert_template`](#nbreport-wordtemplate-convert-template), [`pyreport.export.docx_writer.DocxWriter._style_numpr`](#pyreport-export-docx-writer-docxwriter-style-numpr), [`pyreport.export.docx_writer.DocxWriter._abstract_of`](#pyreport-export-docx-writer-docxwriter-abstract-of), [`pyreport.export.docx_writer.DocxWriter._heading_ilvl`](#pyreport-export-docx-writer-docxwriter-heading-ilvl), [`pyreport.export.docx_writer.DocxWriter.appendix_num_id`](#pyreport-export-docx-writer-docxwriter-appendix-num-id), [`pyreport.export.docx_writer.DocxWriter.hyperlink`](#pyreport-export-docx-writer-docxwriter-hyperlink), [`pyreport.export.docx_writer.DocxWriter._resolve_refs`](#pyreport-export-docx-writer-docxwriter-resolve-refs), [`pyreport.export.docx_writer.DocxWriter._num_id`](#pyreport-export-docx-writer-docxwriter-num-id), [`pyreport.export.docx_writer.DocxWriter.block`](#pyreport-export-docx-writer-docxwriter-block), [`pyreport.export.docx_writer.DocxWriter.table`](#pyreport-export-docx-writer-docxwriter-table), [`pyreport.export.docx_writer.DocxWriter.measurement_results`](#pyreport-export-docx-writer-docxwriter-measurement-results), [`pyreport.export.docx_writer.DocxWriter._controls`](#pyreport-export-docx-writer-docxwriter-controls), [`pyreport.export.docx_writer.DocxWriter._set_control_text`](#pyreport-export-docx-writer-docxwriter-set-control-text), [`pyreport.export.docx_writer.DocxWriter._control_to_list`](#pyreport-export-docx-writer-docxwriter-control-to-list), [`pyreport.export.docx_writer.DocxWriter.fill_revision_table`](#pyreport-export-docx-writer-docxwriter-fill-revision-table), [`pyreport.export.docx_writer.DocxWriter._insert_body`](#pyreport-export-docx-writer-docxwriter-insert-body), [`pyreport.export.docx_writer.DocxWriter._resolve_lists`](#pyreport-export-docx-writer-docxwriter-resolve-lists), [`pyreport.export.docx_writer.DocxWriter._refresh_fields`](#pyreport-export-docx-writer-docxwriter-refresh-fields), [`pyreport.export.docx_writer.DocxWriter._update_fields_on_open`](#pyreport-export-docx-writer-docxwriter-update-fields-on-open)

<sub>line 66</sub>

<a id="nbreport-wordtemplate-el"></a>

#### `el`

```python
el(tag: str, **attrs) -> etree._Element
```

A new WordprocessingML element with w: attributes: el("fldChar", fldCharType="begin").

*Called from:* [`_set_run_text`](#nbreport-wordtemplate-set-run-text), [`_new_sdt`](#nbreport-wordtemplate-new-sdt), [`_revision_table`](#nbreport-wordtemplate-revision-table), [`_isolate`](#nbreport-wordtemplate-isolate), [`_list_fields`](#nbreport-wordtemplate-list-fields), [`_body_place`](#nbreport-wordtemplate-body-place), [`pyreport.export.docx_writer.DocxWriter.appendix_num_id`](#pyreport-export-docx-writer-docxwriter-appendix-num-id), [`pyreport.export.docx_writer.DocxWriter.para`](#pyreport-export-docx-writer-docxwriter-para), [`pyreport.export.docx_writer.DocxWriter.run`](#pyreport-export-docx-writer-docxwriter-run), [`pyreport.export.docx_writer.DocxWriter.field_runs`](#pyreport-export-docx-writer-docxwriter-field-runs), [`pyreport.export.docx_writer.DocxWriter.field_runs.r`](#pyreport-export-docx-writer-docxwriter-field-runs-r), [`pyreport.export.docx_writer.DocxWriter.wrap_bookmark`](#pyreport-export-docx-writer-docxwriter-wrap-bookmark), [`pyreport.export.docx_writer.DocxWriter.inlines`](#pyreport-export-docx-writer-docxwriter-inlines), [`pyreport.export.docx_writer.DocxWriter.hyperlink`](#pyreport-export-docx-writer-docxwriter-hyperlink), [`pyreport.export.docx_writer.DocxWriter.cross_ref`](#pyreport-export-docx-writer-docxwriter-cross-ref), [`pyreport.export.docx_writer.DocxWriter.picture_runs`](#pyreport-export-docx-writer-docxwriter-picture-runs), [`pyreport.export.docx_writer.DocxWriter._num_id`](#pyreport-export-docx-writer-docxwriter-num-id), [`pyreport.export.docx_writer.DocxWriter.block`](#pyreport-export-docx-writer-docxwriter-block), [`pyreport.export.docx_writer.DocxWriter.table`](#pyreport-export-docx-writer-docxwriter-table), [`pyreport.export.docx_writer.DocxWriter.sheet_table`](#pyreport-export-docx-writer-docxwriter-sheet-table), [`pyreport.export.docx_writer.DocxWriter.measurement_results`](#pyreport-export-docx-writer-docxwriter-measurement-results), [`pyreport.export.docx_writer.DocxWriter.grid`](#pyreport-export-docx-writer-docxwriter-grid), [`pyreport.export.docx_writer.DocxWriter.math_block`](#pyreport-export-docx-writer-docxwriter-math-block), [`pyreport.export.docx_writer.DocxWriter.outputs`](#pyreport-export-docx-writer-docxwriter-outputs), [`pyreport.export.docx_writer.DocxWriter.bibliography`](#pyreport-export-docx-writer-docxwriter-bibliography), [`pyreport.export.docx_writer.DocxWriter._set_control_text`](#pyreport-export-docx-writer-docxwriter-set-control-text), [`pyreport.export.docx_writer.DocxWriter._field_paragraph`](#pyreport-export-docx-writer-docxwriter-field-paragraph), [`pyreport.export.docx_writer.DocxWriter._field_paragraph.run`](#pyreport-export-docx-writer-docxwriter-field-paragraph-run), [`pyreport.export.docx_writer.DocxWriter.fill_revision_table`](#pyreport-export-docx-writer-docxwriter-fill-revision-table), [`pyreport.export.docx_writer.DocxWriter.list_block`](#pyreport-export-docx-writer-docxwriter-list-block), [`pyreport.export.docx_writer.DocxWriter._list_paragraphs`](#pyreport-export-docx-writer-docxwriter-list-paragraphs), [`pyreport.export.docx_writer.DocxWriter.field_part`](#pyreport-export-docx-writer-docxwriter-field-part), [`pyreport.export.docx_writer.DocxWriter.instr_run`](#pyreport-export-docx-writer-docxwriter-instr-run), [`pyreport.export.docx_writer.DocxWriter._update_fields_on_open`](#pyreport-export-docx-writer-docxwriter-update-fields-on-open), [`pyreport.export.docx_writer.DocxWriter.build`](#pyreport-export-docx-writer-docxwriter-build)

<sub>line 71</sub>

<a id="nbreport-wordtemplate-templateerror"></a>

#### `TemplateError`

```python
class TemplateError(ValueError)
```

The Word document can't be used (missing, not .docx/.dotx, open in Word ...); the message is meant for the
user.

<sub>line 79</sub>

<a id="nbreport-wordtemplate-report"></a>

#### `Report`

```python
class Report
```

What convert_template found: the fields and where they are, how the body place was found, the revision
table's columns, how many example paragraphs were removed, document properties, lists, and warnings.
summary() prints it.

<sub>line 87</sub>

<a id="nbreport-wordtemplate-simple"></a>

#### `_simple`

```python
_simple(run) -> bool
```

A run of only text (and its format): it can be split anywhere.

*Called from:* [`_wrap_placeholder`](#nbreport-wordtemplate-wrap-placeholder), [`_isolate`](#nbreport-wordtemplate-isolate)

<sub>line 103</sub>

<a id="nbreport-wordtemplate-run-text"></a>

#### `_run_text`

```python
_run_text(run) -> str
```

The text of a run; tabs, breaks and field characters count as one \x00 each, so a placeholder can't match
across them.

*Called from:* [`_split`](#nbreport-wordtemplate-split), [`_segments`](#nbreport-wordtemplate-segments), [`_para_text`](#nbreport-wordtemplate-para-text), [`_wrap_placeholder`](#nbreport-wordtemplate-wrap-placeholder), [`_isolate`](#nbreport-wordtemplate-isolate)

<sub>line 108</sub>

<a id="nbreport-wordtemplate-set-run-text"></a>

#### `_set_run_text`

```python
_set_run_text(run, text: str) -> None
```

Replace a run's text (keeping its formatting).

*Called from:* [`_split`](#nbreport-wordtemplate-split), [`_wrap_placeholder`](#nbreport-wordtemplate-wrap-placeholder)

<sub>line 121</sub>

<a id="nbreport-wordtemplate-split"></a>

#### `_split`

```python
_split(run, offset: int)
```

Split a simple run at *offset*; returns the second part (a new run after it).

*Called from:* [`_wrap_placeholder`](#nbreport-wordtemplate-wrap-placeholder), [`_isolate`](#nbreport-wordtemplate-isolate)

<sub>line 131</sub>

<a id="nbreport-wordtemplate-segments"></a>

#### `_segments`

```python
_segments(p) -> List[Tuple[Any, int, int]]
```

(run, start, end) for each run of a paragraph: where its text sits in the paragraph's text.

*Called from:* [`_wrap_placeholder`](#nbreport-wordtemplate-wrap-placeholder), [`_isolate`](#nbreport-wordtemplate-isolate)

<sub>line 141</sub>

<a id="nbreport-wordtemplate-para-text"></a>

#### `_para_text`

```python
_para_text(p) -> str
```

The text of a paragraph's direct runs (see _run_text).

*Called from:* [`_revision_table`](#nbreport-wordtemplate-revision-table), [`_blank`](#nbreport-wordtemplate-blank), [`_list_fields`](#nbreport-wordtemplate-list-fields), [`_body_place`](#nbreport-wordtemplate-body-place), [`convert_template`](#nbreport-wordtemplate-convert-template)

<sub>line 153</sub>

<a id="nbreport-wordtemplate-new-sdt"></a>

#### `_new_sdt`

```python
_new_sdt(key: str, block: bool=False)
```

A new content control (w:sdt) tagged and titled *key*; returns (sdt, its sdtContent).

*Called from:* [`_wrap_placeholder`](#nbreport-wordtemplate-wrap-placeholder), [`_body_place`](#nbreport-wordtemplate-body-place)

<sub>line 158</sub>

<a id="nbreport-wordtemplate-wrap-placeholder"></a>

#### `_wrap_placeholder`

```python
_wrap_placeholder(p, start: int, end: int, key: str) -> bool
```

Make the text [start, end) of paragraph *p* an inline content control tagged *key*.

*Called from:* [`convert_template`](#nbreport-wordtemplate-convert-template)

<sub>line 171</sub>

<a id="nbreport-wordtemplate-parts"></a>

#### `_parts`

```python
_parts(doc) -> List[Tuple[str, Any]]
```

The parts placeholders can be in: ("body", the document) and each distinct header and footer (first-page and
even-page ones too).

*Called from:* [`_list_fields`](#nbreport-wordtemplate-list-fields), [`_properties`](#nbreport-wordtemplate-properties), [`convert_template`](#nbreport-wordtemplate-convert-template)

<sub>line 209</sub>

<a id="nbreport-wordtemplate-field-name"></a>

#### `_field_name`

```python
_field_name(key: str) -> str
```

{{Prepared_by}} -> author (PyReport's name), {{project}} -> project.

*Called from:* [`_property_key`](#nbreport-wordtemplate-property-key), [`convert_template`](#nbreport-wordtemplate-convert-template)

<sub>line 230</sub>

<a id="nbreport-wordtemplate-property-key"></a>

#### `_property_key`

```python
_property_key(prop: str) -> str
```

A document property's front-matter key: "Document Number" -> docno, "ProjectNumber" -> project_number.

*Called from:* [`convert_template`](#nbreport-wordtemplate-convert-template)

<sub>line 241</sub>

<a id="nbreport-wordtemplate-style-id"></a>

#### `_style_id`

```python
_style_id(doc, name: str) -> Optional[str]
```

The style id for a style name in the document, or None if it has no such style.

*Called from:* [`_body_place`](#nbreport-wordtemplate-body-place)

<sub>line 251</sub>

<a id="nbreport-wordtemplate-revision-table"></a>

#### `_revision_table`

```python
_revision_table(doc, rep: Report) -> Optional[Dict[str, Any]]
```

A table with a row of {{rev}} {{date}} {{text}}: tagged by its title (alt text) "Revisions".

*Called from:* [`convert_template`](#nbreport-wordtemplate-convert-template)

<sub>line 259</sub>

<a id="nbreport-wordtemplate-isolate"></a>

#### `_isolate`

```python
_isolate(p, start: int, end: int)
```

Move the text [start, end) of paragraph *p* into a paragraph of its own (the text before stays in *p*,
the text after goes to a new paragraph after it). Returns the new paragraph, or None if it can't be split.

*Called from:* [`_list_fields`](#nbreport-wordtemplate-list-fields)

<sub>line 298</sub>

<a id="nbreport-wordtemplate-blank"></a>

#### `_blank`

```python
_blank(p) -> bool
```

A paragraph with nothing visible: only spaces, no breaks, pictures, fields, bookmarks used by anything.

*Called from:* [`_isolate`](#nbreport-wordtemplate-isolate)

<sub>line 343</sub>

<a id="nbreport-wordtemplate-list-fields"></a>

#### `_list_fields`

```python
_list_fields(doc, rep: Report) -> None
```

{{toc}}, {{list_of_figures}}, {{list_of_tables}} -> Word TOC fields, each in a paragraph of its own.

Text or a page break next to the placeholder ("Contents {{toc}}") stays, in its own paragraph.

*Called from:* [`convert_template`](#nbreport-wordtemplate-convert-template)

<sub>line 349</sub>

<a id="nbreport-wordtemplate-properties"></a>

#### `_properties`

```python
_properties(doc) -> List[str]
```

The custom document properties, and the ones DOCPROPERTY fields show (also when not defined yet).

*Called from:* [`convert_template`](#nbreport-wordtemplate-convert-template)

<sub>line 391</sub>

<a id="nbreport-wordtemplate-top"></a>

#### `_top`

```python
_top(e, body)
```

The ancestor of *e* that is a direct child of *body* (the paragraph or table it belongs to).

*Called from:* [`_body_place`](#nbreport-wordtemplate-body-place)

<sub>line 412</sub>

<a id="nbreport-wordtemplate-body-place"></a>

#### `_body_place`

```python
_body_place(doc, rep: Report, keep_content: bool) -> None
```

Put a block content control tagged "body" where the report goes.

*Called from:* [`convert_template`](#nbreport-wordtemplate-convert-template)

<sub>line 419</sub>

<a id="nbreport-wordtemplate-convert-template"></a>

#### `convert_template`

```python
convert_template(src: str, dest: str, keep_content: bool=False) -> Report
```

Turn the placeholders of the Word document *src* into content controls; save it as *dest* (.docx).

*Called from:* [`make_profile`](#nbreport-wordtemplate-make-profile)

<sub>line 470</sub>

<a id="nbreport-wordtemplate-default-profile-name"></a>

#### `default_profile_name`

```python
default_profile_name() -> Optional[str]
```

The name in default-profile.txt in the profiles folder (set by --default / --set-default), or None.

*Called from:* [`nbreport.export.find_profile`](#nbreport-export-find-profile), [`list_lines`](#nbreport-wordtemplate-list-lines)

<sub>line 511</sub>

<a id="nbreport-wordtemplate-set-default"></a>

#### `set_default`

```python
set_default(name: str) -> None
```

Make *name* the default profile (writes default-profile.txt).

*Called from:* [`make_profile`](#nbreport-wordtemplate-make-profile), [`nbreport.__main__.main`](#nbreport-main-main)

<sub>line 522</sub>

<a id="nbreport-wordtemplate-make-profile"></a>

#### `make_profile`

```python
make_profile(src: str, name: Optional[str]=None, keep_content: bool=False, default: bool=False, check: bool=True) -> Tuple[Any, Report, Optional[str]]
```

(profile, report, check document path) for the Word document *src*.

*Called from:* [`nbreport.__main__.main`](#nbreport-main-main)

<sub>line 530</sub>

<a id="nbreport-wordtemplate-png"></a>

#### `_png`

```python
_png() -> bytes
```

A small checkered PNG, built without any library: the picture in the check document.

*Called from:* [`write_check`](#nbreport-wordtemplate-write-check), [`nbreport.testsuite._pictures`](#nbreport-testsuite-pictures), [`nbreport.testsuite._attachment_png`](#nbreport-testsuite-attachment-png), [`nbreport.testsuite._error_folders`](#nbreport-testsuite-error-folders)

<sub>line 648</sub>

<a id="nbreport-wordtemplate-png-chunk"></a>

#### `_png.chunk`

```python
chunk(kind, data)
```

One PNG chunk: length, type, data, CRC.

*Called from:* [`_png`](#nbreport-wordtemplate-png)

<sub>line 661</sub>

<a id="nbreport-wordtemplate-write-check"></a>

#### `write_check`

```python
write_check(prof, out: str) -> str
```

A document that uses every element through the profile, to look at in Word.

*Called from:* [`make_profile`](#nbreport-wordtemplate-make-profile)

<sub>line 669</sub>

<a id="nbreport-wordtemplate-summary"></a>

#### `summary`

```python
summary(prof, rep: Report, check_path: Optional[str]) -> List[str]
```

The lines the template command prints: the profile, where the report text goes, each field and where it is
(placeholders, content controls, document properties), fields not in the template, lists, the revision
table, styles, warnings and the check document.

*Called from:* [`nbreport.__main__.main`](#nbreport-main-main)

<sub>line 706</sub>

<a id="nbreport-wordtemplate-summary-placed"></a>

#### `summary.placed`

```python
placed(k)
```

True if the template has a place for field *k* (a content control or a custom property).

*Called from:* [`summary`](#nbreport-wordtemplate-summary)

<sub>line 727</sub>

<a id="nbreport-wordtemplate-list-lines"></a>

#### `list_lines`

```python
list_lines() -> List[str]
```

The lines of template --list: each profile and its template file, * for the default.

*Called from:* [`nbreport.__main__.main`](#nbreport-main-main)

<sub>line 757</sub>

---

## nbreport: report folders and the command line

<a id="mod-nbreport-files"></a>

### nbreport.files

`python/nbreport/nbreport/files.py`

Report folders: annotating pictures, sketches, pasted pictures as files, packing into one file.

A report is a folder::

```text
amplifier-test/
    report.ipynb
    images/        pictures (pasted, annotated, sketches)
    data/          CSV, Touchstone and Excel files
    .vscode/       tasks (annotate, export, pack) and paste settings

```
Paths in the notebook are relative to it, so the folder can be moved or
copied freely.  ``pack`` zips the folder into one ``.nbz`` file for sending
or archiving and ``unpack`` restores it.

Annotating never loses the original: ``images/setup.png`` is the picture the
notebook shows (with the annotations drawn in), ``images/setup.orig.png`` the
untouched original and ``images/setup.annot.json`` the shapes, which stay
editable.

| Name | What it does |
|---|---|
| [`FilesError`](#nbreport-files-fileserror) | A report file operation failed (no picture, bad folder, pack/unpack problem); the message is meant for the user. |
| [`annotation_paths`](#nbreport-files-annotation-paths) | (original, shapes) next to *picture*. |
| [`_read`](#nbreport-files-read) | The bytes of a file. |
| [`_write`](#nbreport-files-write) | Write bytes safely: to a .tmp file first, then replace the target, so a crash never leaves half a file. |
| [`save_annotation`](#nbreport-files-save-annotation) | Store the shapes and draw them onto *picture*; an empty layer restores the original. |
| [`load_annotation`](#nbreport-files-load-annotation) | (original picture, shapes or None). |
| [`_gui_app`](#nbreport-files-gui-app) | The Qt application for the annotation window (created once); PyReport's picture painting reuses it. |
| [`annotate`](#nbreport-files-annotate) | Open the annotation editor on *picture*; True if it was changed. |
| [`_is_sketch`](#nbreport-files-is-sketch) | True if the picture's annotation layer says it is a sketch (drawn from scratch, no photo under it). |
| [`new_sketch`](#nbreport-files-new-sketch) | Draw a new sketch into *picture* (a PNG; refuses to overwrite). |
| [`extract_attachments`](#nbreport-files-extract-attachments) | Pictures pasted into markdown cells (stored inside the notebook) become files in *folder*. |
| [`restore_js`](#nbreport-files-restore-js) | Rename every ``*.js.txt`` under *folder* back to ``*.js`` (the mail-safe kit ships JavaScript as text). |
| [`pack`](#nbreport-files-pack) | Zip a report folder into ``<folder>.nbz`` (next to it) and return its path. |
| [`unpack`](#nbreport-files-unpack) | Restore a packed report next to the ``.nbz`` (or into *dest*); returns the report folder. |
| [`new_report`](#nbreport-files-new-report) | Create a report folder from the template; returns the notebook's path. |
| [`write_vscode`](#nbreport-files-write-vscode) | (Re)write a report's ``.vscode/tasks.json`` and merge its ``settings.json``. |

<a id="nbreport-files-fileserror"></a>

#### `FilesError`

```python
class FilesError(ValueError)
```

A report file operation failed (no picture, bad folder, pack/unpack problem); the message is meant for the
user.

<sub>line 35</sub>

<a id="nbreport-files-annotation-paths"></a>

#### `annotation_paths`

```python
annotation_paths(picture: str) -> Tuple[str, str]
```

(original, shapes) next to *picture*.

*Called from:* [`nbreport.inputs._forget_annotations`](#nbreport-inputs-forget-annotations), [`save_annotation`](#nbreport-files-save-annotation), [`load_annotation`](#nbreport-files-load-annotation), [`_is_sketch`](#nbreport-files-is-sketch), [`nbreport.__main__.main`](#nbreport-main-main)

<sub>line 44</sub>

<a id="nbreport-files-read"></a>

#### `_read`

```python
_read(path: str) -> bytes
```

The bytes of a file.

*Called from:* [`save_annotation`](#nbreport-files-save-annotation), [`load_annotation`](#nbreport-files-load-annotation)

<sub>line 52</sub>

<a id="nbreport-files-write"></a>

#### `_write`

```python
_write(path: str, data: bytes) -> None
```

Write bytes safely: to a .tmp file first, then replace the target, so a crash never leaves half a file.

*Called from:* [`save_annotation`](#nbreport-files-save-annotation), [`extract_attachments`](#nbreport-files-extract-attachments), [`nbreport.testsuite._area_folder`](#nbreport-testsuite-area-folder), [`nbreport.testsuite._error_folders`](#nbreport-testsuite-error-folders), [`nbreport.testsuite._templates`](#nbreport-testsuite-templates), [`nbreport.testsuite.new_testsuite`](#nbreport-testsuite-new-testsuite), [`nbreport.testsuite.run_notebook`](#nbreport-testsuite-run-notebook), [`nbreport.testsuite.export_all`](#nbreport-testsuite-export-all)

<sub>line 58</sub>

<a id="nbreport-files-save-annotation"></a>

#### `save_annotation`

```python
save_annotation(picture: str, original: bytes, layer: Dict, sketch: bool=False) -> None
```

Store the shapes and draw them onto *picture*; an empty layer restores the original.

*Called from:* [`annotate`](#nbreport-files-annotate), [`new_sketch`](#nbreport-files-new-sketch)

<sub>line 66</sub>

<a id="nbreport-files-load-annotation"></a>

#### `load_annotation`

```python
load_annotation(picture: str) -> Tuple[bytes, Optional[Dict]]
```

(original picture, shapes or None).

*Called from:* [`annotate`](#nbreport-files-annotate)

<sub>line 84</sub>

<a id="nbreport-files-gui-app"></a>

#### `_gui_app`

```python
_gui_app()
```

The Qt application for the annotation window (created once); PyReport's picture painting reuses it.

*Called from:* [`annotate`](#nbreport-files-annotate), [`new_sketch`](#nbreport-files-new-sketch)

<sub>line 97</sub>

<a id="nbreport-files-annotate"></a>

#### `annotate`

```python
annotate(picture: str, exec_dialog=None) -> bool
```

Open the annotation editor on *picture*; True if it was changed.

*Called from:* [`nbreport.__main__.main`](#nbreport-main-main)

<sub>line 108</sub>

<a id="nbreport-files-is-sketch"></a>

#### `_is_sketch`

```python
_is_sketch(picture: str) -> bool
```

True if the picture's annotation layer says it is a sketch (drawn from scratch, no photo under it).

*Called from:* [`annotate`](#nbreport-files-annotate)

<sub>line 129</sub>

<a id="nbreport-files-new-sketch"></a>

#### `new_sketch`

```python
new_sketch(picture: str, exec_dialog=None) -> bool
```

Draw a new sketch into *picture* (a PNG; refuses to overwrite).

*Called from:* [`nbreport.__main__.main`](#nbreport-main-main)

<sub>line 139</sub>

<a id="nbreport-files-extract-attachments"></a>

#### `extract_attachments`

```python
extract_attachments(nb_path: str, folder: str='images') -> List[str]
```

Pictures pasted into markdown cells (stored inside the notebook) become files in *folder*.

The links are rewritten to the files.  Save the notebook in VS Code first;
VS Code reloads it after the change.

*Called from:* [`nbreport.__main__.main`](#nbreport-main-main)

<sub>line 163</sub>

<a id="nbreport-files-restore-js"></a>

#### `restore_js`

```python
restore_js(folder: str) -> int
```

Rename every ``*.js.txt`` under *folder* back to ``*.js`` (the mail-safe kit ships JavaScript as text).

The content is unchanged; a ``.js.txt`` file is plain, readable JavaScript.
Mail systems like Gmail block ``.js`` attachments, so the kit carries the
extension's and the editor's JavaScript this way and restores it here.

*Called from:* [`nbreport.__main__.main`](#nbreport-main-main)

<sub>line 212</sub>

<a id="nbreport-files-pack"></a>

#### `pack`

```python
pack(folder: str, target: Optional[str]=None) -> str
```

Zip a report folder into ``<folder>.nbz`` (next to it) and return its path.

*Called from:* [`nbreport.wordtemplate._png`](#nbreport-wordtemplate-png), [`nbreport.wordtemplate._png.chunk`](#nbreport-wordtemplate-png-chunk), [`nbreport.__main__.main`](#nbreport-main-main)

<sub>line 233</sub>

<a id="nbreport-files-unpack"></a>

#### `unpack`

```python
unpack(packed: str, dest: Optional[str]=None, overwrite: bool=False) -> str
```

Restore a packed report next to the ``.nbz`` (or into *dest*); returns the report folder.

*Called from:* [`nbreport.__main__.main`](#nbreport-main-main)

<sub>line 256</sub>

<a id="nbreport-files-new-report"></a>

#### `new_report`

```python
new_report(folder: str, title: Optional[str]=None, notebook: str='report.ipynb', template: Optional[str]=None) -> str
```

Create a report folder from the template; returns the notebook's path.

*template*: the template profile's name, written to the front matter (``template:``).

*Called from:* [`nbreport.__main__.main`](#nbreport-main-main)

<sub>line 288</sub>

<a id="nbreport-files-write-vscode"></a>

#### `write_vscode`

```python
write_vscode(folder: str, python: Optional[str]=None) -> Tuple[str, str]
```

(Re)write a report's ``.vscode/tasks.json`` and merge its ``settings.json``.

The tasks are replaced; in the settings only nbreport's keys are set, so
anything else there stays.  *python* (default: this interpreter) becomes
the folder's Python, for the notebook and the tasks.  Use it after
unpacking a report on another computer, or to update an older report.

*Called from:* [`new_report`](#nbreport-files-new-report), [`nbreport.tour.new_tour`](#nbreport-tour-new-tour), [`nbreport.testsuite._area_folder`](#nbreport-testsuite-area-folder), [`nbreport.testsuite._error_folders`](#nbreport-testsuite-error-folders), [`nbreport.testsuite._templates`](#nbreport-testsuite-templates), [`nbreport.__main__.main`](#nbreport-main-main)

<sub>line 311</sub>

<a id="mod-nbreport-template"></a>

### nbreport.template

`python/nbreport/nbreport/template.py`

The files of a new report folder: the starter notebook and the VS Code tasks and settings.

| Name | What it does |
|---|---|
| [`_cell`](#nbreport-template-cell) | A notebook cell as nbformat JSON ("raw", "markdown" or "code") with a fresh id; code cells get empty outputs. |
| [`notebook_json`](#nbreport-template-notebook-json) | The starter notebook: every feature once (pictures, grids, tables, Excel, captions, highlights, citations and the reference list, an appendix). |
| [`example_workbook`](#nbreport-template-example-workbook) | ``data/example.xlsx`` for the starter notebook: a named range "Limits" and an Excel table "Sweep". |
| [`tasks_json`](#nbreport-template-tasks-json) | The report's .vscode/tasks.json: VS Code tasks (Terminal ▸ Run Task, Ctrl+Shift+B for the export) that run python -m nbreport paste / add-data / annotate / sketch / export / extract / pack with the report's Python. |
| [`tasks_json.task`](#nbreport-template-tasks-json-task) | One task entry running python -m nbreport with *args* in the report folder; the terminal always shows what the command printed. |
| [`settings_json`](#nbreport-template-settings-json) | *python*: the interpreter with nbreport installed (default: the one running this). |

<a id="nbreport-template-cell"></a>

#### `_cell`

```python
_cell(kind: str, text: str) -> dict
```

A notebook cell as nbformat JSON ("raw", "markdown" or "code") with a fresh id; code cells get empty
outputs.

*Called from:* [`notebook_json`](#nbreport-template-notebook-json), [`nbreport.tour.tour_notebook_json`](#nbreport-tour-tour-notebook-json), [`nbreport.testsuite.area_notebook`](#nbreport-testsuite-area-notebook), [`nbreport.testsuite._error_folders`](#nbreport-testsuite-error-folders), [`nbreport.testsuite._templates`](#nbreport-testsuite-templates)

<sub>line 10</sub>

<a id="nbreport-template-notebook-json"></a>

#### `notebook_json`

```python
notebook_json(title: str, template: Optional[str]=None) -> str
```

The starter notebook: every feature once (pictures, grids, tables, Excel, captions, highlights,
citations and the reference list, an appendix).

*Called from:* [`nbreport.files.new_report`](#nbreport-files-new-report)

<sub>line 36</sub>

<a id="nbreport-template-example-workbook"></a>

#### `example_workbook`

```python
example_workbook(path: str) -> None
```

``data/example.xlsx`` for the starter notebook: a named range "Limits" and an Excel table "Sweep".

*Called from:* [`nbreport.files.new_report`](#nbreport-files-new-report), [`nbreport.tour.new_tour`](#nbreport-tour-new-tour)

<sub>line 136</sub>

<a id="nbreport-template-tasks-json"></a>

#### `tasks_json`

```python
tasks_json() -> str
```

The report's .vscode/tasks.json: VS Code tasks (Terminal ▸ Run Task, Ctrl+Shift+B for the export) that run
python -m nbreport paste / add-data / annotate / sketch / export / extract / pack with the report's Python.

*Called from:* [`nbreport.files.write_vscode`](#nbreport-files-write-vscode)

<sub>line 172</sub>

<a id="nbreport-template-tasks-json-task"></a>

#### `tasks_json.task`

```python
task(label, args, group=None)
```

One task entry running python -m nbreport with *args* in the report folder; the terminal always
shows what the command printed.

*Called from:* [`tasks_json`](#nbreport-template-tasks-json)

<sub>line 176</sub>

<a id="nbreport-template-settings-json"></a>

#### `settings_json`

```python
settings_json(python: Optional[str]=None) -> str
```

*python*: the interpreter with nbreport installed (default: the one running this).

*Called from:* [`nbreport.files.write_vscode`](#nbreport-files-write-vscode)

<sub>line 209</sub>

<a id="mod-nbreport-tour"></a>

### nbreport.tour

`python/nbreport/nbreport/tour.py`

The feature tour: ``python -m nbreport tour <folder>``.

A report folder whose notebook uses every feature once and explains it in the
text next to it: front matter and template fields, contents and lists of
figures and tables, pictures, plots, picture grids, tables, Excel ranges,
measurement tables, equations, cross-references, citations and the reference
list, appendices and the export.  It runs as it is (the pictures and data are
created with it), so *Run All* and then export it to see the Word result.

| Name | What it does |
|---|---|
| [`tour_notebook_json`](#nbreport-tour-tour-notebook-json) | The feature tour notebook as JSON text: front matter (with *template* if given), the lists, and one section per feature, each explaining in its text how the feature is written. new_tour() writes it with the pictures and data it uses. |
| [`_draw_pictures`](#nbreport-tour-draw-pictures) | Sample pictures (a test setup and a board) so the tour runs without a screenshot. |
| [`new_tour`](#nbreport-tour-new-tour) | Create the feature-tour report folder; returns the notebook's path. |

<a id="nbreport-tour-tour-notebook-json"></a>

#### `tour_notebook_json`

```python
tour_notebook_json(template: Optional[str]=None) -> str
```

The feature tour notebook as JSON text: front matter (with *template* if given), the lists, and one section
per feature, each explaining in its text how the feature is written. new_tour() writes it with the pictures
and data it uses.

*Called from:* [`new_tour`](#nbreport-tour-new-tour)

<sub>line 71</sub>

<a id="nbreport-tour-draw-pictures"></a>

#### `_draw_pictures`

```python
_draw_pictures(images: str) -> None
```

Sample pictures (a test setup and a board) so the tour runs without a screenshot.

*Called from:* [`new_tour`](#nbreport-tour-new-tour)

<sub>line 297</sub>

<a id="nbreport-tour-new-tour"></a>

#### `new_tour`

```python
new_tour(folder: str, template: Optional[str]=None) -> str
```

Create the feature-tour report folder; returns the notebook's path.

*Called from:* [`nbreport.__main__.main`](#nbreport-main-main)

<sub>line 343</sub>

<a id="mod-nbreport-testsuite"></a>

### nbreport.testsuite

`python/nbreport/nbreport/testsuite.py`

The manual test suite: ``python -m nbreport testsuite [folder] [--export-all]``.

Writes a folder of test reports from the cases in :mod:`nbreport.testsuite_cases`:

* one report folder per area (``01-front-matter`` …) whose notebook holds each test case: a heading cell with
  the case's id, what to look for and what to expect, then the cells that test it.  Run it in VS Code, look at the
  live numbers, export it, and compare the Word document with the expectations printed in it;
* ``12-errors/ERR-nn``: small broken reports, one per mistake;
* ``templates/``: Word documents for the template command, and ``templates/check/report.ipynb`` to export with
  each new profile;
* ``MANUAL-TESTS.md``: every case with its steps and expected result, as a checklist;
* ``results.xlsx`` (``results.csv`` without openpyxl): one row per case to record Pass / Fail / Missing.

``--export-all`` runs every test notebook of an existing suite folder in a fresh kernel (cells that end with an
error don't stop the run, the error cases need them), saves it with its outputs, exports it and writes
``export-log.txt`` with the messages of each run and export. The broken reports in ``12-errors`` are exported as
they are (ERR-04 must stay unrun). ``--no-run`` exports every notebook as it was saved.

| Name | What it does |
|---|---|
| [`_front`](#nbreport-testsuite-front) | The front matter of a test report. |
| [`_quote`](#nbreport-testsuite-quote) | *text* as Markdown block-quote lines. |
| [`expectation`](#nbreport-testsuite-expectation) | ("Expected", text) for checks and error cases; ("Write down", text without its own "Write down") for probes. |
| [`case_header`](#nbreport-testsuite-case-header) | The Markdown cell before a case's cells: its id, title, kind and expected result. |
| [`_nb`](#nbreport-testsuite-nb) | nbformat 4 JSON for *cells*. |
| [`area_notebook`](#nbreport-testsuite-area-notebook) | The test notebook of an area: front matter, the area's heading, the setup cell and every case. |
| [`_png`](#nbreport-testsuite-png) | A labelled sample picture drawn with matplotlib (PNG or JPEG by the file extension). |
| [`_pictures`](#nbreport-testsuite-pictures) | ``images/wide.png``, ``tall.png``, ``small.png`` and ``source/photo.jpg``. |
| [`_attachment_png`](#nbreport-testsuite-attachment-png) | The picture pasted into PIC-11's Markdown cell. |
| [`_write`](#nbreport-testsuite-write) | Write *text* to *path* (UTF-8), making the folder. |
| [`_area_folder`](#nbreport-testsuite-area-folder) | Write an area's report folder; returns the notebook's path. |
| [`_error_folders`](#nbreport-testsuite-error-folders) | The broken reports of the ERR area, each in ``12-errors/<id>/``. |
| [`_field_runs`](#nbreport-testsuite-field-runs) | Append a complex field (``DOCPROPERTY`` / ``TOC``) with *instr* and the cached *text* to python-docx paragraph *p*. |
| [`_custom_properties`](#nbreport-testsuite-custom-properties) | Add custom document properties (*File ▸ Info ▸ Properties ▸ Advanced ▸ Custom*) to a .docx. |
| [`_base_document`](#nbreport-testsuite-base-document) | A python-docx document with a title page (title, number, revision, author, date) and a revision table. |
| [`_templates`](#nbreport-testsuite-templates) | The Word documents of the TPL area and the check report; returns their paths. |
| [`_templates.save`](#nbreport-testsuite-templates-save) | Save python-docx *doc* as templates/<name>; returns the path. |
| [`_md_cell`](#nbreport-testsuite-md-cell) | Text for a cell of a Markdown table. |
| [`checklist`](#nbreport-testsuite-checklist) | ``MANUAL-TESTS.md``: how to use the suite, then every case by area. |
| [`_rows`](#nbreport-testsuite-rows) | One row per case for the results sheet. |
| [`results_sheet`](#nbreport-testsuite-results-sheet) | ``results.xlsx`` with a Result drop-down and a summary sheet (``results.csv`` without openpyxl). |
| [`new_testsuite`](#nbreport-testsuite-new-testsuite) | Write the manual test suite into *folder* (new or empty); returns the main files written. |
| [`notebooks`](#nbreport-testsuite-notebooks) | The test notebooks under a suite folder, in order (not checkpoints). |
| [`run_notebook`](#nbreport-testsuite-run-notebook) | Run every cell of the notebook at *path* in a new kernel of this Python, in the notebook's folder, as *Run All* would but without stopping at a cell that ends with an error, and save it with the outputs. Returns the lines for the log (cells that ended with an error); raises if the kernel can't be started. |
| [`export_all`](#nbreport-testsuite-export-all) | Export every test notebook under *folder* (with *run*, run and save each first, except the broken reports in 12-errors); returns the path of ``export-log.txt`` and its lines. |

<a id="nbreport-testsuite-front"></a>

#### `_front`

```python
_front(title: str, docno: str, extra: str='', revisions: bool=True, template: str='') -> str
```

The front matter of a test report.

*Called from:* [`area_notebook`](#nbreport-testsuite-area-notebook), [`_templates`](#nbreport-testsuite-templates)

<sub>line 76</sub>

<a id="nbreport-testsuite-quote"></a>

#### `_quote`

```python
_quote(text: str) -> str
```

*text* as Markdown block-quote lines.

*Called from:* [`case_header`](#nbreport-testsuite-case-header), [`pyreport.model.markdown_out._Blocks.block`](#pyreport-model-markdown-out-blocks-block)

<sub>line 90</sub>

<a id="nbreport-testsuite-expectation"></a>

#### `expectation`

```python
expectation(case: Case) -> Tuple[str, str]
```

("Expected", text) for checks and error cases; ("Write down", text without its own "Write down") for
probes.

*Called from:* [`case_header`](#nbreport-testsuite-case-header), [`checklist`](#nbreport-testsuite-checklist)

<sub>line 95</sub>

<a id="nbreport-testsuite-case-header"></a>

#### `case_header`

```python
case_header(case: Case) -> str
```

The Markdown cell before a case's cells: its id, title, kind and expected result.

*Called from:* [`area_notebook`](#nbreport-testsuite-area-notebook)

<sub>line 107</sub>

<a id="nbreport-testsuite-nb"></a>

#### `_nb`

```python
_nb(cells: List[dict]) -> str
```

nbformat 4 JSON for *cells*.

*Called from:* [`area_notebook`](#nbreport-testsuite-area-notebook), [`_error_folders`](#nbreport-testsuite-error-folders), [`_templates`](#nbreport-testsuite-templates)

<sub>line 113</sub>

<a id="nbreport-testsuite-area-notebook"></a>

#### `area_notebook`

```python
area_notebook(area: Area, attachments: Optional[Dict[str, bytes]]=None) -> str
```

The test notebook of an area: front matter, the area's heading, the setup cell and every case.

*Called from:* [`_area_folder`](#nbreport-testsuite-area-folder)

<sub>line 121</sub>

<a id="nbreport-testsuite-png"></a>

#### `_png`

```python
_png(path: str, text: str, size: Tuple[float, float], color: str) -> None
```

A labelled sample picture drawn with matplotlib (PNG or JPEG by the file extension).

*Called from:* [`nbreport.wordtemplate.write_check`](#nbreport-wordtemplate-write-check), [`_pictures`](#nbreport-testsuite-pictures), [`_attachment_png`](#nbreport-testsuite-attachment-png), [`_error_folders`](#nbreport-testsuite-error-folders)

<sub>line 149</sub>

<a id="nbreport-testsuite-pictures"></a>

#### `_pictures`

```python
_pictures(folder: str) -> None
```

``images/wide.png``, ``tall.png``, ``small.png`` and ``source/photo.jpg``.

*Called from:* [`_area_folder`](#nbreport-testsuite-area-folder), [`_templates`](#nbreport-testsuite-templates)

<sub>line 163</sub>

<a id="nbreport-testsuite-attachment-png"></a>

#### `_attachment_png`

```python
_attachment_png() -> bytes
```

The picture pasted into PIC-11's Markdown cell.

*Called from:* [`_area_folder`](#nbreport-testsuite-area-folder)

<sub>line 174</sub>

<a id="nbreport-testsuite-write"></a>

#### `_write`

```python
_write(path: str, text: str) -> None
```

Write *text* to *path* (UTF-8), making the folder.

*Called from:* [`nbreport.files.save_annotation`](#nbreport-files-save-annotation), [`nbreport.files.extract_attachments`](#nbreport-files-extract-attachments), [`_area_folder`](#nbreport-testsuite-area-folder), [`_error_folders`](#nbreport-testsuite-error-folders), [`_templates`](#nbreport-testsuite-templates), [`new_testsuite`](#nbreport-testsuite-new-testsuite), [`run_notebook`](#nbreport-testsuite-run-notebook), [`export_all`](#nbreport-testsuite-export-all)

<sub>line 185</sub>

<a id="nbreport-testsuite-area-folder"></a>

#### `_area_folder`

```python
_area_folder(root: str, area: Area) -> str
```

Write an area's report folder; returns the notebook's path.

*Called from:* [`new_testsuite`](#nbreport-testsuite-new-testsuite)

<sub>line 192</sub>

<a id="nbreport-testsuite-error-folders"></a>

#### `_error_folders`

```python
_error_folders(root: str) -> List[str]
```

The broken reports of the ERR area, each in ``12-errors/<id>/``.

*Called from:* [`new_testsuite`](#nbreport-testsuite-new-testsuite)

<sub>line 239</sub>

<a id="nbreport-testsuite-field-runs"></a>

#### `_field_runs`

```python
_field_runs(p, instr: str, text: str) -> None
```

Append a complex field (``DOCPROPERTY`` / ``TOC``) with *instr* and the cached *text* to python-docx
paragraph *p*.

*Called from:* [`_templates`](#nbreport-testsuite-templates)

<sub>line 265</sub>

<a id="nbreport-testsuite-custom-properties"></a>

#### `_custom_properties`

```python
_custom_properties(path: str, props: Dict[str, str]) -> None
```

Add custom document properties (*File ▸ Info ▸ Properties ▸ Advanced ▸ Custom*) to a .docx.

*Called from:* [`_templates`](#nbreport-testsuite-templates)

<sub>line 284</sub>

<a id="nbreport-testsuite-base-document"></a>

#### `_base_document`

```python
_base_document(heading_text: bool=True, revision_table: bool=True)
```

A python-docx document with a title page (title, number, revision, author, date) and a revision table.

*Called from:* [`_templates`](#nbreport-testsuite-templates)

<sub>line 313</sub>

<a id="nbreport-testsuite-templates"></a>

#### `_templates`

```python
_templates(root: str) -> List[str]
```

The Word documents of the TPL area and the check report; returns their paths.

*Called from:* [`new_testsuite`](#nbreport-testsuite-new-testsuite)

<sub>line 332</sub>

<a id="nbreport-testsuite-templates-save"></a>

#### `_templates.save`

```python
save(doc, name)
```

Save python-docx *doc* as templates/<name>; returns the path.

*Called from:* [`nbreport.inputs.clipboard_png`](#nbreport-inputs-clipboard-png), [`nbreport.inputs._to_png`](#nbreport-inputs-to-png), [`nbreport.figures._image_of`](#nbreport-figures-image-of), [`nbreport.wordtemplate.convert_template`](#nbreport-wordtemplate-convert-template), [`nbreport.wordtemplate.make_profile`](#nbreport-wordtemplate-make-profile), [`nbreport.template.example_workbook`](#nbreport-template-example-workbook), [`_templates`](#nbreport-testsuite-templates), [`results_sheet`](#nbreport-testsuite-results-sheet), [`pyreport.export.docx_writer.export_docx`](#pyreport-export-docx-writer-export-docx), [`pyreport.export.sample_template.build_sample_template`](#pyreport-export-sample-template-build-sample-template), [`pyreport.pictures.image_png`](#pyreport-pictures-image-png)

<sub>line 340</sub>

<a id="nbreport-testsuite-md-cell"></a>

#### `_md_cell`

```python
_md_cell(text: str) -> str
```

Text for a cell of a Markdown table.

<sub>line 453</sub>

<a id="nbreport-testsuite-checklist"></a>

#### `checklist`

```python
checklist() -> str
```

``MANUAL-TESTS.md``: how to use the suite, then every case by area.

*Called from:* [`new_testsuite`](#nbreport-testsuite-new-testsuite)

<sub>line 458</sub>

<a id="nbreport-testsuite-rows"></a>

#### `_rows`

```python
_rows() -> List[List[str]]
```

One row per case for the results sheet.

*Called from:* [`results_sheet`](#nbreport-testsuite-results-sheet)

<sub>line 513</sub>

<a id="nbreport-testsuite-results-sheet"></a>

#### `results_sheet`

```python
results_sheet(path_base: str) -> str
```

``results.xlsx`` with a Result drop-down and a summary sheet (``results.csv`` without openpyxl).

*Called from:* [`new_testsuite`](#nbreport-testsuite-new-testsuite)

<sub>line 526</sub>

<a id="nbreport-testsuite-new-testsuite"></a>

#### `new_testsuite`

```python
new_testsuite(folder: str) -> List[str]
```

Write the manual test suite into *folder* (new or empty); returns the main files written.

*Called from:* [`nbreport.__main__.main`](#nbreport-main-main)

<sub>line 593</sub>

<a id="nbreport-testsuite-notebooks"></a>

#### `notebooks`

```python
notebooks(folder: str) -> List[str]
```

The test notebooks under a suite folder, in order (not checkpoints).

*Called from:* [`export_all`](#nbreport-testsuite-export-all)

<sub>line 614</sub>

<a id="nbreport-testsuite-run-notebook"></a>

#### `run_notebook`

```python
run_notebook(path: str, timeout: int=300) -> List[str]
```

Run every cell of the notebook at *path* in a new kernel of this Python, in the notebook's folder, as
*Run All* would but without stopping at a cell that ends with an error, and save it with the outputs.
Returns the lines for the log (cells that ended with an error); raises if the kernel can't be started.

*Called from:* [`export_all`](#nbreport-testsuite-export-all)

<sub>line 623</sub>

<a id="nbreport-testsuite-export-all"></a>

#### `export_all`

```python
export_all(folder: str, run: bool=True) -> Tuple[str, List[str]]
```

Export every test notebook under *folder* (with *run*, run and save each first, except the broken reports
in 12-errors); returns the path of ``export-log.txt`` and its lines.

*Called from:* [`nbreport.__main__.main`](#nbreport-main-main)

<sub>line 659</sub>

<a id="mod-nbreport-testsuite-cases"></a>

### nbreport.testsuite_cases

`python/nbreport/nbreport/testsuite_cases.py`

The test cases of the manual test suite (``python -m nbreport testsuite``), as data.

Each :class:`Area` is one part of nbreport.  An area with cells becomes a test notebook in a folder of its own.
Each :class:`Case` adds a heading cell with its id, what to do and what to expect, then the cells that test it, so
the exported Word document shows each expectation next to its result.  Areas without cells (templates, command line,
VS Code) are steps to follow by hand.  :mod:`nbreport.testsuite` turns this data into the notebooks, the Word
templates, ``MANUAL-TESTS.md`` and the results sheet.

Kinds of case:

* ``check``  -- a feature that should work as described
* ``error``  -- a deliberate mistake: the expected message (and that nothing else breaks) is the test
* ``probe``  -- a feature that may not exist; write down what happens, so missing features are found

Write expectations with Markdown syntax in backticks (`` `@fig:x` ``): the text goes into the notebook, and
unquoted syntax would be turned into references there.

| Name | What it does |
|---|---|
| [`md`](#nbreport-testsuite-cases-md) | A Markdown cell for a test case. |
| [`py`](#nbreport-testsuite-cases-py) | A code cell for a test case, with optional cell tags (``remove-cell``). |
| [`Case`](#nbreport-testsuite-cases-case) | One test: an id (``TBL-03``), a short title, what should happen, the cells that test it, its kind and, for tests outside a notebook, the steps. |
| [`Area`](#nbreport-testsuite-cases-area) | A part of nbreport: the id prefix, the folder its notebook goes in ("" for no notebook), a title, a text for the checklist, the extra front-matter lines, the files the folder needs and the cases. |
| [`C`](#nbreport-testsuite-cases-c) | Shorthand for a :class:`Case`. |

<a id="nbreport-testsuite-cases-md"></a>

#### `md`

```python
md(text: str) -> Cell
```

A Markdown cell for a test case.

*Called from:* [`nbreport.tour.tour_notebook_json`](#nbreport-tour-tour-notebook-json)

<sub>line 27</sub>

<a id="nbreport-testsuite-cases-py"></a>

#### `py`

```python
py(text: str, *tags: str) -> Cell
```

A code cell for a test case, with optional cell tags (``remove-cell``).

<sub>line 32</sub>

<a id="nbreport-testsuite-cases-case"></a>

#### `Case`

```python
class Case
```

One test: an id (``TBL-03``), a short title, what should happen, the cells that test it, its kind and, for
tests outside a notebook, the steps.

<sub>line 38</sub>

<a id="nbreport-testsuite-cases-area"></a>

#### `Area`

```python
class Area
```

A part of nbreport: the id prefix, the folder its notebook goes in ("" for no notebook), a title, a text for
the checklist, the extra front-matter lines, the files the folder needs and the cases.

<sub>line 50</sub>

<a id="nbreport-testsuite-cases-c"></a>

#### `C`

```python
C(id: str, title: str, expected: str, *cells: Cell, kind: str='check', how: str='') -> Case
```

Shorthand for a :class:`Case`.

<sub>line 64</sub>

<a id="mod-nbreport-vsix"></a>

### nbreport.vsix

`python/nbreport/nbreport/vsix.py`

Packaging and installing the VS Code extension (nbreport/vscode-extension) without Node tools.

A ``.vsix`` is a zip archive: ``extension/`` with the extension's files, an
``extension.vsixmanifest`` and ``[Content_Types].xml``.  VS Code installs it
with ``code --install-extension``; nothing goes to the Marketplace.

| Name | What it does |
|---|---|
| [`manifest`](#nbreport-vsix-manifest) | The extension.vsixmanifest of the .vsix package, filled from package.json (name, version, publisher, description, VS Code engine). |
| [`build_vsix`](#nbreport-vsix-build-vsix) | Package the extension from *ext_dir* (default: the one next to this install); returns the .vsix path. |
| [`code_cli`](#nbreport-vsix-code-cli) | VS Code's command-line tool (``code``). |
| [`install`](#nbreport-vsix-install) | Install the extension into VS Code; returns what VS Code printed. |

<a id="nbreport-vsix-manifest"></a>

#### `manifest`

```python
manifest(pkg: dict) -> str
```

The extension.vsixmanifest of the .vsix package, filled from package.json (name, version, publisher,
description, VS Code engine).

*Called from:* [`build_vsix`](#nbreport-vsix-build-vsix)

<sub>line 33</sub>

<a id="nbreport-vsix-build-vsix"></a>

#### `build_vsix`

```python
build_vsix(target: Optional[str]=None, ext_dir: Optional[str]=None) -> str
```

Package the extension from *ext_dir* (default: the one next to this install); returns the .vsix path.

*Called from:* [`install`](#nbreport-vsix-install), [`nbreport.__main__.main`](#nbreport-main-main)

<sub>line 67</sub>

<a id="nbreport-vsix-code-cli"></a>

#### `code_cli`

```python
code_cli() -> Optional[str]
```

VS Code's command-line tool (``code``).

*Called from:* [`install`](#nbreport-vsix-install)

<sub>line 83</sub>

<a id="nbreport-vsix-install"></a>

#### `install`

```python
install(extensions_dir: Optional[str]=None, vsix: Optional[str]=None, ext_dir: Optional[str]=None) -> str
```

Install the extension into VS Code; returns what VS Code printed.

*vsix*: a ready ``.vsix`` to install.  *ext_dir*: build one from this
extension-source folder (the kit's ``vscode-extension``).  Neither: build
from the source next to this installation.

*Called from:* [`nbreport.__main__.main`](#nbreport-main-main)

<sub>line 96</sub>

<a id="mod-nbreport-main"></a>

### nbreport.__main__

`python/nbreport/nbreport/__main__.py`

``python -m nbreport <command>``: new, tour, export, references, template, paste, add-data, annotate, sketch, extract, pack, unpack.

| Name | What it does |
|---|---|
| [`main`](#nbreport-main-main) | The command line: python -m nbreport COMMAND .... |

<a id="nbreport-main-main"></a>

#### `main`

```python
main(argv: Optional[List[str]]=None) -> int
```

The command line: python -m nbreport COMMAND ....

Builds the argument parser (one sub-command per task: new, export, tour, template, references, paste,
add-data, annotate, sketch, extract, pack, unpack, vscode, install-extension, restore-js), runs the command
and returns the exit code (0 ok, 1 error). Any error is printed as one line ("nbreport: <reason>") instead of
a traceback, because the commands usually run in a VS Code task terminal (NBREPORT_DEBUG=1 shows it).

*Called from:* [`pyreport.export.helper.main`](#pyreport-export-helper-main)

<sub>line 11</sub>

---

## PyReport: the document model

<a id="mod-pyreport-model-schema"></a>

### pyreport.model.schema

`python/pyreport/pyreport/model/schema.py`

Node and mark types of a PyReport document (ProseMirror-style JSON).

A document is ``{"type": "doc", "content": [block, ...]}``.  Every node is a
dict with ``type`` and, where relevant, ``attrs``, ``content``, ``marks`` and
(text nodes only) ``text``.  The names follow TipTap's where TipTap has the
node, so the editor (M2) can use the JSON as is.

:func:`normalize` maps any valid document to the one Markdown represents,
e.g. adjacent text with the same marks is merged, empty paragraphs are
dropped and whitespace at the edges of emphasis moves outside it.  The
round-trip guarantee is ``parse(serialize(d)) == normalize(d)``.

| Name | What it does |
|---|---|
| [`link_ok`](#pyreport-model-schema-link-ok) | Link and image targets the parser accepts (scripts and non-image data: URLs are refused). |
| [`normalize_url`](#pyreport-model-schema-normalize-url) | The form Markdown parsing produces (percent-encoded, punycode host names). |
| [`SchemaError`](#pyreport-model-schema-schemaerror) | A document (or node) doesn't follow the schema: unknown node type or attribute, bad id, wrong nesting. |
| [`inline_math_ok`](#pyreport-model-schema-inline-math-ok) | Inline math that ``$...$`` can hold: one line, no edge spaces, ``$`` escaped, no trailing backslash. |
| [`text`](#pyreport-model-schema-text) | A text node, with marks (bold, italic, code, link, highlight ...) if given. |
| [`mark`](#pyreport-model-schema-mark) | A mark ({"type": "bold"} or {"type": "link", "attrs": {...}}). |
| [`node`](#pyreport-model-schema-node) | A block or inline node of type *kind* with its default attributes (from BLOCKS/INLINES) updated by *attrs*; SchemaError for an unknown type or attribute. |
| [`doc`](#pyreport-model-schema-doc) | A document node holding *content* (the top-level blocks). |
| [`attrs_of`](#pyreport-model-schema-attrs-of) | A node's attributes with the schema defaults filled in. |
| [`walk`](#pyreport-model-schema-walk) | The node and all nodes inside it, depth first (e.g. to find every citation or picture). |
| [`validate`](#pyreport-model-schema-validate) | Raise :class:`SchemaError` if *d* is not a valid document. |
| [`_check_keys`](#pyreport-model-schema-check-keys) | SchemaError if a node has keys other than *allowed*. |
| [`_check_attrs`](#pyreport-model-schema-check-attrs) | Check a node's attributes against its schema entry (no unknown ones, a valid id) and return them with defaults filled in. |
| [`_str`](#pyreport-model-schema-str) | SchemaError unless *v* is text (or None when allowed). |
| [`_block`](#pyreport-model-schema-block) | Validate one block node and, recursively, what it contains: headings 1-6, the right children for lists, tables, directives, figures, code blocks, math ...; *parent* is used in the error message. |
| [`_extra`](#pyreport-model-schema-extra) | Validate a node's "extra" attributes (text values only; keys the schema uses itself are not allowed). |
| [`_inlines`](#pyreport-model-schema-inlines) | Validate the inline nodes of a paragraph, heading, caption or table cell (text, hardBreak, image, math, citation, ref, field ...) and their marks. |
| [`_clean_attrs`](#pyreport-model-schema-clean-attrs) | Fill defaults so equal documents compare equal. |
| [`_mark_key`](#pyreport-model-schema-mark-key) | Sort key that puts marks in their canonical order (by _MARK_RANK, then attributes). |
| [`_norm_marks`](#pyreport-model-schema-norm-marks) | Marks in canonical order; links keep only href and title, other marks lose their attributes. |
| [`_same_marks`](#pyreport-model-schema-same-marks) | True if two inline nodes have the same marks (they can be merged). |
| [`_has`](#pyreport-model-schema-has) | True if an inline node carries a mark of type *kind*. |
| [`_without`](#pyreport-model-schema-without) | A copy of an inline node without marks of type *kind*. |
| [`_split_ws`](#pyreport-model-schema-split-ws) | Split edge whitespace of a text node into its own node (same marks). |
| [`_merge`](#pyreport-model-schema-merge) | Merge neighbouring text nodes with the same marks and drop empty ones. |
| [`normalize_inlines`](#pyreport-model-schema-normalize-inlines) | Inline content in the form Markdown represents it: marks in canonical order, line breaks in text become spaces, whitespace moved out of emphasis, citations and refs cleaned, leading/trailing/double hard breaks dropped, neighbouring text merged. |
| [`_link_attrs`](#pyreport-model-schema-link-attrs) | The attributes of an inline node's link mark, or None. |
| [`S_text`](#pyreport-model-schema-s-text) | A plain text node (no marks). |
| [`_pair_ok`](#pyreport-model-schema-pair-ok) | True if block *b* can follow block *a* on the next line without an empty line in between (CommonMark: e.g. a list or heading can interrupt a paragraph). Used to decide where normalize keeps blocks tight. |
| [`_can_be_tight`](#pyreport-model-schema-can-be-tight) | A tight list is written without blank lines; that only works if no blocks merge. |
| [`_must_be_tight`](#pyreport-model-schema-must-be-tight) | Lists where looseness cannot show: a single item with at most one block, or no paragraph directly in any item (tight/loose only changes paragraphs). |
| [`normalize`](#pyreport-model-schema-normalize) | The document Markdown can represent (see module docstring). Does not modify *d*. |
| [`_norm_blocks`](#pyreport-model-schema-norm-blocks) | Normalise a list of blocks, dropping those that normalise to nothing (empty paragraphs). |
| [`_norm_block`](#pyreport-model-schema-norm-block) | Normalise one block: inline content via normalize_inlines, empty paragraphs/captions removed, headings on one line, figure and grid picture URLs and captions cleaned, code without trailing newlines, math without trailing spaces; containers recursively. |

<a id="pyreport-model-schema-link-ok"></a>

#### `link_ok`

```python
link_ok(url: str) -> bool
```

Link and image targets the parser accepts (scripts and non-image data: URLs are refused).

*Called from:* [`_inlines`](#pyreport-model-schema-inlines), [`normalize_inlines`](#pyreport-model-schema-normalize-inlines)

<sub>line 28</sub>

<a id="pyreport-model-schema-normalize-url"></a>

#### `normalize_url`

```python
normalize_url(url: str) -> str
```

The form Markdown parsing produces (percent-encoded, punycode host names).

*Called from:* [`normalize_inlines`](#pyreport-model-schema-normalize-inlines), [`_norm_block`](#pyreport-model-schema-norm-block)

<sub>line 34</sub>

<a id="pyreport-model-schema-schemaerror"></a>

#### `SchemaError`

```python
class SchemaError(ValueError)
```

A document (or node) doesn't follow the schema: unknown node type or attribute, bad id, wrong nesting.

<sub>line 102</sub>

<a id="pyreport-model-schema-inline-math-ok"></a>

#### `inline_math_ok`

```python
inline_math_ok(latex: str) -> bool
```

Inline math that ``$...$`` can hold: one line, no edge spaces, ``$`` escaped, no trailing backslash.

*Called from:* [`_inlines`](#pyreport-model-schema-inlines)

<sub>line 107</sub>

<a id="pyreport-model-schema-text"></a>

#### `text`

```python
text(value: str, marks: Optional[List[Node]]=None) -> Node
```

A text node, with marks (bold, italic, code, link, highlight ...) if given.

*Called from:* [`nbreport.convert.html_paragraphs`](#nbreport-convert-html-paragraphs), [`nbreport.convert.html_paragraphs.add`](#nbreport-convert-html-paragraphs-add), [`nbreport.tour._draw_pictures`](#nbreport-tour-draw-pictures), [`nbreport.testsuite._png`](#nbreport-testsuite-png), [`pyreport.model.markdown_in._Converter.block`](#pyreport-model-markdown-in-converter-block), [`pyreport.model.markdown_in._Converter.code`](#pyreport-model-markdown-in-converter-code), [`pyreport.model.markdown_in._Converter.inlines`](#pyreport-model-markdown-in-converter-inlines), [`pyreport.model.markdown_in.caption_inlines`](#pyreport-model-markdown-in-caption-inlines), [`pyreport.model.markdown_out._Inline.node`](#pyreport-model-markdown-out-inline-node), [`pyreport.model.measure.new_table`](#pyreport-model-measure-new-table), [`pyreport.export.docx_writer.DocxWriter.outputs`](#pyreport-export-docx-writer-docxwriter-outputs), [`pyreport.persistence.bundle._load`](#pyreport-persistence-bundle-load)

<sub>line 126</sub>

<a id="pyreport-model-schema-mark"></a>

#### `mark`

```python
mark(kind: str, **attrs: Any) -> Node
```

A mark ({"type": "bold"} or {"type": "link", "attrs": {...}}).

<sub>line 134</sub>

<a id="pyreport-model-schema-node"></a>

#### `node`

```python
node(kind: str, content: Optional[List[Node]]=None, **attrs: Any) -> Node
```

A block or inline node of type *kind* with its default attributes (from BLOCKS/INLINES) updated by *attrs*;
SchemaError for an unknown type or attribute.

*Called from:* [`pyreport.model.markdown_in._Converter.block`](#pyreport-model-markdown-in-converter-block), [`pyreport.model.markdown_in._Converter.code`](#pyreport-model-markdown-in-converter-code), [`pyreport.model.markdown_in._Converter.directive_node`](#pyreport-model-markdown-in-converter-directive-node), [`pyreport.model.markdown_in._Converter.known_directive`](#pyreport-model-markdown-in-converter-known-directive), [`pyreport.model.markdown_in._Converter.inlines`](#pyreport-model-markdown-in-converter-inlines), [`pyreport.model.markdown_out._Inline.write`](#pyreport-model-markdown-out-inline-write)

<sub>line 142</sub>

<a id="pyreport-model-schema-doc"></a>

#### `doc`

```python
doc(content: List[Node]) -> Node
```

A document node holding *content* (the top-level blocks).

<sub>line 162</sub>

<a id="pyreport-model-schema-attrs-of"></a>

#### `attrs_of`

```python
attrs_of(n: Node) -> Dict[str, Any]
```

A node's attributes with the schema defaults filled in.

*Called from:* [`pyreport.model.markdown_out._Inline.node`](#pyreport-model-markdown-out-inline-node), [`pyreport.model.markdown_out._Blocks.block`](#pyreport-model-markdown-out-blocks-block), [`pyreport.model.markdown_out._Blocks.table`](#pyreport-model-markdown-out-blocks-table), [`pyreport.model.markdown_out._Blocks.list`](#pyreport-model-markdown-out-blocks-list), [`pyreport.model.document.ReportDocument.code_blocks`](#pyreport-model-document-reportdocument-code-blocks), [`pyreport.model.document.ReportDocument.executable_items`](#pyreport-model-document-reportdocument-executable-items), [`pyreport.model.document.ReportDocument.cross_refs`](#pyreport-model-document-reportdocument-cross-refs), [`pyreport.model.document.ReportDocument.broken_refs`](#pyreport-model-document-reportdocument-broken-refs), [`pyreport.model.document.ReportDocument.broken_refs.ok`](#pyreport-model-document-reportdocument-broken-refs-ok), [`pyreport.model.document.ReportDocument.citation_keys`](#pyreport-model-document-reportdocument-citation-keys), [`pyreport.model.structure.is_appendices_marker`](#pyreport-model-structure-is-appendices-marker), [`pyreport.model.structure.plain`](#pyreport-model-structure-plain), [`pyreport.model.structure._caption_text`](#pyreport-model-structure-caption-text), [`pyreport.model.structure.kind_of`](#pyreport-model-structure-kind-of), [`pyreport.model.structure._walk_top`](#pyreport-model-structure-walk-top), [`pyreport.model.structure.structure`](#pyreport-model-structure-structure), [`pyreport.model.measure.roles_of`](#pyreport-model-measure-roles-of), [`pyreport.model.measure._cell_text`](#pyreport-model-measure-cell-text), [`pyreport.export.docx_writer.DocxWriter.__init__`](#pyreport-export-docx-writer-docxwriter-init), [`pyreport.export.docx_writer.DocxWriter.__init__.field_value`](#pyreport-export-docx-writer-docxwriter-init-field-value), [`pyreport.export.docx_writer.DocxWriter.inlines`](#pyreport-export-docx-writer-docxwriter-inlines), [`pyreport.export.docx_writer.DocxWriter.field_text`](#pyreport-export-docx-writer-docxwriter-field-text), [`pyreport.export.docx_writer.DocxWriter.citation_text`](#pyreport-export-docx-writer-docxwriter-citation-text), [`pyreport.export.docx_writer.DocxWriter.cross_ref`](#pyreport-export-docx-writer-docxwriter-cross-ref), [`pyreport.export.docx_writer.DocxWriter.block`](#pyreport-export-docx-writer-docxwriter-block), [`pyreport.export.docx_writer.DocxWriter.table`](#pyreport-export-docx-writer-docxwriter-table), [`pyreport.export.docx_writer.DocxWriter.sheet_figure`](#pyreport-export-docx-writer-docxwriter-sheet-figure), [`pyreport.export.docx_writer.DocxWriter.measurement_results`](#pyreport-export-docx-writer-docxwriter-measurement-results), [`pyreport.export.docx_writer.DocxWriter.math_block`](#pyreport-export-docx-writer-docxwriter-math-block), [`pyreport.export.docx_writer.DocxWriter.code_block`](#pyreport-export-docx-writer-docxwriter-code-block)

<sub>line 167</sub>

<a id="pyreport-model-schema-walk"></a>

#### `walk`

```python
walk(n: Node) -> Iterable[Node]
```

The node and all nodes inside it, depth first (e.g. to find every citation or picture).

*Called from:* [`nbreport.convert._Converter._cites`](#nbreport-convert-converter-cites), [`nbreport.files.restore_js`](#nbreport-files-restore-js), [`nbreport.files.pack`](#nbreport-files-pack), [`nbreport.testsuite.notebooks`](#nbreport-testsuite-notebooks), [`pyreport.model.markdown_in.assign_ids`](#pyreport-model-markdown-in-assign-ids), [`pyreport.model.markdown_in._alt_text`](#pyreport-model-markdown-in-alt-text), [`pyreport.model.markdown_in._alt_text.walk`](#pyreport-model-markdown-in-alt-text-walk), [`pyreport.model.document.ReportDocument.nodes`](#pyreport-model-document-reportdocument-nodes), [`pyreport.model.structure._walk_top`](#pyreport-model-structure-walk-top)

<sub>line 175</sub>

<a id="pyreport-model-schema-validate"></a>

#### `validate`

```python
validate(d: Node) -> None
```

Raise :class:`SchemaError` if *d* is not a valid document.

*Called from:* [`pyreport.model.markdown_out.to_markdown`](#pyreport-model-markdown-out-to-markdown), [`pyreport.model.document.ReportDocument.from_markdown`](#pyreport-model-document-reportdocument-from-markdown), [`pyreport.model.document.ReportDocument.set_content`](#pyreport-model-document-reportdocument-set-content)

<sub>line 184</sub>

<a id="pyreport-model-schema-check-keys"></a>

#### `_check_keys`

```python
_check_keys(n: Node, allowed) -> None
```

SchemaError if a node has keys other than *allowed*.

*Called from:* [`validate`](#pyreport-model-schema-validate), [`_block`](#pyreport-model-schema-block), [`_inlines`](#pyreport-model-schema-inlines)

<sub>line 193</sub>

<a id="pyreport-model-schema-check-attrs"></a>

#### `_check_attrs`

```python
_check_attrs(n: Node, spec: Dict[str, Any]) -> Dict[str, Any]
```

Check a node's attributes against its schema entry (no unknown ones, a valid id) and return them with
defaults filled in.

*Called from:* [`_block`](#pyreport-model-schema-block), [`_inlines`](#pyreport-model-schema-inlines)

<sub>line 200</sub>

<a id="pyreport-model-schema-str"></a>

#### `_str`

```python
_str(v: Any, what: str, allow_none: bool=False) -> None
```

SchemaError unless *v* is text (or None when allowed).

*Called from:* [`_block`](#pyreport-model-schema-block), [`_inlines`](#pyreport-model-schema-inlines)

<sub>line 217</sub>

<a id="pyreport-model-schema-block"></a>

#### `_block`

```python
_block(n: Node, parent: str) -> None
```

Validate one block node and, recursively, what it contains: headings 1-6, the right children for lists,
tables, directives, figures, code blocks, math ...; *parent* is used in the error message.

*Called from:* [`validate`](#pyreport-model-schema-validate)

<sub>line 225</sub>

<a id="pyreport-model-schema-extra"></a>

#### `_extra`

```python
_extra(extra: Any, t: str) -> None
```

Validate a node's "extra" attributes (text values only; keys the schema uses itself are not allowed).

*Called from:* [`_block`](#pyreport-model-schema-block)

<sub>line 360</sub>

<a id="pyreport-model-schema-inlines"></a>

#### `_inlines`

```python
_inlines(content: List[Node], parent: str) -> None
```

Validate the inline nodes of a paragraph, heading, caption or table cell (text, hardBreak, image, math,
citation, ref, field ...) and their marks.

*Called from:* [`_block`](#pyreport-model-schema-block)

<sub>line 369</sub>

<a id="pyreport-model-schema-clean-attrs"></a>

#### `_clean_attrs`

```python
_clean_attrs(n: Node) -> None
```

Fill defaults so equal documents compare equal.

*Called from:* [`normalize_inlines`](#pyreport-model-schema-normalize-inlines), [`_norm_block`](#pyreport-model-schema-norm-block)

<sub>line 449</sub>

<a id="pyreport-model-schema-mark-key"></a>

#### `_mark_key`

```python
_mark_key(m: Node)
```

Sort key that puts marks in their canonical order (by _MARK_RANK, then attributes).

<sub>line 460</sub>

<a id="pyreport-model-schema-norm-marks"></a>

#### `_norm_marks`

```python
_norm_marks(marks: Optional[List[Node]]) -> List[Node]
```

Marks in canonical order; links keep only href and title, other marks lose their attributes.

*Called from:* [`normalize_inlines`](#pyreport-model-schema-normalize-inlines)

<sub>line 465</sub>

<a id="pyreport-model-schema-same-marks"></a>

#### `_same_marks`

```python
_same_marks(a: Node, b: Node) -> bool
```

True if two inline nodes have the same marks (they can be merged).

*Called from:* [`_merge`](#pyreport-model-schema-merge)

<sub>line 478</sub>

<a id="pyreport-model-schema-has"></a>

#### `_has`

```python
_has(n: Node, kind: str) -> bool
```

True if an inline node carries a mark of type *kind*.

*Called from:* [`normalize_inlines`](#pyreport-model-schema-normalize-inlines)

<sub>line 483</sub>

<a id="pyreport-model-schema-without"></a>

#### `_without`

```python
_without(n: Node, kind: str) -> Node
```

A copy of an inline node without marks of type *kind*.

*Called from:* [`normalize_inlines`](#pyreport-model-schema-normalize-inlines)

<sub>line 488</sub>

<a id="pyreport-model-schema-split-ws"></a>

#### `_split_ws`

```python
_split_ws(n: Node, lead: bool) -> List[Node]
```

Split edge whitespace of a text node into its own node (same marks).

*Called from:* [`normalize_inlines`](#pyreport-model-schema-normalize-inlines)

<sub>line 502</sub>

<a id="pyreport-model-schema-merge"></a>

#### `_merge`

```python
_merge(nodes: List[Node]) -> List[Node]
```

Merge neighbouring text nodes with the same marks and drop empty ones.

*Called from:* [`normalize_inlines`](#pyreport-model-schema-normalize-inlines)

<sub>line 517</sub>

<a id="pyreport-model-schema-normalize-inlines"></a>

#### `normalize_inlines`

```python
normalize_inlines(content: List[Node]) -> List[Node]
```

Inline content in the form Markdown represents it: marks in canonical order, line breaks in text become
spaces, whitespace moved out of emphasis, citations and refs cleaned, leading/trailing/double hard breaks
dropped, neighbouring text merged.

*Called from:* [`nbreport.convert.html_paragraphs`](#nbreport-convert-html-paragraphs), [`_norm_block`](#pyreport-model-schema-norm-block), [`pyreport.model.markdown_in._Converter._images_then_caption`](#pyreport-model-markdown-in-converter-images-then-caption)

<sub>line 531</sub>

<a id="pyreport-model-schema-link-attrs"></a>

#### `_link_attrs`

```python
_link_attrs(n: Node)
```

The attributes of an inline node's link mark, or None.

*Called from:* [`normalize_inlines`](#pyreport-model-schema-normalize-inlines)

<sub>line 645</sub>

<a id="pyreport-model-schema-s-text"></a>

#### `S_text`

```python
S_text(value: str) -> Node
```

A plain text node (no marks).

*Called from:* [`_norm_block`](#pyreport-model-schema-norm-block)

<sub>line 653</sub>

<a id="pyreport-model-schema-pair-ok"></a>

#### `_pair_ok`

```python
_pair_ok(a: Node, b: Node) -> bool
```

True if block *b* can follow block *a* on the next line without an empty line in between (CommonMark: e.g. a
list or heading can interrupt a paragraph). Used to decide where normalize keeps blocks tight.

*Called from:* [`_can_be_tight`](#pyreport-model-schema-can-be-tight)

<sub>line 664</sub>

<a id="pyreport-model-schema-can-be-tight"></a>

#### `_can_be_tight`

```python
_can_be_tight(lst: Node) -> bool
```

A tight list is written without blank lines; that only works if no blocks merge.

*Called from:* [`_norm_block`](#pyreport-model-schema-norm-block), [`pyreport.model.markdown_out._Blocks.list`](#pyreport-model-markdown-out-blocks-list)

<sub>line 684</sub>

<a id="pyreport-model-schema-must-be-tight"></a>

#### `_must_be_tight`

```python
_must_be_tight(lst: Node) -> bool
```

Lists where looseness cannot show: a single item with at most one block,
or no paragraph directly in any item (tight/loose only changes paragraphs).

*Called from:* [`_norm_block`](#pyreport-model-schema-norm-block)

<sub>line 696</sub>

<a id="pyreport-model-schema-normalize"></a>

#### `normalize`

```python
normalize(d: Node) -> Node
```

The document Markdown can represent (see module docstring). Does not modify *d*.

*Called from:* [`pyreport.model.markdown_in.parse`](#pyreport-model-markdown-in-parse), [`pyreport.model.markdown_out.to_markdown`](#pyreport-model-markdown-out-to-markdown), [`pyreport.model.markdown_out._same`](#pyreport-model-markdown-out-same), [`pyreport.model.document.ReportDocument.set_content`](#pyreport-model-document-reportdocument-set-content)

<sub>line 705</sub>

<a id="pyreport-model-schema-norm-blocks"></a>

#### `_norm_blocks`

```python
_norm_blocks(blocks: List[Node], top: bool=False) -> List[Node]
```

Normalise a list of blocks, dropping those that normalise to nothing (empty paragraphs).

*Called from:* [`normalize`](#pyreport-model-schema-normalize), [`_norm_block`](#pyreport-model-schema-norm-block)

<sub>line 712</sub>

<a id="pyreport-model-schema-norm-block"></a>

#### `_norm_block`

```python
_norm_block(b: Node) -> Optional[Node]
```

Normalise one block: inline content via normalize_inlines, empty paragraphs/captions removed, headings on
one line, figure and grid picture URLs and captions cleaned, code without trailing newlines, math without
trailing spaces; containers recursively.

*Called from:* [`_norm_blocks`](#pyreport-model-schema-norm-blocks)

<sub>line 723</sub>

<a id="mod-pyreport-model-attrs"></a>

### pyreport.model.attrs

`python/pyreport/pyreport/model/attrs.py`

The attribute syntax ``{#id .class key=value key="quoted value"}``.

Used after headings, code fence info strings, display equations, images and
directive names.  Parsing is strict: a brace group that is not entirely
valid attribute syntax is not an attribute block (it stays text).

| Name | What it does |
|---|---|
| [`valid_id`](#pyreport-model-attrs-valid-id) | True if *value* can be an id/label: letters, digits and _ : . - (ID_RE), not ending in . : or -. |
| [`is_label`](#pyreport-model-attrs-is-label) | A user-facing label (``fig:gain``) as opposed to a hidden id (``_b7f3``). |
| [`Attrs`](#pyreport-model-attrs-attrs) | Parsed {#id .class key=value} attributes: the id (label), the classes and the key=value pairs. |
| [`Attrs.is_empty`](#pyreport-model-attrs-attrs-is-empty) | True if there is no id, class or value. |
| [`parse_attrs`](#pyreport-model-attrs-parse-attrs) | Parse the inside of ``{...}`` (without the braces); None if it is not valid attribute syntax. |
| [`_quoted`](#pyreport-model-attrs-quoted) | Read a double-quoted value starting at text[i] == '"'; backslash escapes \ and ". |
| [`format_value`](#pyreport-model-attrs-format-value) | An attribute value for writing back: bare if it is safe (width=70%), else double-quoted with escapes. |
| [`format_attrs`](#pyreport-model-attrs-format-attrs) | ``{#id .cls key=value}``; empty string when there is nothing to write. |
| [`split_trailing_attrs`](#pyreport-model-attrs-split-trailing-attrs) | Split ``"Title {#sec:x}"`` into ``("Title", Attrs)``. |

<a id="pyreport-model-attrs-valid-id"></a>

#### `valid_id`

```python
valid_id(value: str) -> bool
```

True if *value* can be an id/label: letters, digits and _ : . - (ID_RE), not ending in . : or -.

*Called from:* [`pyreport.model.schema._check_attrs`](#pyreport-model-schema-check-attrs), [`pyreport.model.schema._inlines`](#pyreport-model-schema-inlines), [`is_label`](#pyreport-model-attrs-is-label), [`parse_attrs`](#pyreport-model-attrs-parse-attrs)

<sub>line 22</sub>

<a id="pyreport-model-attrs-is-label"></a>

#### `is_label`

```python
is_label(value: Optional[str]) -> bool
```

A user-facing label (``fig:gain``) as opposed to a hidden id (``_b7f3``).

*Called from:* [`nbreport.figures._sub_label`](#nbreport-figures-sub-label), [`nbreport.convert._Converter._markdown_labels`](#nbreport-convert-converter-markdown-labels), [`nbreport.convert._Converter._collect_aliases`](#nbreport-convert-converter-collect-aliases), [`nbreport.convert._Converter.code_cell`](#nbreport-convert-converter-code-cell), [`pyreport.model.markdown_in.rule_bare_ref`](#pyreport-model-markdown-in-rule-bare-ref), [`pyreport.model.markdown_in.rule_citation_group`](#pyreport-model-markdown-in-rule-citation-group), [`pyreport.model.document.ReportDocument.labels`](#pyreport-model-document-reportdocument-labels), [`pyreport.model.structure.kind_of`](#pyreport-model-structure-kind-of), [`pyreport.model.structure.structure`](#pyreport-model-structure-structure), [`pyreport.export.docx_writer.DocxWriter.block`](#pyreport-export-docx-writer-docxwriter-block), [`pyreport.export.docx_writer.DocxWriter.sheet_figure`](#pyreport-export-docx-writer-docxwriter-sheet-figure), [`pyreport.export.docx_writer.DocxWriter.sheet_body`](#pyreport-export-docx-writer-docxwriter-sheet-body), [`pyreport.export.docx_writer.DocxWriter.measurement_results`](#pyreport-export-docx-writer-docxwriter-measurement-results), [`pyreport.export.docx_writer.DocxWriter.math_block`](#pyreport-export-docx-writer-docxwriter-math-block), [`pyreport.export.docx_writer.DocxWriter.code_block`](#pyreport-export-docx-writer-docxwriter-code-block), [`pyreport.export.docx_writer.DocxWriter.outputs`](#pyreport-export-docx-writer-docxwriter-outputs)

<sub>line 27</sub>

<a id="pyreport-model-attrs-attrs"></a>

#### `Attrs`

```python
class Attrs
```

Parsed {#id .class key=value} attributes: the id (label), the classes and the key=value pairs.

<sub>line 33</sub>

<a id="pyreport-model-attrs-attrs-is-empty"></a>

#### `Attrs.is_empty`

```python
is_empty(self) -> bool
```

True if there is no id, class or value.

*Called from:* [`nbreport.files.save_annotation`](#nbreport-files-save-annotation), [`pyreport.pictures.composite`](#pyreport-pictures-composite), [`pyreport.pictures.Compositor.picture`](#pyreport-pictures-compositor-picture)

<sub>line 39</sub>

<a id="pyreport-model-attrs-parse-attrs"></a>

#### `parse_attrs`

```python
parse_attrs(text: str) -> Optional[Attrs]
```

Parse the inside of ``{...}`` (without the braces); None if it is not valid attribute syntax.

*Called from:* [`nbreport.convert._Converter.markdown_cell`](#nbreport-convert-converter-markdown-cell), [`split_trailing_attrs`](#pyreport-model-attrs-split-trailing-attrs), [`pyreport.model.markdown_in.rule_span`](#pyreport-model-markdown-in-rule-span), [`pyreport.model.markdown_in.rule_math_block`](#pyreport-model-markdown-in-rule-math-block), [`pyreport.model.markdown_in._Converter.code`](#pyreport-model-markdown-in-converter-code), [`pyreport.model.markdown_in._Converter.directive`](#pyreport-model-markdown-in-converter-directive), [`pyreport.model.markdown_in._Converter._images_then_caption`](#pyreport-model-markdown-in-converter-images-then-caption), [`pyreport.model.markdown_in._image_widths`](#pyreport-model-markdown-in-image-widths), [`pyreport.model.markdown_in._span_attrs_at`](#pyreport-model-markdown-in-span-attrs-at)

<sub>line 44</sub>

<a id="pyreport-model-attrs-quoted"></a>

#### `_quoted`

```python
_quoted(text: str, i: int) -> Tuple[Optional[str], int]
```

Read a double-quoted value starting at text[i] == '"'; backslash escapes \ and ".

*Called from:* [`parse_attrs`](#pyreport-model-attrs-parse-attrs)

<sub>line 92</sub>

<a id="pyreport-model-attrs-format-value"></a>

#### `format_value`

```python
format_value(value: str) -> str
```

An attribute value for writing back: bare if it is safe (width=70%), else double-quoted with escapes.

*Called from:* [`format_attrs`](#pyreport-model-attrs-format-attrs)

<sub>line 109</sub>

<a id="pyreport-model-attrs-format-attrs"></a>

#### `format_attrs`

```python
format_attrs(id: Optional[str]=None, classes: Optional[List[str]]=None, values: Optional[Dict[str, str]]=None) -> str
```

``{#id .cls key=value}``; empty string when there is nothing to write.

*Called from:* [`nbreport.convert._Converter._table_captions`](#nbreport-convert-converter-table-captions), [`nbreport.convert._Converter.markdown_cell`](#nbreport-convert-converter-markdown-cell), [`nbreport.convert._Converter._measurement`](#nbreport-convert-converter-measurement), [`nbreport.convert._Converter._sheet`](#nbreport-convert-converter-sheet), [`nbreport.convert._Converter._grid`](#nbreport-convert-converter-grid), [`nbreport.convert._Converter._table`](#nbreport-convert-converter-table), [`nbreport.convert._Converter.code_cell`](#nbreport-convert-converter-code-cell), [`pyreport.model.markdown_out._Inline.node`](#pyreport-model-markdown-out-inline-node), [`pyreport.model.markdown_out._Blocks.block`](#pyreport-model-markdown-out-blocks-block)

<sub>line 116</sub>

<a id="pyreport-model-attrs-split-trailing-attrs"></a>

#### `split_trailing_attrs`

```python
split_trailing_attrs(text: str) -> Tuple[str, Optional[Attrs]]
```

Split ``"Title {#sec:x}"`` into ``("Title", Attrs)``.

The brace group must be preceded by whitespace (or be the whole text) and
not be escaped; otherwise the text is returned unchanged.

*Called from:* [`nbreport.convert._Converter._table_captions`](#nbreport-convert-converter-table-captions), [`pyreport.model.markdown_in._heading_attrs`](#pyreport-model-markdown-in-heading-attrs)

<sub>line 134</sub>

<a id="mod-pyreport-model-markdown-in"></a>

### pyreport.model.markdown_in

`python/pyreport/pyreport/model/markdown_in.py`

PyReport Markdown -> front matter + document JSON.

CommonMark (markdown-it-py) with GFM tables and strikethrough, raw HTML off,
plus the PyReport extensions (SPEC §5.1):

* YAML front matter between ``---`` lines (safe loader only)
* attributes ``{#id .class key=value}`` after headings, code fence info,
  display equations, figure images and directive names
* directives ``::: name {attrs}`` ... ``:::`` (figure, grid, sheet, table,
  measurement, bibliography, pagebreak; unknown names are kept as generic
  directives so nothing is lost)
* display math ``$$ ... $$ {#eq:x}`` and inline math ``$...$``
* inline fields ``{=expr}`` / ``{=expr:format}``
* citations ``[@key, locator; @other]`` and ``@key``; cross-references
  ``@fig:x``, ``[@fig:x]``, ``@fig:x[page]``, ``@fig:x[number]``
* attribute spans ``[text]{.bold .italic .underline .strike .highlight}``
* highlighted text ``==text==`` (a highlight mark: yellow in Word)
* task lists ``- [ ]`` / ``- [x]``, ``[TOC]``

| Name | What it does |
|---|---|
| [`MarkdownError`](#pyreport-model-markdown-in-markdownerror) | The text is not a valid PyReport document (e.g. broken front matter). |
| [`ParseResult`](#pyreport-model-markdown-in-parseresult) | What parse() returns: the front matter (*meta*), the document JSON (*doc*) and the parser's warnings (ignored attributes, bad labels ...). |
| [`new_hidden_id`](#pyreport-model-markdown-in-new-hidden-id) | An id for a block that needs one but has no label ("_" + 8 hex digits); hidden ids are never shown or written as labels. |
| [`_key_at`](#pyreport-model-markdown-in-key-at) | The citation key or label starting at *pos* (letters, digits, _ : . -), without trailing . : - (punctuation after a reference), or None. |
| [`_prev_ok`](#pyreport-model-markdown-in-prev-ok) | A bare @reference must not follow a word character (e-mail addresses). |
| [`rule_math_inline`](#pyreport-model-markdown-in-rule-math-inline) | markdown-it inline rule for $...$ inline math (registered in make_parser). Like Pandoc: no space after the opening or before the closing $, and the closing $ must not be followed by a digit, so "$5 and $10" stays text. |
| [`rule_field`](#pyreport-model-markdown-in-rule-field) | markdown-it inline rule for fields {=expr} / {=expr:format} (registered in make_parser); the expression is evaluated by the PyReport kernel. |
| [`rule_bare_ref`](#pyreport-model-markdown-in-rule-bare-ref) | markdown-it inline rule for @label and @key (registered in make_parser): a cross-reference if the name is a label (sec:, fig:, tbl:, eq:, code: ...; with [number] or [page] for other forms), else an in-text citation of a reference key. Not after a letter or digit, so e-mail addresses stay text. |
| [`_unescape`](#pyreport-model-markdown-in-unescape) | Remove Markdown backslash escapes from text (\* -> *). |
| [`rule_citation_group`](#pyreport-model-markdown-in-rule-citation-group) | markdown-it inline rule for [@a; @b, p. 4] (registered in make_parser): a citation node with one item per key and its locator text. |
| [`rule_span`](#pyreport-model-markdown-in-rule-span) | ``[text]{.bold .italic}``: emphasis that does not depend on delimiter flanking rules. |
| [`rule_highlight`](#pyreport-model-markdown-in-rule-highlight) | ``==text==``: highlighted text (other inline syntax works inside it). |
| [`rule_math_block`](#pyreport-model-markdown-in-rule-math-block) | markdown-it block rule for $$ ... $$ display math (registered in make_parser), on one line or several, with an optional {#eq:label} after the closing $$. |
| [`_heading_attrs`](#pyreport-model-markdown-in-heading-attrs) | markdown-it core rule: take a trailing {#sec:x .class} off a heading's text and keep it in the token's meta. |
| [`make_parser`](#pyreport-model-markdown-in-make-parser) | Build the markdown-it parser for PyReport Markdown: CommonMark + tables + strikethrough, front matter, ::: directives (container plugin), $$ math, $math$, {=fields}, @refs and citations, ==highlight==, [spans]{.class} and heading attributes. HTML is off. |
| [`parser`](#pyreport-model-markdown-in-parser) | The shared parser (made once by make_parser). |
| [`_plain`](#pyreport-model-markdown-in-plain) | YAML values as JSON-compatible values (dates become ISO text). |
| [`parse_front_matter`](#pyreport-model-markdown-in-parse-front-matter) | The YAML front matter as a dict of plain values; MarkdownError if it isn't valid YAML or not key: value pairs. |
| [`_Converter`](#pyreport-model-markdown-in-converter) | Turns markdown-it tokens into the document JSON (one instance per parse). |
| [`_Converter.__init__`](#pyreport-model-markdown-in-converter-init) | *id_factory* makes ids for blocks that need one (new_hidden_id); warnings and the front matter are collected while converting. |
| [`_Converter.blocks`](#pyreport-model-markdown-in-converter-blocks) | Convert block tokens from *i* up to the *stop* token type (or the end); returns (nodes, index after stop). A list from block() (a directive without content followed by text) is spliced in. |
| [`_Converter.block`](#pyreport-model-markdown-in-converter-block) | Convert one block starting at token *i*: front matter, paragraph ([TOC] alone -> toc), heading with attributes, code fence, math block, horizontal rule, blockquote, list, table or directive. Returns (node or None, next index). |
| [`_Converter.code`](#pyreport-model-markdown-in-converter-code) | A fenced code block as a codeBlock node: language and {#code:x show=... caption=...} attributes from the info string. |
| [`_Converter.list`](#pyreport-model-markdown-in-converter-list) | A bullet or numbered list (task lists for - [ ] / - [x] items), with its start number and whether it is tight. |
| [`_Converter._strip_task_marker`](#pyreport-model-markdown-in-converter-strip-task-marker) | Remove the [ ] / [x] marker from a task list item's first text. |
| [`_Converter.table`](#pyreport-model-markdown-in-converter-table) | A pipe table as a table node: header row, body rows, column alignment. |
| [`_Converter.directive`](#pyreport-model-markdown-in-converter-directive) | A ::: name {attrs} ... ::: block: a known directive (figure, grid, table, sheet, measurement, bibliography, pagebreak) becomes its node, anything else a generic directive node (toc, figures, tables, appendices ...). For directives that hold nothing (EMPTY_DIRECTIVES), text wrongly inside (a missing :::) is kept after them, with a warning. |
| [`_Converter.directive_node`](#pyreport-model-markdown-in-converter-directive-node) | The node for a directive: known_directive's, or a generic directive node with name, id, classes and values. |
| [`_Converter._caption`](#pyreport-model-markdown-in-converter-caption) | [] for no caption, [caption] for one paragraph, None if the blocks are not a caption. |
| [`_Converter._images_then_caption`](#pyreport-model-markdown-in-converter-images-then-caption) | Split ``![a](x){width=..} ![b](y) caption text`` into (images, image attrs, caption inlines). |
| [`_Converter.known_directive`](#pyreport-model-markdown-in-converter-known-directive) | The node for a known directive if its content has the right form (figure: one picture and a caption; grid: pictures and a caption; table: a pipe table and a caption; measurement: a table with roles; sheet: a workbook range), else None (it then stays a generic directive). |
| [`_Converter.inlines`](#pyreport-model-markdown-in-converter-inlines) | Convert inline tokens into inline nodes with marks (bold, italic, code, strike, link, highlight, spans), images, math, fields, refs, citations and hard breaks. |
| [`_Converter.inlines.push`](#pyreport-model-markdown-in-converter-inlines-push) | Add an inline node, carrying the marks that are open. |
| [`_Converter.inlines.pop`](#pyreport-model-markdown-in-converter-inlines-pop) | Close the innermost open mark of type *kind*. |
| [`assign_ids`](#pyreport-model-markdown-in-assign-ids) | Give every data block an id and make ids unique. Returns warnings. |
| [`parse`](#pyreport-model-markdown-in-parse) | Parse PyReport Markdown.  With *ids*, data blocks without an id get a hidden one. |
| [`_image_widths`](#pyreport-model-markdown-in-image-widths) | ``![](a.png){width=1cm}``: the {width=...} right after a picture becomes the picture's width instead of text (only width; anything else stays text). |
| [`caption_inlines`](#pyreport-model-markdown-in-caption-inlines) | A caption written as one line of text (a code block's caption=, a notebook's #\| caption:) as inline nodes: emphasis, code, math, references (@fig:x) and citations work as in a paragraph. Text that is not a single paragraph (a list marker, a heading mark) stays plain text. |
| [`_alt_text`](#pyreport-model-markdown-in-alt-text) | Plain text of an image description (what a renderer puts in alt=). |
| [`_alt_text.walk`](#pyreport-model-markdown-in-alt-text-walk) | Collect the plain text of an image's alt tokens (math as $...$). |
| [`_span_attrs_at`](#pyreport-model-markdown-in-span-attrs-at) | Span attributes ``{.bold ...}`` starting at *pos*, or None. |

<a id="pyreport-model-markdown-in-markdownerror"></a>

#### `MarkdownError`

```python
class MarkdownError(ValueError)
```

The text is not a valid PyReport document (e.g. broken front matter).

<sub>line 54</sub>

<a id="pyreport-model-markdown-in-parseresult"></a>

#### `ParseResult`

```python
class ParseResult
```

What parse() returns: the front matter (*meta*), the document JSON (*doc*) and the parser's warnings
(ignored attributes, bad labels ...).

<sub>line 59</sub>

<a id="pyreport-model-markdown-in-new-hidden-id"></a>

#### `new_hidden_id`

```python
new_hidden_id() -> str
```

An id for a block that needs one but has no label ("_" + 8 hex digits); hidden ids are never shown or
written as labels.

<sub>line 68</sub>

<a id="pyreport-model-markdown-in-key-at"></a>

#### `_key_at`

```python
_key_at(src: str, pos: int) -> Optional[str]
```

The citation key or label starting at *pos* (letters, digits, _ : . -), without trailing . : - (punctuation
after a reference), or None.

*Called from:* [`rule_bare_ref`](#pyreport-model-markdown-in-rule-bare-ref), [`rule_citation_group`](#pyreport-model-markdown-in-rule-citation-group)

<sub>line 77</sub>

<a id="pyreport-model-markdown-in-prev-ok"></a>

#### `_prev_ok`

```python
_prev_ok(state: StateInline) -> bool
```

A bare @reference must not follow a word character (e-mail addresses).

*Called from:* [`rule_bare_ref`](#pyreport-model-markdown-in-rule-bare-ref)

<sub>line 88</sub>

<a id="pyreport-model-markdown-in-rule-math-inline"></a>

#### `rule_math_inline`

```python
rule_math_inline(state: StateInline, silent: bool) -> bool
```

markdown-it inline rule for $...$ inline math (registered in make_parser). Like Pandoc: no space after the
opening or before the closing $, and the closing $ must not be followed by a digit, so "$5 and $10" stays
text.

<sub>line 96</sub>

<a id="pyreport-model-markdown-in-rule-field"></a>

#### `rule_field`

```python
rule_field(state: StateInline, silent: bool) -> bool
```

markdown-it inline rule for fields {=expr} / {=expr:format} (registered in make_parser); the expression is
evaluated by the PyReport kernel.

<sub>line 126</sub>

<a id="pyreport-model-markdown-in-rule-bare-ref"></a>

#### `rule_bare_ref`

```python
rule_bare_ref(state: StateInline, silent: bool) -> bool
```

markdown-it inline rule for @label and @key (registered in make_parser): a cross-reference if the name is a
label (sec:, fig:, tbl:, eq:, code: ...; with [number] or [page] for other forms), else an in-text citation
of a reference key. Not after a letter or digit, so e-mail addresses stay text.

<sub>line 143</sub>

<a id="pyreport-model-markdown-in-unescape"></a>

#### `_unescape`

```python
_unescape(text: str) -> str
```

Remove Markdown backslash escapes from text (\* -> *).

*Called from:* [`rule_citation_group`](#pyreport-model-markdown-in-rule-citation-group)

<sub>line 173</sub>

<a id="pyreport-model-markdown-in-rule-citation-group"></a>

#### `rule_citation_group`

```python
rule_citation_group(state: StateInline, silent: bool) -> bool
```

markdown-it inline rule for [@a; @b, p. 4] (registered in make_parser): a citation node with one item per
key and its locator text.

<sub>line 178</sub>

<a id="pyreport-model-markdown-in-rule-span"></a>

#### `rule_span`

```python
rule_span(state: StateInline, silent: bool) -> bool
```

``[text]{.bold .italic}``: emphasis that does not depend on delimiter flanking rules.

<sub>line 242</sub>

<a id="pyreport-model-markdown-in-rule-highlight"></a>

#### `rule_highlight`

```python
rule_highlight(state: StateInline, silent: bool) -> bool
```

``==text==``: highlighted text (other inline syntax works inside it).

The text must not start or end with a space (``a == b`` stays as it is),
and ``===`` is not a highlight.

<sub>line 273</sub>

<a id="pyreport-model-markdown-in-rule-math-block"></a>

#### `rule_math_block`

```python
rule_math_block(state: StateBlock, startLine: int, endLine: int, silent: bool) -> bool
```

markdown-it block rule for $$ ... $$ display math (registered in make_parser), on one line or several, with
an optional {#eq:label} after the closing $$.

<sub>line 304</sub>

<a id="pyreport-model-markdown-in-heading-attrs"></a>

#### `_heading_attrs`

```python
_heading_attrs(state) -> None
```

markdown-it core rule: take a trailing {#sec:x .class} off a heading's text and keep it in the token's meta.

<sub>line 364</sub>

<a id="pyreport-model-markdown-in-make-parser"></a>

#### `make_parser`

```python
make_parser() -> MarkdownIt
```

Build the markdown-it parser for PyReport Markdown: CommonMark + tables + strikethrough, front matter, :::
directives (container plugin), $$ math, $math$, {=fields}, @refs and citations, ==highlight==,
[spans]{.class} and heading attributes. HTML is off.

*Called from:* [`parser`](#pyreport-model-markdown-in-parser)

<sub>line 376</sub>

<a id="pyreport-model-markdown-in-parser"></a>

#### `parser`

```python
parser() -> MarkdownIt
```

The shared parser (made once by make_parser).

*Called from:* [`parse`](#pyreport-model-markdown-in-parse)

<sub>line 400</sub>

<a id="pyreport-model-markdown-in-plain"></a>

#### `_plain`

```python
_plain(v: Any) -> Any
```

YAML values as JSON-compatible values (dates become ISO text).

*Called from:* [`parse_front_matter`](#pyreport-model-markdown-in-parse-front-matter)

<sub>line 410</sub>

<a id="pyreport-model-markdown-in-parse-front-matter"></a>

#### `parse_front_matter`

```python
parse_front_matter(text: str) -> Dict[str, Any]
```

The YAML front matter as a dict of plain values; MarkdownError if it isn't valid YAML or not key: value
pairs.

*Called from:* [`_Converter.block`](#pyreport-model-markdown-in-converter-block)

<sub>line 423</sub>

<a id="pyreport-model-markdown-in-converter"></a>

#### `_Converter`

```python
class _Converter
```

Turns markdown-it tokens into the document JSON (one instance per parse).

<sub>line 438</sub>

<a id="pyreport-model-markdown-in-converter-init"></a>

#### `_Converter.__init__`

```python
__init__(self, id_factory: Callable[[], str])
```

*id_factory* makes ids for blocks that need one (new_hidden_id); warnings and the front matter are
collected while converting.

*Called from:* [`pyreport.export.docx_writer.ExportError.__init__`](#pyreport-export-docx-writer-exporterror-init)

<sub>line 440</sub>

<a id="pyreport-model-markdown-in-converter-blocks"></a>

#### `_Converter.blocks`

```python
blocks(self, tokens: List[Token], i: int, stop: Optional[str]) -> Tuple[List[Node], int]
```

Convert block tokens from *i* up to the *stop* token type (or the end); returns (nodes, index after
stop). A list from block() (a directive without content followed by text) is spliced in.

*Called from:* [`_Converter.block`](#pyreport-model-markdown-in-converter-block), [`_Converter.list`](#pyreport-model-markdown-in-converter-list), [`_Converter.directive`](#pyreport-model-markdown-in-converter-directive), [`parse`](#pyreport-model-markdown-in-parse), [`pyreport.export.docx_writer.DocxWriter.block`](#pyreport-export-docx-writer-docxwriter-block), [`pyreport.export.docx_writer.DocxWriter.build`](#pyreport-export-docx-writer-docxwriter-build)

<sub>line 449</sub>

<a id="pyreport-model-markdown-in-converter-block"></a>

#### `_Converter.block`

```python
block(self, tokens: List[Token], i: int) -> Tuple[Optional[Node], int]
```

Convert one block starting at token *i*: front matter, paragraph ([TOC] alone -> toc), heading with
attributes, code fence, math block, horizontal rule, blockquote, list, table or directive. Returns
(node or None, next index).

*Called from:* [`_Converter.blocks`](#pyreport-model-markdown-in-converter-blocks), [`pyreport.model.markdown_out._Blocks.seq`](#pyreport-model-markdown-out-blocks-seq), [`pyreport.model.markdown_out._with_marker`](#pyreport-model-markdown-out-with-marker), [`pyreport.export.docx_writer.DocxWriter.blocks`](#pyreport-export-docx-writer-docxwriter-blocks), [`pyreport.export.docx_writer.DocxWriter.block`](#pyreport-export-docx-writer-docxwriter-block)

<sub>line 465</sub>

<a id="pyreport-model-markdown-in-converter-code"></a>

#### `_Converter.code`

```python
code(self, t: Token) -> Node
```

A fenced code block as a codeBlock node: language and {#code:x show=... caption=...} attributes from
the info string.

*Called from:* [`nbreport.tour.tour_notebook_json`](#nbreport-tour-tour-notebook-json), [`_Converter.block`](#pyreport-model-markdown-in-converter-block), [`pyreport.model.markdown_out._Inline.node`](#pyreport-model-markdown-out-inline-node)

<sub>line 510</sub>

<a id="pyreport-model-markdown-in-converter-list"></a>

#### `_Converter.list`

```python
list(self, tokens: List[Token], i: int) -> Tuple[Node, int]
```

A bullet or numbered list (task lists for - [ ] / - [x] items), with its start number and whether it
is tight.

*Called from:* [`nbreport.measurement_table`](#nbreport-measurement-table), [`nbreport._default_index`](#nbreport-default-index), [`nbreport.inputs.choose_files`](#nbreport-inputs-choose-files), [`nbreport.inputs.add_data`](#nbreport-inputs-add-data), [`nbreport.figures.uninstall_captions`](#nbreport-figures-uninstall-captions), [`nbreport.figures.table`](#nbreport-figures-table), [`nbreport.convert.html_paragraphs`](#nbreport-convert-html-paragraphs), [`nbreport.convert.html_paragraphs.visit`](#nbreport-convert-html-paragraphs-visit), [`nbreport.wordtemplate._isolate`](#nbreport-wordtemplate-isolate), [`nbreport.wordtemplate._list_fields`](#nbreport-wordtemplate-list-fields), [`nbreport.wordtemplate._body_place`](#nbreport-wordtemplate-body-place), [`nbreport.wordtemplate.convert_template`](#nbreport-wordtemplate-convert-template), [`nbreport.wordtemplate.summary`](#nbreport-wordtemplate-summary), [`nbreport.files.extract_attachments`](#nbreport-files-extract-attachments), [`nbreport.testsuite_cases.py`](#nbreport-testsuite-cases-py), [`nbreport.testsuite_cases.C`](#nbreport-testsuite-cases-c), [`rule_span`](#pyreport-model-markdown-in-rule-span), [`_Converter.block`](#pyreport-model-markdown-in-converter-block), [`_Converter.directive_node`](#pyreport-model-markdown-in-converter-directive-node), [`parse`](#pyreport-model-markdown-in-parse), [`pyreport.model.markdown_out._Blocks.block`](#pyreport-model-markdown-out-blocks-block), [`pyreport.model.structure.structure`](#pyreport-model-structure-structure), [`pyreport.export.docx_writer._fences`](#pyreport-export-docx-writer-fences), [`pyreport.export.docx_writer._spaces`](#pyreport-export-docx-writer-spaces), [`pyreport.export.docx_writer._nary_operands`](#pyreport-export-docx-writer-nary-operands), [`pyreport.export.docx_writer.DocxWriter._resolve_refs`](#pyreport-export-docx-writer-docxwriter-resolve-refs), [`pyreport.export.docx_writer.DocxWriter.outputs`](#pyreport-export-docx-writer-docxwriter-outputs), [`pyreport.export.docx_writer.DocxWriter._set_control_text`](#pyreport-export-docx-writer-docxwriter-set-control-text), [`pyreport.export.docx_writer.DocxWriter.fill_fields`](#pyreport-export-docx-writer-docxwriter-fill-fields), [`pyreport.export.docx_writer.DocxWriter._set_custom_property`](#pyreport-export-docx-writer-docxwriter-set-custom-property), [`pyreport.export.docx_writer.DocxWriter._resolve_lists`](#pyreport-export-docx-writer-docxwriter-resolve-lists), [`pyreport.export.docx_writer.DocxWriter._refresh_fields`](#pyreport-export-docx-writer-docxwriter-refresh-fields), [`pyreport.export.docx_writer.DocxWriter.build`](#pyreport-export-docx-writer-docxwriter-build), [`pyreport.export.word_pdf.main`](#pyreport-export-word-pdf-main), [`pyreport.export.helper.command`](#pyreport-export-helper-command)

<sub>line 542</sub>

<a id="pyreport-model-markdown-in-converter-strip-task-marker"></a>

#### `_Converter._strip_task_marker`

```python
_strip_task_marker(content: List[Node]) -> List[Node]
```

Remove the [ ] / [x] marker from a task list item's first text.

*Called from:* [`_Converter.list`](#pyreport-model-markdown-in-converter-list)

<sub>line 597</sub>

<a id="pyreport-model-markdown-in-converter-table"></a>

#### `_Converter.table`

```python
table(self, tokens: List[Token], i: int) -> Tuple[Node, int]
```

A pipe table as a table node: header row, body rows, column alignment.

*Called from:* [`nbreport.figures.table`](#nbreport-figures-table), [`_Converter.block`](#pyreport-model-markdown-in-converter-block), [`pyreport.model.markdown_out._Blocks.block`](#pyreport-model-markdown-out-blocks-block), [`pyreport.export.docx_writer.DocxWriter.block`](#pyreport-export-docx-writer-docxwriter-block), [`pyreport.export.docx_writer.DocxWriter.outputs`](#pyreport-export-docx-writer-docxwriter-outputs)

<sub>line 606</sub>

<a id="pyreport-model-markdown-in-converter-directive"></a>

#### `_Converter.directive`

```python
directive(self, tokens: List[Token], i: int) -> Tuple[Node, int]
```

A ::: name {attrs} ... ::: block: a known directive (figure, grid, table, sheet, measurement,
bibliography, pagebreak) becomes its node, anything else a generic directive node (toc, figures,
tables, appendices ...). For directives that hold nothing (EMPTY_DIRECTIVES), text wrongly inside (a
missing :::) is kept after them, with a warning.

*Called from:* [`_Converter.block`](#pyreport-model-markdown-in-converter-block), [`pyreport.model.markdown_out._Blocks.block`](#pyreport-model-markdown-out-blocks-block)

<sub>line 645</sub>

<a id="pyreport-model-markdown-in-converter-directive-node"></a>

#### `_Converter.directive_node`

```python
directive_node(self, name: str, attrs: Attrs, content: List[Node])
```

The node for a directive: known_directive's, or a generic directive node with name, id, classes and
values.

*Called from:* [`_Converter.directive`](#pyreport-model-markdown-in-converter-directive)

<sub>line 672</sub>

<a id="pyreport-model-markdown-in-converter-caption"></a>

#### `_Converter._caption`

```python
_caption(blocks: List[Node]) -> Optional[List[Node]]
```

[] for no caption, [caption] for one paragraph, None if the blocks are not a caption.

*Called from:* [`_Converter.known_directive`](#pyreport-model-markdown-in-converter-known-directive)

<sub>line 685</sub>

<a id="pyreport-model-markdown-in-converter-images-then-caption"></a>

#### `_Converter._images_then_caption`

```python
_images_then_caption(inl: List[Node], single: bool)
```

Split ``![a](x){width=..} ![b](y) caption text`` into (images, image attrs, caption inlines).

None if the paragraph does not start with images.  Only the single
image of a figure may carry ``{width=...}``.

*Called from:* [`_Converter.known_directive`](#pyreport-model-markdown-in-converter-known-directive)

<sub>line 694</sub>

<a id="pyreport-model-markdown-in-converter-known-directive"></a>

#### `_Converter.known_directive`

```python
known_directive(self, name: str, attrs: Attrs, content: List[Node]) -> Optional[Node]
```

The node for a known directive if its content has the right form (figure: one picture and a caption;
grid: pictures and a caption; table: a pipe table and a caption; measurement: a table with roles;
sheet: a workbook range), else None (it then stays a generic directive).

*Called from:* [`_Converter.directive_node`](#pyreport-model-markdown-in-converter-directive-node)

<sub>line 739</sub>

<a id="pyreport-model-markdown-in-converter-inlines"></a>

#### `_Converter.inlines`

```python
inlines(self, tokens: List[Token]) -> List[Node]
```

Convert inline tokens into inline nodes with marks (bold, italic, code, strike, link, highlight,
spans), images, math, fields, refs, citations and hard breaks.

*Called from:* [`_Converter.block`](#pyreport-model-markdown-in-converter-block), [`_Converter.table`](#pyreport-model-markdown-in-converter-table), [`pyreport.export.docx_writer.DocxWriter.caption_para`](#pyreport-export-docx-writer-docxwriter-caption-para), [`pyreport.export.docx_writer.DocxWriter.block`](#pyreport-export-docx-writer-docxwriter-block), [`pyreport.export.docx_writer.DocxWriter.table`](#pyreport-export-docx-writer-docxwriter-table), [`pyreport.export.docx_writer.DocxWriter.code_block`](#pyreport-export-docx-writer-docxwriter-code-block), [`pyreport.export.docx_writer.DocxWriter.outputs`](#pyreport-export-docx-writer-docxwriter-outputs)

<sub>line 808</sub>

<a id="pyreport-model-markdown-in-converter-inlines-push"></a>

#### `_Converter.inlines.push`

```python
push(n: Node) -> None
```

Add an inline node, carrying the marks that are open.

*Called from:* [`rule_math_inline`](#pyreport-model-markdown-in-rule-math-inline), [`rule_field`](#pyreport-model-markdown-in-rule-field), [`rule_bare_ref`](#pyreport-model-markdown-in-rule-bare-ref), [`rule_citation_group`](#pyreport-model-markdown-in-rule-citation-group), [`rule_span`](#pyreport-model-markdown-in-rule-span), [`rule_highlight`](#pyreport-model-markdown-in-rule-highlight), [`rule_math_block`](#pyreport-model-markdown-in-rule-math-block), [`_Converter.inlines`](#pyreport-model-markdown-in-converter-inlines)

<sub>line 815</sub>

<a id="pyreport-model-markdown-in-converter-inlines-pop"></a>

#### `_Converter.inlines.pop`

```python
pop(kind: str) -> None
```

Close the innermost open mark of type *kind*.

*Called from:* [`nbreport.convert._Converter.markdown_cell`](#nbreport-convert-converter-markdown-cell), [`nbreport.convert._Converter.convert`](#nbreport-convert-converter-convert), [`nbreport.convert.html_paragraphs`](#nbreport-convert-html-paragraphs), [`nbreport.files.extract_attachments`](#nbreport-files-extract-attachments), [`nbreport.files.unpack`](#nbreport-files-unpack), [`pyreport.model.schema._clean_attrs`](#pyreport-model-schema-clean-attrs), [`pyreport.model.schema._norm_marks`](#pyreport-model-schema-norm-marks), [`pyreport.model.schema._without`](#pyreport-model-schema-without), [`pyreport.model.schema.normalize_inlines`](#pyreport-model-schema-normalize-inlines), [`pyreport.model.schema._norm_block`](#pyreport-model-schema-norm-block), [`_Converter.code`](#pyreport-model-markdown-in-converter-code), [`_Converter.list`](#pyreport-model-markdown-in-converter-list), [`_Converter.directive_node`](#pyreport-model-markdown-in-converter-directive-node), [`_Converter.known_directive`](#pyreport-model-markdown-in-converter-known-directive), [`_Converter.inlines`](#pyreport-model-markdown-in-converter-inlines), [`pyreport.model.markdown_out._Blocks.block`](#pyreport-model-markdown-out-blocks-block), [`pyreport.model.markdown_out._strip_private`](#pyreport-model-markdown-out-strip-private), [`pyreport.model.bibtex.to_csl`](#pyreport-model-bibtex-to-csl), [`pyreport.export.docx_writer.DocxWriter._refresh_fields`](#pyreport-export-docx-writer-docxwriter-refresh-fields), [`pyreport.persistence.bundle.AssetStore.remove`](#pyreport-persistence-bundle-assetstore-remove)

<sub>line 821</sub>

<a id="pyreport-model-markdown-in-assign-ids"></a>

#### `assign_ids`

```python
assign_ids(d: Node, id_factory: Callable[[], str]=new_hidden_id) -> List[str]
```

Give every data block an id and make ids unique. Returns warnings.

*Called from:* [`parse`](#pyreport-model-markdown-in-parse), [`pyreport.model.document.ReportDocument.set_content`](#pyreport-model-document-reportdocument-set-content)

<sub>line 889</sub>

<a id="pyreport-model-markdown-in-parse"></a>

#### `parse`

```python
parse(source: str, id_factory: Callable[[], str]=new_hidden_id, ids: bool=True) -> ParseResult
```

Parse PyReport Markdown.  With *ids*, data blocks without an id get a hidden one.

*Called from:* [`caption_inlines`](#pyreport-model-markdown-in-caption-inlines), [`pyreport.model.markdown_out.to_markdown`](#pyreport-model-markdown-out-to-markdown), [`pyreport.model.document.ReportDocument.from_markdown`](#pyreport-model-document-reportdocument-from-markdown), [`pyreport.export.docx_writer._mml2omml`](#pyreport-export-docx-writer-mml2omml)

<sub>line 911</sub>

<a id="pyreport-model-markdown-in-image-widths"></a>

#### `_image_widths`

```python
_image_widths(inl: List[Node]) -> List[Node]
```

``![](a.png){width=1cm}``: the {width=...} right after a picture becomes the picture's width instead of
text (only width; anything else stays text).

*Called from:* [`_Converter.inlines`](#pyreport-model-markdown-in-converter-inlines)

<sub>line 923</sub>

<a id="pyreport-model-markdown-in-caption-inlines"></a>

#### `caption_inlines`

```python
caption_inlines(text: str) -> List[Node]
```

A caption written as one line of text (a code block's caption=, a notebook's #| caption:) as inline
nodes: emphasis, code, math, references (@fig:x) and citations work as in a paragraph. Text that is not
a single paragraph (a list marker, a heading mark) stays plain text.

*Called from:* [`pyreport.model.structure._walk_top`](#pyreport-model-structure-walk-top), [`pyreport.export.docx_writer.DocxWriter.code_block`](#pyreport-export-docx-writer-docxwriter-code-block)

<sub>line 944</sub>

<a id="pyreport-model-markdown-in-alt-text"></a>

#### `_alt_text`

```python
_alt_text(t: Token) -> str
```

Plain text of an image description (what a renderer puts in alt=).

*Called from:* [`_Converter.inlines`](#pyreport-model-markdown-in-converter-inlines)

<sub>line 961</sub>

<a id="pyreport-model-markdown-in-alt-text-walk"></a>

#### `_alt_text.walk`

```python
walk(tokens)
```

Collect the plain text of an image's alt tokens (math as $...$).

*Called from:* [`nbreport.convert._Converter._cites`](#nbreport-convert-converter-cites), [`nbreport.files.restore_js`](#nbreport-files-restore-js), [`nbreport.files.pack`](#nbreport-files-pack), [`nbreport.testsuite.notebooks`](#nbreport-testsuite-notebooks), [`pyreport.model.schema.walk`](#pyreport-model-schema-walk), [`assign_ids`](#pyreport-model-markdown-in-assign-ids), [`_alt_text`](#pyreport-model-markdown-in-alt-text), [`pyreport.model.document.ReportDocument.nodes`](#pyreport-model-document-reportdocument-nodes), [`pyreport.model.structure._walk_top`](#pyreport-model-structure-walk-top)

<sub>line 965</sub>

<a id="pyreport-model-markdown-in-span-attrs-at"></a>

#### `_span_attrs_at`

```python
_span_attrs_at(src: str, pos: int) -> Optional[Attrs]
```

Span attributes ``{.bold ...}`` starting at *pos*, or None.

*Called from:* [`rule_citation_group`](#pyreport-model-markdown-in-rule-citation-group)

<sub>line 980</sub>

<a id="mod-pyreport-model-markdown-out"></a>

### pyreport.model.markdown_out

`python/pyreport/pyreport/model/markdown_out.py`

Document JSON -> canonical PyReport Markdown.

Readable output first: ``**bold**``, ``*italic*``, ``~~strike~~`` and minimal
escaping.  Every top-level block is parsed back and compared with the
normalised input; a block that does not survive (CommonMark's delimiter
rules make e.g. ``x**!y**`` ambiguous) is written again in *safe* form, where
all ASCII punctuation in text is escaped and all emphasis is written as
attribute spans ``[text]{.bold}``, which have no context rules.

The guarantee, checked by the property tests, is
``parse(to_markdown(meta, d)).doc == normalize(d)`` for every valid *d*.

| Name | What it does |
|---|---|
| [`SerializeError`](#pyreport-model-markdown-out-serializeerror) | A document can't be written as Markdown (it doesn't survive even the safe form); should not happen for a valid document. |
| [`_entity`](#pyreport-model-markdown-out-entity) | A character as a numeric HTML entity (&#49;), the escape of last resort. |
| [`_Inline`](#pyreport-model-markdown-out-inline) | Writes inline nodes as Markdown text, escaping only what would otherwise be read differently (readable form) or all ASCII punctuation with emphasis as [text]{.bold} spans (*safe* form). |
| [`_Inline.__init__`](#pyreport-model-markdown-out-inline-init) | *safe*: write the safe form; *in_table*: inside a table cell ("\|" escaped, no block syntax at line start). The flags track context that changes what must be escaped. |
| [`_Inline.last_char`](#pyreport-model-markdown-out-inline-last-char) | The last character written so far (escaping depends on it). |
| [`_Inline.emit`](#pyreport-model-markdown-out-inline-emit) | Append Markdown text and reset the context flags. |
| [`_Inline.guard_word_before`](#pyreport-model-markdown-out-inline-guard-word-before) | A bare @ref must not follow a word character. |
| [`_Inline.guard_bang`](#pyreport-model-markdown-out-inline-guard-bang) | ``!`` directly before ``[`` would start an image. |
| [`_Inline.escape_text`](#pyreport-model-markdown-out-inline-escape-text) | Escape plain text so it reads back as the same text: Markdown punctuation that would start syntax here (emphasis, links, @refs, $math$, list or heading markers at line start, == ...), digits right after math, and everything in safe mode. |
| [`_Inline.text`](#pyreport-model-markdown-out-inline-text) | Write plain text (escaped). |
| [`_Inline.code`](#pyreport-model-markdown-out-inline-code) | Write inline code with a backtick fence longer than any backtick run inside, padded with spaces where needed. |
| [`_Inline.open_mark`](#pyreport-model-markdown-out-inline-open-mark) | Write the opening of a mark: ** / * / ~~, or [ for links and spans. |
| [`_Inline.close_mark`](#pyreport-model-markdown-out-inline-close-mark) | Write the closing of a mark: the delimiter, ](href "title") for links, ]{.kind} for spans. |
| [`_Inline.write`](#pyreport-model-markdown-out-inline-write) | Write a run of inline nodes, opening and closing marks only where they change (so **a *b* c** stays nested); returns the Markdown. |
| [`_Inline.node`](#pyreport-model-markdown-out-inline-node) | Write one inline node: text, hard break, image, inline math, field, cross-reference, citation, or code text. |
| [`_dest`](#pyreport-model-markdown-out-dest) | A link destination, in <...> if it has spaces, brackets or backslashes. |
| [`_title`](#pyreport-model-markdown-out-title) | A link title as " \"title\"" (escaped), or nothing. |
| [`inline_md`](#pyreport-model-markdown-out-inline-md) | Inline nodes as Markdown text (readable form, or *safe*; *in_table* for table cells). |
| [`_indent`](#pyreport-model-markdown-out-indent) | Indent text: *first* before the first line, *rest* before the others (list items). |
| [`_quote`](#pyreport-model-markdown-out-quote) | Prefix every line with "> " (blockquotes). |
| [`_Blocks`](#pyreport-model-markdown-out-blocks) | Writes block nodes as Markdown. |
| [`_Blocks.__init__`](#pyreport-model-markdown-out-blocks-init) | *safe*: write inline content in the safe form. |
| [`_Blocks.seq`](#pyreport-model-markdown-out-blocks-seq) | Write a sequence of blocks separated by *sep* (an empty line). |
| [`_Blocks.block`](#pyreport-model-markdown-out-blocks-block) | Write one block: paragraph, heading with {#label}, code fence with attributes, math block, lists, blockquote, table with caption, figure/grid/table/measurement/sheet directives, generic directives, toc, bibliography, page break, horizontal rule. |
| [`_Blocks.captions`](#pyreport-model-markdown-out-blocks-captions) | The Markdown of the caption children of a node. |
| [`_Blocks.directive`](#pyreport-model-markdown-out-blocks-directive) | A ::: directive with the body inside; the fence is longer than any ::: run in the body so nested directives close correctly. |
| [`_Blocks.table`](#pyreport-model-markdown-out-blocks-table) | A pipe table (with the alignment row). |
| [`_Blocks.list`](#pyreport-model-markdown-out-blocks-list) | A list: - / * or 1. / 1) markers (alternated so two lists in a row stay separate), task markers, tight or loose. |
| [`_Blocks._bullet`](#pyreport-model-markdown-out-blocks-bullet) | The bullet marker a list was written with. |
| [`_Blocks._delim`](#pyreport-model-markdown-out-blocks-delim) | The number delimiter a numbered list was written with. |
| [`_blocks_md`](#pyreport-model-markdown-out-blocks-md) | Top-level blocks; tracks list markers across siblings. |
| [`_with_marker`](#pyreport-model-markdown-out-with-marker) | Write a block with *w* (kept for callers; same as w.block). |
| [`front_matter_md`](#pyreport-model-markdown-out-front-matter-md) | The front matter as YAML between --- lines (empty if there is none). |
| [`_strip_private`](#pyreport-model-markdown-out-strip-private) | Remove the writer's private keys (_marker ...) from nodes. |
| [`to_markdown`](#pyreport-model-markdown-out-to-markdown) | Canonical Markdown for *meta* + document *d* (validated first). |
| [`_same`](#pyreport-model-markdown-out-same) | True if a block written and parsed back equals the normalised block (the round-trip check). |
| [`_clean`](#pyreport-model-markdown-out-clean) | A copy of a node without private (_...) keys. |

<a id="pyreport-model-markdown-out-serializeerror"></a>

#### `SerializeError`

```python
class SerializeError(ValueError)
```

A document can't be written as Markdown (it doesn't survive even the safe form); should not happen for a
valid document.

<sub>line 37</sub>

<a id="pyreport-model-markdown-out-entity"></a>

#### `_entity`

```python
_entity(c: str) -> str
```

A character as a numeric HTML entity (&#49;), the escape of last resort.

*Called from:* [`_Inline.guard_word_before`](#pyreport-model-markdown-out-inline-guard-word-before), [`_Inline.escape_text`](#pyreport-model-markdown-out-inline-escape-text)

<sub>line 44</sub>

<a id="pyreport-model-markdown-out-inline"></a>

#### `_Inline`

```python
class _Inline
```

Writes inline nodes as Markdown text, escaping only what would otherwise be read differently (readable form)
or all ASCII punctuation with emphasis as [text]{.bold} spans (*safe* form).

<sub>line 51</sub>

<a id="pyreport-model-markdown-out-inline-init"></a>

#### `_Inline.__init__`

```python
__init__(self, safe: bool, in_table: bool)
```

*safe*: write the safe form; *in_table*: inside a table cell ("|" escaped, no block syntax at line
start). The flags track context that changes what must be escaped.

*Called from:* [`pyreport.export.docx_writer.ExportError.__init__`](#pyreport-export-docx-writer-exporterror-init)

<sub>line 55</sub>

<a id="pyreport-model-markdown-out-inline-last-char"></a>

#### `_Inline.last_char`

```python
last_char(self) -> str
```

The last character written so far (escaping depends on it).

*Called from:* [`_Inline.guard_word_before`](#pyreport-model-markdown-out-inline-guard-word-before), [`_Inline.guard_bang`](#pyreport-model-markdown-out-inline-guard-bang), [`_Inline.escape_text`](#pyreport-model-markdown-out-inline-escape-text)

<sub>line 68</sub>

<a id="pyreport-model-markdown-out-inline-emit"></a>

#### `_Inline.emit`

```python
emit(self, s: str, line_start_after: bool=False) -> None
```

Append Markdown text and reset the context flags.

*Called from:* [`_Inline.text`](#pyreport-model-markdown-out-inline-text), [`_Inline.code`](#pyreport-model-markdown-out-inline-code), [`_Inline.open_mark`](#pyreport-model-markdown-out-inline-open-mark), [`_Inline.close_mark`](#pyreport-model-markdown-out-inline-close-mark), [`_Inline.node`](#pyreport-model-markdown-out-inline-node)

<sub>line 75</sub>

<a id="pyreport-model-markdown-out-inline-guard-word-before"></a>

#### `_Inline.guard_word_before`

```python
guard_word_before(self) -> None
```

A bare @ref must not follow a word character.

A character from plain text becomes a character reference; after
another reference or code an empty span ``[]{.bold}`` separates them
(it produces no content).

*Called from:* [`_Inline.node`](#pyreport-model-markdown-out-inline-node)

<sub>line 83</sub>

<a id="pyreport-model-markdown-out-inline-guard-bang"></a>

#### `_Inline.guard_bang`

```python
guard_bang(self) -> None
```

``!`` directly before ``[`` would start an image.

*Called from:* [`_Inline.open_mark`](#pyreport-model-markdown-out-inline-open-mark), [`_Inline.node`](#pyreport-model-markdown-out-inline-node)

<sub>line 102</sub>

<a id="pyreport-model-markdown-out-inline-escape-text"></a>

#### `_Inline.escape_text`

```python
escape_text(self, t: str) -> str
```

Escape plain text so it reads back as the same text: Markdown punctuation that would start syntax
here (emphasis, links, @refs, $math$, list or heading markers at line start, == ...), digits right
after math, and everything in safe mode.

*Called from:* [`_Inline.text`](#pyreport-model-markdown-out-inline-text), [`_Inline.node`](#pyreport-model-markdown-out-inline-node)

<sub>line 115</sub>

<a id="pyreport-model-markdown-out-inline-text"></a>

#### `_Inline.text`

```python
text(self, t: str) -> None
```

Write plain text (escaped).

*Called from:* [`nbreport.convert.html_paragraphs`](#nbreport-convert-html-paragraphs), [`nbreport.convert.html_paragraphs.add`](#nbreport-convert-html-paragraphs-add), [`nbreport.tour._draw_pictures`](#nbreport-tour-draw-pictures), [`nbreport.testsuite._png`](#nbreport-testsuite-png), [`pyreport.model.markdown_in._Converter.block`](#pyreport-model-markdown-in-converter-block), [`pyreport.model.markdown_in._Converter.code`](#pyreport-model-markdown-in-converter-code), [`pyreport.model.markdown_in._Converter.inlines`](#pyreport-model-markdown-in-converter-inlines), [`pyreport.model.markdown_in.caption_inlines`](#pyreport-model-markdown-in-caption-inlines), [`_Inline.node`](#pyreport-model-markdown-out-inline-node), [`pyreport.model.measure.new_table`](#pyreport-model-measure-new-table), [`pyreport.export.docx_writer.DocxWriter.outputs`](#pyreport-export-docx-writer-docxwriter-outputs), [`pyreport.persistence.bundle._load`](#pyreport-persistence-bundle-load)

<sub>line 168</sub>

<a id="pyreport-model-markdown-out-inline-code"></a>

#### `_Inline.code`

```python
code(self, t: str) -> None
```

Write inline code with a backtick fence longer than any backtick run inside, padded with spaces
where needed.

*Called from:* [`nbreport.tour.tour_notebook_json`](#nbreport-tour-tour-notebook-json), [`pyreport.model.markdown_in._Converter.block`](#pyreport-model-markdown-in-converter-block), [`_Inline.node`](#pyreport-model-markdown-out-inline-node)

<sub>line 173</sub>

<a id="pyreport-model-markdown-out-inline-open-mark"></a>

#### `_Inline.open_mark`

```python
open_mark(self, m: Node) -> None
```

Write the opening of a mark: ** / * / ~~, or [ for links and spans.

*Called from:* [`_Inline.write`](#pyreport-model-markdown-out-inline-write)

<sub>line 186</sub>

<a id="pyreport-model-markdown-out-inline-close-mark"></a>

#### `_Inline.close_mark`

```python
close_mark(self, m: Node) -> None
```

Write the closing of a mark: the delimiter, ](href "title") for links, ]{.kind} for spans.

*Called from:* [`_Inline.write`](#pyreport-model-markdown-out-inline-write)

<sub>line 197</sub>

<a id="pyreport-model-markdown-out-inline-write"></a>

#### `_Inline.write`

```python
write(self, nodes: List[Node]) -> str
```

Write a run of inline nodes, opening and closing marks only where they change (so **a *b* c** stays
nested); returns the Markdown.

*Called from:* [`nbreport.inputs.picture`](#nbreport-inputs-picture), [`nbreport.wordtemplate.set_default`](#nbreport-wordtemplate-set-default), [`nbreport.wordtemplate.write_check`](#nbreport-wordtemplate-write-check), [`nbreport.files._write`](#nbreport-files-write), [`nbreport.files.extract_attachments`](#nbreport-files-extract-attachments), [`nbreport.files.pack`](#nbreport-files-pack), [`nbreport.files.new_report`](#nbreport-files-new-report), [`nbreport.files.write_vscode`](#nbreport-files-write-vscode), [`nbreport.tour.new_tour`](#nbreport-tour-new-tour), [`nbreport.testsuite._write`](#nbreport-testsuite-write), [`nbreport.testsuite._custom_properties`](#nbreport-testsuite-custom-properties), [`nbreport.testsuite.run_notebook`](#nbreport-testsuite-run-notebook), [`nbreport.vsix.build_vsix`](#nbreport-vsix-build-vsix), [`nbreport.__main__.main`](#nbreport-main-main), [`inline_md`](#pyreport-model-markdown-out-inline-md), [`pyreport.export.word_pdf.main`](#pyreport-export-word-pdf-main)

<sub>line 209</sub>

<a id="pyreport-model-markdown-out-inline-node"></a>

#### `_Inline.node`

```python
node(self, n: Node, is_code: bool) -> None
```

Write one inline node: text, hard break, image, inline math, field, cross-reference, citation, or
code text.

*Called from:* [`pyreport.model.markdown_in._Converter.block`](#pyreport-model-markdown-in-converter-block), [`pyreport.model.markdown_in._Converter.code`](#pyreport-model-markdown-in-converter-code), [`pyreport.model.markdown_in._Converter.directive_node`](#pyreport-model-markdown-in-converter-directive-node), [`pyreport.model.markdown_in._Converter.known_directive`](#pyreport-model-markdown-in-converter-known-directive), [`pyreport.model.markdown_in._Converter.inlines`](#pyreport-model-markdown-in-converter-inlines), [`_Inline.write`](#pyreport-model-markdown-out-inline-write)

<sub>line 231</sub>

<a id="pyreport-model-markdown-out-dest"></a>

#### `_dest`

```python
_dest(href: str) -> str
```

A link destination, in <...> if it has spaces, brackets or backslashes.

*Called from:* [`_Inline.close_mark`](#pyreport-model-markdown-out-inline-close-mark), [`_Inline.node`](#pyreport-model-markdown-out-inline-node)

<sub>line 282</sub>

<a id="pyreport-model-markdown-out-title"></a>

#### `_title`

```python
_title(title: Optional[str]) -> str
```

A link title as " \"title\"" (escaped), or nothing.

*Called from:* [`_Inline.close_mark`](#pyreport-model-markdown-out-inline-close-mark), [`_Inline.node`](#pyreport-model-markdown-out-inline-node)

<sub>line 289</sub>

<a id="pyreport-model-markdown-out-inline-md"></a>

#### `inline_md`

```python
inline_md(nodes: List[Node], safe: bool=False, in_table: bool=False) -> str
```

Inline nodes as Markdown text (readable form, or *safe*; *in_table* for table cells).

*Called from:* [`_Blocks.block`](#pyreport-model-markdown-out-blocks-block), [`_Blocks.captions`](#pyreport-model-markdown-out-blocks-captions), [`_Blocks.table`](#pyreport-model-markdown-out-blocks-table)

<sub>line 296</sub>

<a id="pyreport-model-markdown-out-indent"></a>

#### `_indent`

```python
_indent(text: str, first: str, rest: str) -> str
```

Indent text: *first* before the first line, *rest* before the others (list items).

*Called from:* [`_Blocks.list`](#pyreport-model-markdown-out-blocks-list)

<sub>line 303</sub>

<a id="pyreport-model-markdown-out-quote"></a>

#### `_quote`

```python
_quote(text: str) -> str
```

Prefix every line with "> " (blockquotes).

*Called from:* [`nbreport.testsuite.case_header`](#nbreport-testsuite-case-header), [`_Blocks.block`](#pyreport-model-markdown-out-blocks-block)

<sub>line 313</sub>

<a id="pyreport-model-markdown-out-blocks"></a>

#### `_Blocks`

```python
class _Blocks
```

Writes block nodes as Markdown.

<sub>line 318</sub>

<a id="pyreport-model-markdown-out-blocks-init"></a>

#### `_Blocks.__init__`

```python
__init__(self, safe: bool)
```

*safe*: write inline content in the safe form.

*Called from:* [`pyreport.export.docx_writer.ExportError.__init__`](#pyreport-export-docx-writer-exporterror-init)

<sub>line 320</sub>

<a id="pyreport-model-markdown-out-blocks-seq"></a>

#### `_Blocks.seq`

```python
seq(self, blocks: List[Node], sep: str='\n\n') -> str
```

Write a sequence of blocks separated by *sep* (an empty line).

*Called from:* [`_Blocks.block`](#pyreport-model-markdown-out-blocks-block), [`_Blocks.list`](#pyreport-model-markdown-out-blocks-list)

<sub>line 324</sub>

<a id="pyreport-model-markdown-out-blocks-block"></a>

#### `_Blocks.block`

```python
block(self, b: Node, prev: Optional[Node]=None) -> str
```

Write one block: paragraph, heading with {#label}, code fence with attributes, math block, lists,
blockquote, table with caption, figure/grid/table/measurement/sheet directives, generic directives,
toc, bibliography, page break, horizontal rule.

*Called from:* [`pyreport.model.markdown_in._Converter.blocks`](#pyreport-model-markdown-in-converter-blocks), [`_Blocks.seq`](#pyreport-model-markdown-out-blocks-seq), [`_with_marker`](#pyreport-model-markdown-out-with-marker), [`pyreport.export.docx_writer.DocxWriter.blocks`](#pyreport-export-docx-writer-docxwriter-blocks), [`pyreport.export.docx_writer.DocxWriter.block`](#pyreport-export-docx-writer-docxwriter-block)

<sub>line 333</sub>

<a id="pyreport-model-markdown-out-blocks-captions"></a>

#### `_Blocks.captions`

```python
captions(self, content: List[Node]) -> List[str]
```

The Markdown of the caption children of a node.

*Called from:* [`_Blocks.block`](#pyreport-model-markdown-out-blocks-block)

<sub>line 412</sub>

<a id="pyreport-model-markdown-out-blocks-directive"></a>

#### `_Blocks.directive`

```python
directive(name: str, attrs: str, parts: List[str]) -> str
```

A ::: directive with the body inside; the fence is longer than any ::: run in the body so nested
directives close correctly.

*Called from:* [`pyreport.model.markdown_in._Converter.block`](#pyreport-model-markdown-in-converter-block), [`_Blocks.block`](#pyreport-model-markdown-out-blocks-block)

<sub>line 417</sub>

<a id="pyreport-model-markdown-out-blocks-table"></a>

#### `_Blocks.table`

```python
table(self, b: Node) -> str
```

A pipe table (with the alignment row).

*Called from:* [`nbreport.figures.table`](#nbreport-figures-table), [`pyreport.model.markdown_in._Converter.block`](#pyreport-model-markdown-in-converter-block), [`_Blocks.block`](#pyreport-model-markdown-out-blocks-block), [`pyreport.export.docx_writer.DocxWriter.block`](#pyreport-export-docx-writer-docxwriter-block), [`pyreport.export.docx_writer.DocxWriter.outputs`](#pyreport-export-docx-writer-docxwriter-outputs)

<sub>line 427</sub>

<a id="pyreport-model-markdown-out-blocks-list"></a>

#### `_Blocks.list`

```python
list(self, b: Node, prev: Optional[Node]) -> str
```

A list: - / * or 1. / 1) markers (alternated so two lists in a row stay separate), task markers,
tight or loose.

*Called from:* [`nbreport.measurement_table`](#nbreport-measurement-table), [`nbreport._default_index`](#nbreport-default-index), [`nbreport.inputs.choose_files`](#nbreport-inputs-choose-files), [`nbreport.inputs.add_data`](#nbreport-inputs-add-data), [`nbreport.figures.uninstall_captions`](#nbreport-figures-uninstall-captions), [`nbreport.figures.table`](#nbreport-figures-table), [`nbreport.convert.html_paragraphs`](#nbreport-convert-html-paragraphs), [`nbreport.convert.html_paragraphs.visit`](#nbreport-convert-html-paragraphs-visit), [`nbreport.wordtemplate._isolate`](#nbreport-wordtemplate-isolate), [`nbreport.wordtemplate._list_fields`](#nbreport-wordtemplate-list-fields), [`nbreport.wordtemplate._body_place`](#nbreport-wordtemplate-body-place), [`nbreport.wordtemplate.convert_template`](#nbreport-wordtemplate-convert-template), [`nbreport.wordtemplate.summary`](#nbreport-wordtemplate-summary), [`nbreport.files.extract_attachments`](#nbreport-files-extract-attachments), [`nbreport.testsuite_cases.py`](#nbreport-testsuite-cases-py), [`nbreport.testsuite_cases.C`](#nbreport-testsuite-cases-c), [`pyreport.model.markdown_in.rule_span`](#pyreport-model-markdown-in-rule-span), [`pyreport.model.markdown_in._Converter.block`](#pyreport-model-markdown-in-converter-block), [`pyreport.model.markdown_in._Converter.directive_node`](#pyreport-model-markdown-in-converter-directive-node), [`pyreport.model.markdown_in.parse`](#pyreport-model-markdown-in-parse), [`_Blocks.block`](#pyreport-model-markdown-out-blocks-block), [`pyreport.model.structure.structure`](#pyreport-model-structure-structure), [`pyreport.export.docx_writer._fences`](#pyreport-export-docx-writer-fences), [`pyreport.export.docx_writer._spaces`](#pyreport-export-docx-writer-spaces), [`pyreport.export.docx_writer._nary_operands`](#pyreport-export-docx-writer-nary-operands), [`pyreport.export.docx_writer.DocxWriter._resolve_refs`](#pyreport-export-docx-writer-docxwriter-resolve-refs), [`pyreport.export.docx_writer.DocxWriter.outputs`](#pyreport-export-docx-writer-docxwriter-outputs), [`pyreport.export.docx_writer.DocxWriter._set_control_text`](#pyreport-export-docx-writer-docxwriter-set-control-text), [`pyreport.export.docx_writer.DocxWriter.fill_fields`](#pyreport-export-docx-writer-docxwriter-fill-fields), [`pyreport.export.docx_writer.DocxWriter._set_custom_property`](#pyreport-export-docx-writer-docxwriter-set-custom-property), [`pyreport.export.docx_writer.DocxWriter._resolve_lists`](#pyreport-export-docx-writer-docxwriter-resolve-lists), [`pyreport.export.docx_writer.DocxWriter._refresh_fields`](#pyreport-export-docx-writer-docxwriter-refresh-fields), [`pyreport.export.docx_writer.DocxWriter.build`](#pyreport-export-docx-writer-docxwriter-build), [`pyreport.export.word_pdf.main`](#pyreport-export-word-pdf-main), [`pyreport.export.helper.command`](#pyreport-export-helper-command)

<sub>line 445</sub>

<a id="pyreport-model-markdown-out-blocks-bullet"></a>

#### `_Blocks._bullet`

```python
_bullet(n: Node) -> str
```

The bullet marker a list was written with.

*Called from:* [`_Blocks.list`](#pyreport-model-markdown-out-blocks-list)

<sub>line 483</sub>

<a id="pyreport-model-markdown-out-blocks-delim"></a>

#### `_Blocks._delim`

```python
_delim(n: Node) -> str
```

The number delimiter a numbered list was written with.

*Called from:* [`_Blocks.list`](#pyreport-model-markdown-out-blocks-list)

<sub>line 488</sub>

<a id="pyreport-model-markdown-out-blocks-md"></a>

#### `_blocks_md`

```python
_blocks_md(blocks: List[Node], safe: bool) -> str
```

Top-level blocks; tracks list markers across siblings.

<sub>line 493</sub>

<a id="pyreport-model-markdown-out-with-marker"></a>

#### `_with_marker`

```python
_with_marker(w: _Blocks, b: Node, prev: Optional[Node]) -> str
```

Write a block with *w* (kept for callers; same as w.block).

*Called from:* [`_blocks_md`](#pyreport-model-markdown-out-blocks-md), [`to_markdown`](#pyreport-model-markdown-out-to-markdown)

<sub>line 504</sub>

<a id="pyreport-model-markdown-out-front-matter-md"></a>

#### `front_matter_md`

```python
front_matter_md(meta: Dict[str, Any]) -> str
```

The front matter as YAML between --- lines (empty if there is none).

*Called from:* [`to_markdown`](#pyreport-model-markdown-out-to-markdown)

<sub>line 511</sub>

<a id="pyreport-model-markdown-out-strip-private"></a>

#### `_strip_private`

```python
_strip_private(n: Node) -> None
```

Remove the writer's private keys (_marker ...) from nodes.

*Called from:* [`to_markdown`](#pyreport-model-markdown-out-to-markdown)

<sub>line 519</sub>

<a id="pyreport-model-markdown-out-to-markdown"></a>

#### `to_markdown`

```python
to_markdown(meta: Dict[str, Any], d: Node, verify: bool=True) -> str
```

Canonical Markdown for *meta* + document *d* (validated first).

*Called from:* [`pyreport.model.document.ReportDocument.to_markdown`](#pyreport-model-document-reportdocument-to-markdown), [`pyreport.persistence.bundle.build_members`](#pyreport-persistence-bundle-build-members)

<sub>line 527</sub>

<a id="pyreport-model-markdown-out-same"></a>

#### `_same`

```python
_same(parsed: Node, block: Node) -> bool
```

True if a block written and parsed back equals the normalised block (the round-trip check).

*Called from:* [`to_markdown`](#pyreport-model-markdown-out-to-markdown)

<sub>line 555</sub>

<a id="pyreport-model-markdown-out-clean"></a>

#### `_clean`

```python
_clean(n: Node) -> Node
```

A copy of a node without private (_...) keys.

*Called from:* [`_same`](#pyreport-model-markdown-out-same)

<sub>line 561</sub>

<a id="mod-pyreport-model-document"></a>

### pyreport.model.document

`python/pyreport/pyreport/model/document.py`

A report: front matter (``meta``) plus content (document JSON).

| Name | What it does |
|---|---|
| [`new_document_id`](#pyreport-model-document-new-document-id) | A new random document id (32 hex digits). |
| [`empty_doc`](#pyreport-model-document-empty-doc) | An empty document node. |
| [`ReportDocument`](#pyreport-model-document-reportdocument) | A report's text: *meta* (the front matter as a dict), *doc* (the document JSON, see schema.py) and an *id*. Converts to and from PyReport Markdown and answers questions about the content (labels, references, pictures, code). |
| [`ReportDocument.from_markdown`](#pyreport-model-document-reportdocument-from-markdown) | Parse PyReport Markdown (front matter + body) into a validated document; returns (document, parser warnings). |
| [`ReportDocument.to_markdown`](#pyreport-model-document-reportdocument-to-markdown) | The document as PyReport Markdown (markdown_out.to_markdown). |
| [`ReportDocument.set_content`](#pyreport-model-document-reportdocument-set-content) | Replace the content (e.g. from the editor): validated, normalised, data blocks get ids. |
| [`ReportDocument.copy`](#pyreport-model-document-reportdocument-copy) | A deep copy with the same id. |
| [`ReportDocument.nodes`](#pyreport-model-document-reportdocument-nodes) | Every node of the document, depth first. |
| [`ReportDocument.blocks_with_ids`](#pyreport-model-document-reportdocument-blocks-with-ids) | label -> block for every block that has an id (figures, tables, headings, equations, code ...). |
| [`ReportDocument.labels`](#pyreport-model-document-reportdocument-labels) | Label -> block type, for the blocks a cross-reference can point at. |
| [`ReportDocument.code_blocks`](#pyreport-model-document-reportdocument-code-blocks) | The Python code blocks (the ones a kernel can run). |
| [`ReportDocument.fields`](#pyreport-model-document-reportdocument-fields) | All field nodes ({=expr}). |
| [`ReportDocument._inline_nodes`](#pyreport-model-document-reportdocument-inline-nodes) | Every inline node of the document. |
| [`ReportDocument.executable_items`](#pyreport-model-document-reportdocument-executable-items) | What runs when the document is trusted: Python code blocks and field expressions. |
| [`ReportDocument.has_executable_content`](#pyreport-model-document-reportdocument-has-executable-content) | True if there is any code or field to run. |
| [`ReportDocument.cross_refs`](#pyreport-model-document-reportdocument-cross-refs) | The targets of all cross-references (@fig:x -> "fig:x"), in order. |
| [`ReportDocument.broken_refs`](#pyreport-model-document-reportdocument-broken-refs) | Cross-reference targets that point to no label (sub-figures fig:grid.a count if the grid has that many pictures), sorted. |
| [`ReportDocument.broken_refs.ok`](#pyreport-model-document-reportdocument-broken-refs-ok) | True if *target* is a label or a valid sub-figure of a grid. |
| [`ReportDocument.citation_keys`](#pyreport-model-document-reportdocument-citation-keys) | The cited reference keys in order of first use. |
| [`ReportDocument._sources`](#pyreport-model-document-reportdocument-sources) | The src of every picture, figure, grid picture and sheet figure. |
| [`ReportDocument.asset_refs`](#pyreport-model-document-reportdocument-asset-refs) | The ids of the bundle assets (pictures) the document uses (asset:<id>). |
| [`ReportDocument.workbook_refs`](#pyreport-model-document-reportdocument-workbook-refs) | The ids of the bundle workbooks the document uses (workbook:<id>). |

<a id="pyreport-model-document-new-document-id"></a>

#### `new_document_id`

```python
new_document_id() -> str
```

A new random document id (32 hex digits).

*Called from:* [`ReportDocument.from_markdown`](#pyreport-model-document-reportdocument-from-markdown), [`pyreport.persistence.bundle.new_bundle`](#pyreport-persistence-bundle-new-bundle)

<sub>line 22</sub>

<a id="pyreport-model-document-empty-doc"></a>

#### `empty_doc`

```python
empty_doc() -> Node
```

An empty document node.

<sub>line 27</sub>

<a id="pyreport-model-document-reportdocument"></a>

#### `ReportDocument`

```python
class ReportDocument
```

A report's text: *meta* (the front matter as a dict), *doc* (the document JSON, see schema.py) and an *id*.
Converts to and from PyReport Markdown and answers questions about the content (labels, references,
pictures, code).

<sub>line 33</sub>

<a id="pyreport-model-document-reportdocument-from-markdown"></a>

#### `ReportDocument.from_markdown`

```python
from_markdown(cls, text: str, id: Optional[str]=None) -> Tuple['ReportDocument', List[str]]
```

Parse PyReport Markdown (front matter + body) into a validated document; returns (document, parser
warnings).

*Called from:* [`nbreport.convert._Converter._parse`](#nbreport-convert-converter-parse), [`pyreport.persistence.bundle._load`](#pyreport-persistence-bundle-load)

<sub>line 44</sub>

<a id="pyreport-model-document-reportdocument-to-markdown"></a>

#### `ReportDocument.to_markdown`

```python
to_markdown(self) -> str
```

The document as PyReport Markdown (markdown_out.to_markdown).

*Called from:* [`pyreport.persistence.bundle.build_members`](#pyreport-persistence-bundle-build-members)

<sub>line 52</sub>

<a id="pyreport-model-document-reportdocument-set-content"></a>

#### `ReportDocument.set_content`

```python
set_content(self, doc: Node) -> List[str]
```

Replace the content (e.g. from the editor): validated, normalised, data blocks get ids.

<sub>line 56</sub>

<a id="pyreport-model-document-reportdocument-copy"></a>

#### `ReportDocument.copy`

```python
copy(self) -> 'ReportDocument'
```

A deep copy with the same id.

*Called from:* [`pyreport.pictures._pixelate`](#pyreport-pictures-pixelate), [`pyreport.pictures.composite`](#pyreport-pictures-composite)

<sub>line 64</sub>

<a id="pyreport-model-document-reportdocument-nodes"></a>

#### `ReportDocument.nodes`

```python
nodes(self) -> Iterable[Node]
```

Every node of the document, depth first.

*Called from:* [`ReportDocument.blocks_with_ids`](#pyreport-model-document-reportdocument-blocks-with-ids), [`ReportDocument.code_blocks`](#pyreport-model-document-reportdocument-code-blocks), [`ReportDocument._inline_nodes`](#pyreport-model-document-reportdocument-inline-nodes), [`ReportDocument._sources`](#pyreport-model-document-reportdocument-sources)

<sub>line 69</sub>

<a id="pyreport-model-document-reportdocument-blocks-with-ids"></a>

#### `ReportDocument.blocks_with_ids`

```python
blocks_with_ids(self) -> Dict[str, Node]
```

label -> block for every block that has an id (figures, tables, headings, equations, code ...).

*Called from:* [`ReportDocument.labels`](#pyreport-model-document-reportdocument-labels), [`ReportDocument.broken_refs`](#pyreport-model-document-reportdocument-broken-refs)

<sub>line 73</sub>

<a id="pyreport-model-document-reportdocument-labels"></a>

#### `ReportDocument.labels`

```python
labels(self) -> Dict[str, str]
```

Label -> block type, for the blocks a cross-reference can point at.

*Called from:* [`ReportDocument.broken_refs`](#pyreport-model-document-reportdocument-broken-refs)

<sub>line 78</sub>

<a id="pyreport-model-document-reportdocument-code-blocks"></a>

#### `ReportDocument.code_blocks`

```python
code_blocks(self) -> List[Node]
```

The Python code blocks (the ones a kernel can run).

*Called from:* [`ReportDocument.executable_items`](#pyreport-model-document-reportdocument-executable-items)

<sub>line 82</sub>

<a id="pyreport-model-document-reportdocument-fields"></a>

#### `ReportDocument.fields`

```python
fields(self) -> List[Node]
```

All field nodes ({=expr}).

*Called from:* [`ReportDocument.executable_items`](#pyreport-model-document-reportdocument-executable-items)

<sub>line 87</sub>

<a id="pyreport-model-document-reportdocument-inline-nodes"></a>

#### `ReportDocument._inline_nodes`

```python
_inline_nodes(self) -> Iterable[Node]
```

Every inline node of the document.

*Called from:* [`ReportDocument.fields`](#pyreport-model-document-reportdocument-fields), [`ReportDocument.cross_refs`](#pyreport-model-document-reportdocument-cross-refs), [`ReportDocument.citation_keys`](#pyreport-model-document-reportdocument-citation-keys)

<sub>line 91</sub>

<a id="pyreport-model-document-reportdocument-executable-items"></a>

#### `ReportDocument.executable_items`

```python
executable_items(self) -> List[Tuple[str, Optional[str]]]
```

What runs when the document is trusted: Python code blocks and field expressions.

*Called from:* [`ReportDocument.has_executable_content`](#pyreport-model-document-reportdocument-has-executable-content)

<sub>line 97</sub>

<a id="pyreport-model-document-reportdocument-has-executable-content"></a>

#### `ReportDocument.has_executable_content`

```python
has_executable_content(self) -> bool
```

True if there is any code or field to run.

<sub>line 108</sub>

<a id="pyreport-model-document-reportdocument-cross-refs"></a>

#### `ReportDocument.cross_refs`

```python
cross_refs(self) -> List[str]
```

The targets of all cross-references (@fig:x -> "fig:x"), in order.

*Called from:* [`ReportDocument.broken_refs`](#pyreport-model-document-reportdocument-broken-refs)

<sub>line 112</sub>

<a id="pyreport-model-document-reportdocument-broken-refs"></a>

#### `ReportDocument.broken_refs`

```python
broken_refs(self) -> List[str]
```

Cross-reference targets that point to no label (sub-figures fig:grid.a count if the grid has that
many pictures), sorted.

<sub>line 116</sub>

<a id="pyreport-model-document-reportdocument-broken-refs-ok"></a>

#### `ReportDocument.broken_refs.ok`

```python
ok(target: str) -> bool
```

True if *target* is a label or a valid sub-figure of a grid.

*Called from:* [`ReportDocument.broken_refs`](#pyreport-model-document-reportdocument-broken-refs)

<sub>line 123</sub>

<a id="pyreport-model-document-reportdocument-citation-keys"></a>

#### `ReportDocument.citation_keys`

```python
citation_keys(self) -> List[str]
```

The cited reference keys in order of first use.

<sub>line 135</sub>

<a id="pyreport-model-document-reportdocument-sources"></a>

#### `ReportDocument._sources`

```python
_sources(self) -> Iterable[str]
```

The src of every picture, figure, grid picture and sheet figure.

*Called from:* [`ReportDocument.asset_refs`](#pyreport-model-document-reportdocument-asset-refs), [`ReportDocument.workbook_refs`](#pyreport-model-document-reportdocument-workbook-refs)

<sub>line 145</sub>

<a id="pyreport-model-document-reportdocument-asset-refs"></a>

#### `ReportDocument.asset_refs`

```python
asset_refs(self) -> Set[str]
```

The ids of the bundle assets (pictures) the document uses (asset:<id>).

*Called from:* [`pyreport.persistence.bundle.Bundle.unreferenced_assets`](#pyreport-persistence-bundle-bundle-unreferenced-assets)

<sub>line 155</sub>

<a id="pyreport-model-document-reportdocument-workbook-refs"></a>

#### `ReportDocument.workbook_refs`

```python
workbook_refs(self) -> Set[str]
```

The ids of the bundle workbooks the document uses (workbook:<id>).

<sub>line 159</sub>

<a id="mod-pyreport-model-structure"></a>

### pyreport.model.structure

`python/pyreport/pyreport/model/structure.py`

Document structure: numbering, table of contents, citations, problems.

Everything the editor shows that depends on the whole document is computed
here and sent as one ``structure`` message:

* ``numbering``  label -> text a cross-reference shows ("Figure 3", "Section 1.2", "(4)")
* ``numbers``    label -> the bare number ("3", "1.2", "4") for ``@x[number]``
* ``captions``   block id -> caption prefix ("Figure 3") for numbered blocks
* ``ordinal``    caption prefixes of all CAPTIONABLE blocks in document order (None:
                 not numbered); the editor matches them by position, so blocks
                 without an id get their number too
* ``toc``        [{level, number, text, index}] (appendix headings: number "A", "A.1")
* ``appendices`` label -> heading level, for labels of headings in the appendices
* ``citations``  key -> citation number (IEEE-style: order of first citation)
* ``bibliography`` [{key, number, text, known}]
* ``labels``     [{id, text, kind, preview}] for the @ menu
* ``references`` [{key, text}] for the @ menu
* ``measurements`` block id -> verdicts of a measurement table (model/measure.py)
* ``verdict``    the document's measurement verdict: PASS, FAIL, INCOMPLETE or ""
* ``problems``   [{kind, message, index}] (index: top-level block)

The export (M5) uses its template profile's formats and Word fields; the
formats here are the defaults the template profile overrides.

| Name | What it does |
|---|---|
| [`appendix_letter`](#pyreport-model-structure-appendix-letter) | 1 -> A, 26 -> Z, 27 -> AA (Word's upperLetter style). |
| [`is_appendices_marker`](#pyreport-model-structure-is-appendices-marker) | ``::: appendices`` (a generic directive): the level-1 headings after it are appendices. |
| [`plain`](#pyreport-model-structure-plain) | Inline content as plain text (math as $...$, fields as {=...}, refs as @label, citations as [key]); used for captions, the contents and tooltips. |
| [`_caption_text`](#pyreport-model-structure-caption-text) | The caption text of a figure/table/grid (its caption child) or a code block (its caption attribute). |
| [`kind_of`](#pyreport-model-structure-kind-of) | Which sequence a block is numbered in, or None. |
| [`_walk_top`](#pyreport-model-structure-walk-top) | (index of the top-level block, node) for every node in the document. |
| [`_year`](#pyreport-model-structure-year) | The year of a CSL item (issued date-parts, or a year field), as text. |
| [`_names`](#pyreport-model-structure-names) | The authors (or editors) of a CSL item as "J. Smith" (initials, family name); literal names as they are. |
| [`short_author`](#pyreport-model-structure-short-author) | "Smith", "Smith and Jones", "Smith et al." for in-text citations. |
| [`short_reference`](#pyreport-model-structure-short-reference) | "Smith et al. 2020, Title" for menus. |
| [`reference_text`](#pyreport-model-structure-reference-text) | An IEEE-like reference line (the export formats with the template's CSL style). |
| [`structure`](#pyreport-model-structure-structure) | Number everything in a document and resolve what refers to it: the single source of the numbers. |
| [`structure.chapter_no`](#pyreport-model-structure-structure-chapter-no) | The current chapter's number: "3", or the appendix letter after ::: appendices. |
| [`bibliography_html`](#pyreport-model-structure-bibliography-html) | The bibliography entries as HTML for the PyReport editor ([n] text; unknown keys marked). |

<a id="pyreport-model-structure-appendix-letter"></a>

#### `appendix_letter`

```python
appendix_letter(k: int) -> str
```

1 -> A, 26 -> Z, 27 -> AA (Word's upperLetter style).

*Called from:* [`structure`](#pyreport-model-structure-structure), [`structure.chapter_no`](#pyreport-model-structure-structure-chapter-no), [`pyreport.export.docx_writer.DocxWriter.chapter_text`](#pyreport-export-docx-writer-docxwriter-chapter-text)

<sub>line 48</sub>

<a id="pyreport-model-structure-is-appendices-marker"></a>

#### `is_appendices_marker`

```python
is_appendices_marker(n: Node) -> bool
```

``::: appendices`` (a generic directive): the level-1 headings after it are appendices.

*Called from:* [`structure`](#pyreport-model-structure-structure), [`pyreport.export.docx_writer.DocxWriter.block`](#pyreport-export-docx-writer-docxwriter-block)

<sub>line 55</sub>

<a id="pyreport-model-structure-plain"></a>

#### `plain`

```python
plain(content: Optional[List[Node]]) -> str
```

Inline content as plain text (math as $...$, fields as {=...}, refs as @label, citations as [key]); used for
captions, the contents and tooltips.

*Called from:* [`_caption_text`](#pyreport-model-structure-caption-text), [`structure`](#pyreport-model-structure-structure), [`pyreport.export.docx_writer.DocxWriter.caption_para`](#pyreport-export-docx-writer-docxwriter-caption-para)

<sub>line 64</sub>

<a id="pyreport-model-structure-caption-text"></a>

#### `_caption_text`

```python
_caption_text(n: Node) -> str
```

The caption text of a figure/table/grid (its caption child) or a code block (its caption attribute).

*Called from:* [`kind_of`](#pyreport-model-structure-kind-of), [`structure`](#pyreport-model-structure-structure)

<sub>line 86</sub>

<a id="pyreport-model-structure-kind-of"></a>

#### `kind_of`

```python
kind_of(n: Node) -> Optional[str]
```

Which sequence a block is numbered in, or None.

A label decides (``fig:``, ``tbl:``, ``eq:``, ``code:``); without one,
captioned figures and tables are still numbered, as Word would.

*Called from:* [`structure`](#pyreport-model-structure-structure), [`pyreport.export.docx_writer.DocxWriter.next_caption`](#pyreport-export-docx-writer-docxwriter-next-caption)

<sub>line 96</sub>

<a id="pyreport-model-structure-walk-top"></a>

#### `_walk_top`

```python
_walk_top(doc: Node) -> Iterable[Tuple[int, Node]]
```

(index of the top-level block, node) for every node in the document.

*Called from:* [`structure`](#pyreport-model-structure-structure)

<sub>line 123</sub>

<a id="pyreport-model-structure-year"></a>

#### `_year`

```python
_year(item: Dict[str, Any]) -> str
```

The year of a CSL item (issued date-parts, or a year field), as text.

*Called from:* [`short_reference`](#pyreport-model-structure-short-reference), [`reference_text`](#pyreport-model-structure-reference-text)

<sub>line 138</sub>

<a id="pyreport-model-structure-names"></a>

#### `_names`

```python
_names(item: Dict[str, Any], key: str='author') -> List[str]
```

The authors (or editors) of a CSL item as "J. Smith" (initials, family name); literal names as they are.

*Called from:* [`nbreport.references._names`](#nbreport-references-names), [`nbreport.references.to_csl`](#nbreport-references-to-csl), [`short_reference`](#pyreport-model-structure-short-reference), [`reference_text`](#pyreport-model-structure-reference-text)

<sub>line 147</sub>

<a id="pyreport-model-structure-short-author"></a>

#### `short_author`

```python
short_author(item: Dict[str, Any]) -> str
```

"Smith", "Smith and Jones", "Smith et al." for in-text citations.

*Called from:* [`nbreport.references.notebook_references`](#nbreport-references-notebook-references), [`structure`](#pyreport-model-structure-structure)

<sub>line 162</sub>

<a id="pyreport-model-structure-short-reference"></a>

#### `short_reference`

```python
short_reference(item: Dict[str, Any]) -> str
```

"Smith et al. 2020, Title" for menus.

*Called from:* [`nbreport.references.notebook_references`](#nbreport-references-notebook-references), [`structure`](#pyreport-model-structure-structure)

<sub>line 175</sub>

<a id="pyreport-model-structure-reference-text"></a>

#### `reference_text`

```python
reference_text(item: Dict[str, Any]) -> str
```

An IEEE-like reference line (the export formats with the template's CSL style).

*Called from:* [`nbreport.references.notebook_references`](#nbreport-references-notebook-references), [`structure`](#pyreport-model-structure-structure)

<sub>line 189</sub>

<a id="pyreport-model-structure-structure"></a>

#### `structure`

```python
structure(doc: Node, library: Optional[List[Dict[str, Any]]]=None, formats: Optional[Dict[str, str]]=None, chapter_numbers: bool=False, field_value=None) -> Dict[str, Any]
```

Number everything in a document and resolve what refers to it: the single source of the numbers.

Headings are numbered 1, 1.1 … (Appendix A, A.1 … after ``::: appendices``); figures, tables, equations
and listings get "Figure 1" … (per chapter with *chapter_numbers*, "Figure 2-1"); *formats* overrides the
words and patterns (DEFAULT_FORMATS). Citations are numbered in order of first use and looked up in
*library* (CSL items). *field_value(field node) -> str | None* gives fields' last values (measured cells
may be fields).

Returns a dict: ``numbering`` (label -> "Figure 1"), ``numbers`` (label -> "1"), ``captions``, ``ordinal``
(per top-level block), ``toc`` (headings), ``labels``, ``citations`` (key -> "1"), ``bibliography``
(cited entries in order), ``references`` and ``authors`` (all of the library), ``measurements`` and
``verdict``, ``appendices`` (label -> letter index) and ``problems`` (unknown labels, citations not in the
library, duplicate labels, failed measurements). The Word export, the editor and the VS Code extension's
numbering.js follow the same rules.

*Called from:* [`pyreport.export.docx_writer.DocxWriter.__init__`](#pyreport-export-docx-writer-docxwriter-init)

<sub>line 235</sub>

<a id="pyreport-model-structure-structure-chapter-no"></a>

#### `structure.chapter_no`

```python
chapter_no() -> str
```

The current chapter's number: "3", or the appendix letter after ::: appendices.

*Called from:* [`structure`](#pyreport-model-structure-structure)

<sub>line 272</sub>

<a id="pyreport-model-structure-bibliography-html"></a>

#### `bibliography_html`

```python
bibliography_html(entries: List[Dict[str, Any]]) -> str
```

The bibliography entries as HTML for the PyReport editor ([n] text; unknown keys marked).

<sub>line 373</sub>

<a id="mod-pyreport-model-fields"></a>

### pyreport.model.fields

`python/pyreport/pyreport/model/fields.py`

Inline field syntax ``{=expr}`` / ``{=expr:format}``.

The expression ends at the first ``}`` outside brackets and string literals;
the format spec starts at the first ``:`` outside brackets and strings (the
same rule as f-strings, so ``lambda`` needs parentheses).

| Name | What it does |
|---|---|
| [`scan_field`](#pyreport-model-fields-scan-field) | Scan a field starting at ``src[pos:pos+2] == "{="``. |
| [`format_field`](#pyreport-model-fields-format-field) | The Markdown of a field: {=expr} or {=expr:fmt}. |
| [`field_ok`](#pyreport-model-fields-field-ok) | True if the field can be written and read back unchanged. |

<a id="pyreport-model-fields-scan-field"></a>

#### `scan_field`

```python
scan_field(src: str, pos: int) -> Optional[Tuple[str, Optional[str], int]]
```

Scan a field starting at ``src[pos:pos+2] == "{="``.

Returns ``(expr, format, end)`` with *end* just after the closing brace,
or None if there is no complete field (unbalanced, newline, empty).

*Called from:* [`pyreport.model.markdown_in.rule_field`](#pyreport-model-markdown-in-rule-field), [`field_ok`](#pyreport-model-fields-field-ok)

<sub>line 16</sub>

<a id="pyreport-model-fields-format-field"></a>

#### `format_field`

```python
format_field(expr: str, fmt: Optional[str]) -> str
```

The Markdown of a field: {=expr} or {=expr:fmt}.

*Called from:* [`pyreport.model.markdown_out._Inline.node`](#pyreport-model-markdown-out-inline-node), [`field_ok`](#pyreport-model-fields-field-ok)

<sub>line 74</sub>

<a id="pyreport-model-fields-field-ok"></a>

#### `field_ok`

```python
field_ok(expr: str, fmt: Optional[str]) -> bool
```

True if the field can be written and read back unchanged.

*Called from:* [`pyreport.model.schema._inlines`](#pyreport-model-schema-inlines)

<sub>line 79</sub>

<a id="mod-pyreport-model-bibtex"></a>

### pyreport.model.bibtex

`python/pyreport/pyreport/model/bibtex.py`

A small BibTeX reader: entries -> CSL-JSON items (no dependencies).

Covers what reference managers export: ``@type{key, field = {value}, ...}``
with braces or quotes, ``#`` concatenation, ``@string`` macros, months,
and the common LaTeX accents.  ``@comment`` and ``@preamble`` are skipped.

| Name | What it does |
|---|---|
| [`BibtexError`](#pyreport-model-bibtex-bibtexerror) | The BibTeX text can't be parsed (unbalanced braces, unexpected end ...). |
| [`latex_to_text`](#pyreport-model-bibtex-latex-to-text) | BibTeX/LaTeX text as plain Unicode: accents (\"o -> ö), special letters (\o, \ss), escaped characters, -- -> en dash, ~ -> no-break space; other commands are dropped, their argument text kept. |
| [`latex_to_text.accent`](#pyreport-model-bibtex-latex-to-text-accent) | One accent command and letter as the accented character. |
| [`_skip_ws`](#pyreport-model-bibtex-skip-ws) | The index of the next non-whitespace character from *i*. |
| [`_braced`](#pyreport-model-bibtex-braced) | The text inside the {...} group starting at *i* (nested braces kept) and the index after it. |
| [`_value`](#pyreport-model-bibtex-value) | One field value: {braced}, "quoted", a number or a @string name, joined with # ; returns (text, index after it). |
| [`parse_bibtex`](#pyreport-model-bibtex-parse-bibtex) | [(type, key, {field: raw value})] |
| [`_people`](#pyreport-model-bibtex-people) | A BibTeX author/editor list ("Smith, John and Jane Doe and {IEC}") as CSL names; braced names are literal. |
| [`to_csl`](#pyreport-model-bibtex-to-csl) | One BibTeX entry as a CSL item: the type mapped (TYPES), author/editor as names, year/month as issued, the other fields under their CSL names (journal -> container-title, number, publisher, url ...). |
| [`bibtex_to_csl`](#pyreport-model-bibtex-bibtex-to-csl) | All entries of a .bib file as CSL items (used for references.bib). |

<a id="pyreport-model-bibtex-bibtexerror"></a>

#### `BibtexError`

```python
class BibtexError(ValueError)
```

The BibTeX text can't be parsed (unbalanced braces, unexpected end ...).

<sub>line 32</sub>

<a id="pyreport-model-bibtex-latex-to-text"></a>

#### `latex_to_text`

```python
latex_to_text(s: str) -> str
```

BibTeX/LaTeX text as plain Unicode: accents (\"o -> ö), special letters (\o, \ss), escaped characters, -- ->
en dash, ~ -> no-break space; other commands are dropped, their argument text kept.

*Called from:* [`_people`](#pyreport-model-bibtex-people), [`to_csl`](#pyreport-model-bibtex-to-csl)

<sub>line 37</sub>

<a id="pyreport-model-bibtex-latex-to-text-accent"></a>

#### `latex_to_text.accent`

```python
accent(m)
```

One accent command and letter as the accented character.

<sub>line 41</sub>

<a id="pyreport-model-bibtex-skip-ws"></a>

#### `_skip_ws`

```python
_skip_ws(src: str, i: int) -> int
```

The index of the next non-whitespace character from *i*.

*Called from:* [`_value`](#pyreport-model-bibtex-value), [`parse_bibtex`](#pyreport-model-bibtex-parse-bibtex)

<sub>line 54</sub>

<a id="pyreport-model-bibtex-braced"></a>

#### `_braced`

```python
_braced(src: str, i: int) -> Tuple[str, int]
```

The text inside the {...} group starting at *i* (nested braces kept) and the index after it.

*Called from:* [`_value`](#pyreport-model-bibtex-value), [`parse_bibtex`](#pyreport-model-bibtex-parse-bibtex)

<sub>line 61</sub>

<a id="pyreport-model-bibtex-value"></a>

#### `_value`

```python
_value(src: str, i: int, strings: Dict[str, str]) -> Tuple[str, int]
```

One field value: {braced}, "quoted", a number or a @string name, joined with # ; returns (text, index after
it).

*Called from:* [`parse_bibtex`](#pyreport-model-bibtex-parse-bibtex)

<sub>line 79</sub>

<a id="pyreport-model-bibtex-parse-bibtex"></a>

#### `parse_bibtex`

```python
parse_bibtex(src: str) -> List[Tuple[str, str, Dict[str, str]]]
```

[(type, key, {field: raw value})]

*Called from:* [`bibtex_to_csl`](#pyreport-model-bibtex-bibtex-to-csl)

<sub>line 116</sub>

<a id="pyreport-model-bibtex-people"></a>

#### `_people`

```python
_people(raw: str) -> List[Dict[str, str]]
```

A BibTeX author/editor list ("Smith, John and Jane Doe and {IEC}") as CSL names; braced names are literal.

*Called from:* [`to_csl`](#pyreport-model-bibtex-to-csl)

<sub>line 169</sub>

<a id="pyreport-model-bibtex-to-csl"></a>

#### `to_csl`

```python
to_csl(kind: str, key: str, fields: Dict[str, str]) -> Dict[str, Any]
```

One BibTeX entry as a CSL item: the type mapped (TYPES), author/editor as names, year/month as issued, the
other fields under their CSL names (journal -> container-title, number, publisher, url ...).

*Called from:* [`nbreport.references.load_file`](#nbreport-references-load-file), [`nbreport.references.load`](#nbreport-references-load), [`bibtex_to_csl`](#pyreport-model-bibtex-bibtex-to-csl)

<sub>line 188</sub>

<a id="pyreport-model-bibtex-bibtex-to-csl"></a>

#### `bibtex_to_csl`

```python
bibtex_to_csl(src: str) -> List[Dict[str, Any]]
```

All entries of a .bib file as CSL items (used for references.bib).

*Called from:* [`nbreport.references.load_file`](#nbreport-references-load-file)

<sub>line 219</sub>

<a id="mod-pyreport-model-measure"></a>

### pyreport.model.measure

`python/pyreport/pyreport/model/measure.py`

Measurement tables: column roles, values with units, verdicts (SPEC §8).

A measurement table is a ``measurementTable`` block holding a table.  Its
``extra`` attributes say what each column is::

```text
roles="label unit min nom max measured result note"   one role per column ("-" for a free column)
tested_by="..." date="..." equipment="..."           sign-off (protocol mode)

```
The ``result`` column is never typed: PASS when min <= measured <= max (each
bound optional), FAIL otherwise, empty while nothing is measured.  Measured
cells may hold fields (``{=expr}``); their last values count.

| Name | What it does |
|---|---|
| [`guess_roles`](#pyreport-model-measure-guess-roles) | Guess each column's role in a measurement table from its header: min/lower/LSL -> min, max/upper/USL -> max, measured/value/actual -> measured, result/verdict -> result, unit, label ...; "-" for none. A role is used once; the first column becomes the label if nothing else is. |
| [`roles_of`](#pyreport-model-measure-roles-of) | Roles of a measurement table's columns (stored, else guessed from the header). |
| [`_cell_text`](#pyreport-model-measure-cell-text) | The text of a table cell, with fields evaluated by *field_value* and inline math as its LaTeX. |
| [`header_texts`](#pyreport-model-measure-header-texts) | The texts of a table's first row (its header). |
| [`table_values`](#pyreport-model-measure-table-values) | (header, body rows) as text; fields replaced by their values. |
| [`verdict_of`](#pyreport-model-measure-verdict-of) | "pass", "fail" or "" for one row given {role: text}. |
| [`evaluate`](#pyreport-model-measure-evaluate) | Verdicts of a measurement table: {roles, rows: ["pass"\|"fail"\|""], passed, failed, total, verdict, summary}. |
| [`overall`](#pyreport-model-measure-overall) | The document's verdict over all measurement tables. |
| [`new_table`](#pyreport-model-measure-new-table) | A measurement table block with the given column roles and empty rows. |

<a id="pyreport-model-measure-guess-roles"></a>

#### `guess_roles`

```python
guess_roles(headers: List[str]) -> List[str]
```

Guess each column's role in a measurement table from its header: min/lower/LSL -> min, max/upper/USL -> max,
measured/value/actual -> measured, result/verdict -> result, unit, label ...; "-" for none. A role is used
once; the first column becomes the label if nothing else is.

*Called from:* [`nbreport.measurement_table`](#nbreport-measurement-table), [`roles_of`](#pyreport-model-measure-roles-of)

<sub>line 36</sub>

<a id="pyreport-model-measure-roles-of"></a>

#### `roles_of`

```python
roles_of(block: S.Node, ncols: int) -> List[str]
```

Roles of a measurement table's columns (stored, else guessed from the header).

*Called from:* [`evaluate`](#pyreport-model-measure-evaluate)

<sub>line 55</sub>

<a id="pyreport-model-measure-cell-text"></a>

#### `_cell_text`

```python
_cell_text(cell: S.Node, field_value) -> str
```

The text of a table cell, with fields evaluated by *field_value* and inline math as its LaTeX.

*Called from:* [`nbreport.figures.table`](#nbreport-figures-table), [`header_texts`](#pyreport-model-measure-header-texts), [`table_values`](#pyreport-model-measure-table-values)

<sub>line 66</sub>

<a id="pyreport-model-measure-header-texts"></a>

#### `header_texts`

```python
header_texts(table: S.Node) -> List[str]
```

The texts of a table's first row (its header).

*Called from:* [`roles_of`](#pyreport-model-measure-roles-of)

<sub>line 81</sub>

<a id="pyreport-model-measure-table-values"></a>

#### `table_values`

```python
table_values(block: S.Node, field_value=lambda n: None) -> Tuple[List[str], List[List[str]]]
```

(header, body rows) as text; fields replaced by their values.

*Called from:* [`evaluate`](#pyreport-model-measure-evaluate)

<sub>line 89</sub>

<a id="pyreport-model-measure-verdict-of"></a>

#### `verdict_of`

```python
verdict_of(row: Dict[str, str]) -> str
```

"pass", "fail" or "" for one row given {role: text}.

*Called from:* [`nbreport.MeasurementTable.__init__`](#nbreport-measurementtable-init), [`evaluate`](#pyreport-model-measure-evaluate)

<sub>line 98</sub>

<a id="pyreport-model-measure-evaluate"></a>

#### `evaluate`

```python
evaluate(block: S.Node, field_value=lambda n: None) -> Dict[str, Any]
```

Verdicts of a measurement table: {roles, rows: ["pass"|"fail"|""], passed, failed, total, verdict, summary}.

*Called from:* [`pyreport.model.structure.structure`](#pyreport-model-structure-structure)

<sub>line 113</sub>

<a id="pyreport-model-measure-overall"></a>

#### `overall`

```python
overall(results: List[Dict[str, Any]]) -> str
```

The document's verdict over all measurement tables.

*Called from:* [`pyreport.model.structure.structure`](#pyreport-model-structure-structure)

<sub>line 139</sub>

<a id="pyreport-model-measure-new-table"></a>

#### `new_table`

```python
new_table(roles: List[str], rows: int) -> S.Node
```

A measurement table block with the given column roles and empty rows.

<sub>line 151</sub>

---

## PyReport: Word export

<a id="mod-pyreport-export-profile"></a>

### pyreport.export.profile

`python/pyreport/pyreport/export/profile.py`

Template profiles: how a Word template is filled (SPEC §10.2), and the template inspector.

A profile is a JSON file (``<name>.json``) kept in the profiles folder
(``<user data>/templates``), usually next to a copy of nothing: it points at
the template where it lives (company templates usually sit on a share)::

```text
{
  "name": "company-report",
  "template": "C:/Templates/Company Report.dotx",
  "body": {"content_control_tag": "body"},
  "fields": {"title": {"content_control_tag": "Title", "required": true}, ...},
  "revision_table": {"table_tag": "RevHistory", "columns": ["rev", "date", "text"]},
  "styles": {"heading": ["Heading 1", ...], "body": "Body Text", "caption": "Caption",
             "code": "Code", "table": "Table Grid", "quote": "Quote", "bibliography": "Bibliography"},
  "numbering": {"fig": "Figure {n}", "tbl": "Table {n}", "eq": "({n})", "code": "Listing {n}",
                "chapters": false},
  "csl": null,
  "code_default": "output",
  "table_caption": "above",
  "bibliography_heading": "References"
}
```

| Name | What it does |
|---|---|
| [`list_field`](#pyreport-export-profile-list-field) | (what, TOC instruction) if *name* ("toc", "List of figures", "table-of-contents" ...) means a list, else None. |
| [`ProfileError`](#pyreport-export-profile-profileerror) | A template profile can't be read or is incomplete (no name or template, bad fields). |
| [`Profile`](#pyreport-export-profile-profile) | A template profile: how a Word template is filled. *template*: the .docx/.dotx (relative to the profile file); *body*: where the report text goes (content control tag/title); *fields*: front-matter key -> where its value goes (content_control_tag/title, document_property, required); *revision_table*: the table for revisions:; *styles*: Word styles for body text, captions, code, tables ...; *numbering*: caption words and patterns (fig, tbl, eq, code, sec, appendix) and chapter numbering; *code_default*: what code cells show by default; *table_caption*: above/below; *bibliography_heading*: the heading before the reference list (None: none). Stored as <profiles>/<name>.json. |
| [`Profile.from_dict`](#pyreport-export-profile-profile-from-dict) | A profile from its JSON data, with default styles and numbering filled in; ProfileError if it has no name or template or the fields are malformed. |
| [`Profile.load`](#pyreport-export-profile-profile-load) | Read a profile .json file. |
| [`Profile.to_dict`](#pyreport-export-profile-profile-to-dict) | The profile as JSON data (what save() writes). |
| [`Profile.save`](#pyreport-export-profile-profile-save) | Write the profile as JSON (safely, through a .tmp file) to *path* or where it was loaded from; returns the path. |
| [`Profile.template_path`](#pyreport-export-profile-profile-template-path) | The template, relative paths resolved against the profile's folder. |
| [`Profile.numbering_formats`](#pyreport-export-profile-profile-numbering-formats) | The caption formats from *numbering* that structure() understands (fig, tbl, eq, code, sec, appendix). |
| [`profiles_dir`](#pyreport-export-profile-profiles-dir) | The folder with the template profiles: %APPDATA%\PyReport\templates on Windows (created if missing). |
| [`list_profiles`](#pyreport-export-profile-list-profiles) | All readable profiles in the folder, sorted by file name (unreadable ones are skipped). |
| [`find_profile`](#pyreport-export-profile-find-profile) | The profile named *name*, or None. |
| [`template_bytes_as_docx`](#pyreport-export-profile-template-bytes-as-docx) | A .dotx/.dotm/.docx as .docx bytes python-docx can open (templates differ only in content type). |
| [`TemplateInfo`](#pyreport-export-profile-templateinfo) | What inspect_template found in a Word template: content controls (tag, title, kind, where, text), bookmarks, paragraph/character/table styles, core and custom properties, and tables (caption, description, tag). |
| [`_sdt_info`](#pyreport-export-profile-sdt-info) | A content control's tag, title, kind (text, date, dropDownList ...), level (inline/block), where it is and its text. |
| [`inspect_template`](#pyreport-export-profile-inspect-template) | What a template offers: content controls, bookmarks, styles, properties, captioned tables. |
| [`_norm`](#pyreport-export-profile-norm) | A name reduced to lowercase letters and digits, to compare field names loosely ("Prepared By" == "prepared_by"). |
| [`suggest_profile`](#pyreport-export-profile-suggest-profile) | A first profile for a template: content controls matched to PyReport's front matter by name. |

<a id="pyreport-export-profile-list-field"></a>

#### `list_field`

```python
list_field(name: str)
```

(what, TOC instruction) if *name* ("toc", "List of figures", "table-of-contents" ...) means a list, else None.

*Called from:* [`nbreport.wordtemplate._list_key`](#nbreport-wordtemplate-list-key), [`pyreport.export.docx_writer.DocxWriter.fill_fields`](#pyreport-export-docx-writer-docxwriter-fill-fields)

<sub>line 77</sub>

<a id="pyreport-export-profile-profileerror"></a>

#### `ProfileError`

```python
class ProfileError(ValueError)
```

A template profile can't be read or is incomplete (no name or template, bad fields).

<sub>line 85</sub>

<a id="pyreport-export-profile-profile"></a>

#### `Profile`

```python
class Profile
```

A template profile: how a Word template is filled. *template*: the .docx/.dotx (relative to the profile
file); *body*: where the report text goes (content control tag/title); *fields*: front-matter key -> where
its value goes (content_control_tag/title, document_property, required); *revision_table*: the table for
revisions:; *styles*: Word styles for body text, captions, code, tables ...; *numbering*: caption words and
patterns (fig, tbl, eq, code, sec, appendix) and chapter numbering; *code_default*: what code cells show by
default; *table_caption*: above/below; *bibliography_heading*: the heading before the reference list (None:
none). Stored as <profiles>/<name>.json.

<sub>line 91</sub>

<a id="pyreport-export-profile-profile-from-dict"></a>

#### `Profile.from_dict`

```python
from_dict(cls, data: Dict[str, Any], path: Optional[str]=None) -> 'Profile'
```

A profile from its JSON data, with default styles and numbering filled in; ProfileError if it has no
name or template or the fields are malformed.

*Called from:* [`Profile.load`](#pyreport-export-profile-profile-load), [`pyreport.export.sample_template.build_sample_template`](#pyreport-export-sample-template-build-sample-template)

<sub>line 115</sub>

<a id="pyreport-export-profile-profile-load"></a>

#### `Profile.load`

```python
load(cls, path: str) -> 'Profile'
```

Read a profile .json file.

*Called from:* [`nbreport.convert.read_notebook`](#nbreport-convert-read-notebook), [`nbreport.convert._Converter.convert`](#nbreport-convert-converter-convert), [`nbreport.references.notebook_references`](#nbreport-references-notebook-references), [`nbreport.export.find_profile`](#nbreport-export-find-profile), [`nbreport.files.load_annotation`](#nbreport-files-load-annotation), [`nbreport.files._is_sketch`](#nbreport-files-is-sketch), [`nbreport.files.extract_attachments`](#nbreport-files-extract-attachments), [`nbreport.files.write_vscode`](#nbreport-files-write-vscode), [`nbreport.vsix.build_vsix`](#nbreport-vsix-build-vsix), [`list_profiles`](#pyreport-export-profile-list-profiles)

<sub>line 138</sub>

<a id="pyreport-export-profile-profile-to-dict"></a>

#### `Profile.to_dict`

```python
to_dict(self) -> Dict[str, Any]
```

The profile as JSON data (what save() writes).

*Called from:* [`Profile.save`](#pyreport-export-profile-profile-save)

<sub>line 147</sub>

<a id="pyreport-export-profile-profile-save"></a>

#### `Profile.save`

```python
save(self, path: Optional[str]=None) -> str
```

Write the profile as JSON (safely, through a .tmp file) to *path* or where it was loaded from;
returns the path.

*Called from:* [`nbreport.inputs.clipboard_png`](#nbreport-inputs-clipboard-png), [`nbreport.inputs._to_png`](#nbreport-inputs-to-png), [`nbreport.figures._image_of`](#nbreport-figures-image-of), [`nbreport.wordtemplate.convert_template`](#nbreport-wordtemplate-convert-template), [`nbreport.wordtemplate.make_profile`](#nbreport-wordtemplate-make-profile), [`nbreport.template.example_workbook`](#nbreport-template-example-workbook), [`nbreport.testsuite._templates`](#nbreport-testsuite-templates), [`nbreport.testsuite._templates.save`](#nbreport-testsuite-templates-save), [`nbreport.testsuite.results_sheet`](#nbreport-testsuite-results-sheet), [`pyreport.export.docx_writer.export_docx`](#pyreport-export-docx-writer-export-docx), [`pyreport.export.sample_template.build_sample_template`](#pyreport-export-sample-template-build-sample-template), [`pyreport.pictures.image_png`](#pyreport-pictures-image-png)

<sub>line 154</sub>

<a id="pyreport-export-profile-profile-template-path"></a>

#### `Profile.template_path`

```python
template_path(self) -> str
```

The template, relative paths resolved against the profile's folder.

*Called from:* [`nbreport.wordtemplate.summary`](#nbreport-wordtemplate-summary), [`nbreport.wordtemplate.list_lines`](#nbreport-wordtemplate-list-lines), [`pyreport.export.docx_writer.DocxWriter.__init__`](#pyreport-export-docx-writer-docxwriter-init)

<sub>line 169</sub>

<a id="pyreport-export-profile-profile-numbering-formats"></a>

#### `Profile.numbering_formats`

```python
numbering_formats(self) -> Dict[str, str]
```

The caption formats from *numbering* that structure() understands (fig, tbl, eq, code, sec,
appendix).

*Called from:* [`nbreport.export.numbering_of`](#nbreport-export-numbering-of), [`pyreport.export.docx_writer.DocxWriter.__init__`](#pyreport-export-docx-writer-docxwriter-init)

<sub>line 176</sub>

<a id="pyreport-export-profile-profiles-dir"></a>

#### `profiles_dir`

```python
profiles_dir() -> str
```

The folder with the template profiles: %APPDATA%\PyReport\templates on Windows (created if missing).

*Called from:* [`nbreport.export.find_profile`](#nbreport-export-find-profile), [`nbreport.wordtemplate.default_profile_name`](#nbreport-wordtemplate-default-profile-name), [`nbreport.wordtemplate.set_default`](#nbreport-wordtemplate-set-default), [`nbreport.wordtemplate.make_profile`](#nbreport-wordtemplate-make-profile), [`list_profiles`](#pyreport-export-profile-list-profiles)

<sub>line 183</sub>

<a id="pyreport-export-profile-list-profiles"></a>

#### `list_profiles`

```python
list_profiles(directory: Optional[str]=None) -> List[Profile]
```

All readable profiles in the folder, sorted by file name (unreadable ones are skipped).

*Called from:* [`nbreport.export.find_profile`](#nbreport-export-find-profile), [`nbreport.wordtemplate.list_lines`](#nbreport-wordtemplate-list-lines), [`nbreport.__main__.main`](#nbreport-main-main), [`find_profile`](#pyreport-export-profile-find-profile)

<sub>line 192</sub>

<a id="pyreport-export-profile-find-profile"></a>

#### `find_profile`

```python
find_profile(name: str, directory: Optional[str]=None) -> Optional[Profile]
```

The profile named *name*, or None.

*Called from:* [`nbreport.export.numbering_of`](#nbreport-export-numbering-of), [`nbreport.export.export`](#nbreport-export-export)

<sub>line 207</sub>

<a id="pyreport-export-profile-template-bytes-as-docx"></a>

#### `template_bytes_as_docx`

```python
template_bytes_as_docx(path: str) -> bytes
```

A .dotx/.dotm/.docx as .docx bytes python-docx can open (templates differ only in content type).

*Called from:* [`nbreport.wordtemplate.convert_template`](#nbreport-wordtemplate-convert-template), [`inspect_template`](#pyreport-export-profile-inspect-template), [`pyreport.export.docx_writer.DocxWriter.__init__`](#pyreport-export-docx-writer-docxwriter-init)

<sub>line 217</sub>

<a id="pyreport-export-profile-templateinfo"></a>

#### `TemplateInfo`

```python
class TemplateInfo
```

What inspect_template found in a Word template: content controls (tag, title, kind, where, text), bookmarks,
paragraph/character/table styles, core and custom properties, and tables (caption, description, tag).

<sub>line 238</sub>

<a id="pyreport-export-profile-sdt-info"></a>

#### `_sdt_info`

```python
_sdt_info(sdt, where: str) -> Dict[str, str]
```

A content control's tag, title, kind (text, date, dropDownList ...), level (inline/block), where it is and
its text.

*Called from:* [`inspect_template`](#pyreport-export-profile-inspect-template)

<sub>line 252</sub>

<a id="pyreport-export-profile-inspect-template"></a>

#### `inspect_template`

```python
inspect_template(path: str) -> TemplateInfo
```

What a template offers: content controls, bookmarks, styles, properties, captioned tables.

*Called from:* [`nbreport.wordtemplate.make_profile`](#nbreport-wordtemplate-make-profile), [`suggest_profile`](#pyreport-export-profile-suggest-profile)

<sub>line 271</sub>

<a id="pyreport-export-profile-norm"></a>

#### `_norm`

```python
_norm(name: str) -> str
```

A name reduced to lowercase letters and digits, to compare field names loosely ("Prepared By" ==
"prepared_by").

*Called from:* [`nbreport.wordtemplate._field_name`](#nbreport-wordtemplate-field-name), [`suggest_profile`](#pyreport-export-profile-suggest-profile)

<sub>line 324</sub>

<a id="pyreport-export-profile-suggest-profile"></a>

#### `suggest_profile`

```python
suggest_profile(path: str, name: str) -> Profile
```

A first profile for a template: content controls matched to PyReport's front matter by name.

*Called from:* [`nbreport.wordtemplate.make_profile`](#nbreport-wordtemplate-make-profile)

<sub>line 331</sub>

<a id="mod-pyreport-export-docx-writer"></a>

### pyreport.export.docx_writer

`python/pyreport/pyreport/export/docx_writer.py`

DOCX export through a Word template (SPEC §10.1).

The template is opened as it is (styles, numbering, headers, footers, title
page and sections stay), content controls and properties are filled from the
front matter, the revision table from ``revisions``, and the body is written
at the body content control (or bookmark, or the end).

Numbers are real Word fields: captions are ``SEQ`` fields (``STYLEREF`` for
chapter numbers) inside ``_Ref`` bookmarks, cross-references are ``REF`` /
``PAGEREF`` fields, the table of contents is a ``TOC`` field.  Cached field
results are PyReport's own numbering, so the document reads right even before
Word updates the fields (it does on open, and the PDF route does it first).

| Name | What it does |
|---|---|
| [`w`](#pyreport-export-docx-writer-w) | The Clark name of a w: tag, for lxml. |
| [`el`](#pyreport-export-docx-writer-el) | ``el("p")`` -> <w:p>; attributes become w: attributes. |
| [`width_emu`](#pyreport-export-docx-writer-width-emu) | A picture width ("70%", "1cm", "25mm", "2in", "72pt", "300px") in EMU; None if it isn't one. |
| [`ExportLog`](#pyreport-export-docx-writer-exportlog) | The messages of one export: (level, message) with level info, warning or error. |
| [`ExportLog.info`](#pyreport-export-docx-writer-exportlog-info) | Record an info message. |
| [`ExportLog.warn`](#pyreport-export-docx-writer-exportlog-warn) | Record a warning (each text once). |
| [`ExportLog.error`](#pyreport-export-docx-writer-exportlog-error) | Record an error (each text once). |
| [`ExportLog.errors`](#pyreport-export-docx-writer-exportlog-errors) | The error messages. |
| [`ExportLog.warnings`](#pyreport-export-docx-writer-exportlog-warnings) | The warning messages. |
| [`ExportLog.text`](#pyreport-export-docx-writer-exportlog-text) | All messages as "LEVEL: message" lines. |
| [`ExportError`](#pyreport-export-docx-writer-exporterror) | The export could not be done at all (template missing or unreadable, file can't be written); *log* holds the messages so far. |
| [`ExportError.__init__`](#pyreport-export-docx-writer-exporterror-init) | The message and the log. |
| [`_mml2omml`](#pyreport-export-docx-writer-mml2omml) | The XSLT that turns MathML into Word equations (Office's MML2OMML.XSL, or PYREPORT_MML2OMML), loaded once; None if there is none (equations are then written as text). |
| [`omml`](#pyreport-export-docx-writer-omml) | LaTeX -> Office Math (m:oMath), or None if it cannot be converted. |
| [`_fences`](#pyreport-export-docx-writer-fences) | \left( ... \right) arrives as an mrow between stretchy fence operators, and the brackets of a matrix (pmatrix, bmatrix …) as plain <mo> next to the <mtable>; Office's MML2OMML only makes growing brackets (m:d) from <mfenced>, so both are rewritten. |
| [`_spaces`](#pyreport-export-docx-writer-spaces) | \quad, \, … arrive as <mspace width="1em"/>, which Office's MML2OMML drops ("Ωif"): they become <mtext> with the Unicode space of about that width. |
| [`_nary_operands`](#pyreport-export-docx-writer-nary-operands) | Office's MML2OMML turns \sum_{i=1}^{N} and \int_0^1 into an n-ary operator with an empty operand box and leaves the summand / integrand after it. Move what follows the operator into its box, up to the next relation (= < > …) or the end of the group. |
| [`_nary_operands.empty`](#pyreport-export-docx-writer-nary-operands-empty) | True if the operand box *e* holds nothing but empty runs and properties. |
| [`_nary_operands.relation`](#pyreport-export-docx-writer-nary-operands-relation) | True if *e* is a run with a relation (= < > …) or a comma: the operand ends before it. |
| [`math_png`](#pyreport-export-docx-writer-math-png) | Fallback: the formula as a picture (Matplotlib MathText). |
| [`DocxWriter`](#pyreport-export-docx-writer-docxwriter) | Writes one bundle into a copy of the profile's Word template: numbers everything with structure(), turns each block into WordprocessingML (paragraphs, tables, pictures, equations, captions with SEQ fields, REF fields for references), puts the body at the profile's body place, fills fields, document properties and the revision table, resolves the contents/lists and the template's own fields. export_docx() drives it. |
| [`DocxWriter.__init__`](#pyreport-export-docx-writer-docxwriter-init) | Open the template (a .dotx is read as .docx), keep the bundle, profile and log, and number the document (structure() with the profile's caption formats and chapter numbering). ExportError if the template is missing or unreadable. |
| [`DocxWriter.__init__.field_value`](#pyreport-export-docx-writer-docxwriter-init-field-value) | The cached value of a field node ({=expr}) from the last run, or None. |
| [`DocxWriter.style_id`](#pyreport-export-docx-writer-docxwriter-style-id) | The style id for a role in the profile ("body", "caption", "code", "table" ...) or a style name; a missing code or bibliography style is created, other missing styles are warned about once and *fallback* is used. |
| [`DocxWriter.heading_style`](#pyreport-export-docx-writer-docxwriter-heading-style) | The style id for a heading level (the profile's heading styles, else "Heading N"); warns once if the template has no such style. |
| [`DocxWriter._create_code_style`](#pyreport-export-docx-writer-docxwriter-create-code-style) | Add a paragraph style for code (Consolas 9 pt, no spacing) when the template has none. |
| [`DocxWriter._create_bibliography_style`](#pyreport-export-docx-writer-docxwriter-create-bibliography-style) | Add a paragraph style for the reference list (based on the body text, hanging indent) when the template has none; Word's own "Bibliography" style is only in a document once it has been used there. |
| [`DocxWriter._heading_numbered`](#pyreport-export-docx-writer-docxwriter-heading-numbered) | Do the template's heading styles carry numbering (needed for "Section 2.1" references)? |
| [`DocxWriter._style_numpr`](#pyreport-export-docx-writer-docxwriter-style-numpr) | The numPr of a paragraph style (or of a style it is based on). |
| [`DocxWriter._abstract_of`](#pyreport-export-docx-writer-docxwriter-abstract-of) | The w:abstractNum a numbering property refers to (following a style link), from numbering.xml; used to copy the heading numbering for appendices. |
| [`DocxWriter._heading_ilvl`](#pyreport-export-docx-writer-docxwriter-heading-ilvl) | The list level the template's heading style uses for a heading level. |
| [`DocxWriter.appendix_num_id`](#pyreport-export-docx-writer-docxwriter-appendix-num-id) | A copy of the headings' numbering whose first level is "Appendix A", "Appendix B" … |
| [`DocxWriter.chapter_text`](#pyreport-export-docx-writer-docxwriter-chapter-text) | The current chapter as text: "3", or the letter in the appendices. |
| [`DocxWriter.para`](#pyreport-export-docx-writer-docxwriter-para) | A new paragraph with a style, children, alignment, keep-with-next and extra paragraph properties. |
| [`DocxWriter.run`](#pyreport-export-docx-writer-docxwriter-run) | A run with *text* and the formatting of its marks (code font, bold, italic, strike, highlight, underline, sub/superscript) and a character style. |
| [`DocxWriter.field_runs`](#pyreport-export-docx-writer-docxwriter-field-runs) | The runs of a complex field: begin, instruction, separate, cached result, end (the result shows until Word updates fields). |
| [`DocxWriter.field_runs.r`](#pyreport-export-docx-writer-docxwriter-field-runs-r) | A run holding *kids*, with the given formatting. |
| [`DocxWriter.bookmark_name`](#pyreport-export-docx-writer-docxwriter-bookmark-name) | A unique hidden bookmark name (_Ref + 9 digits from the label), as Word itself names them for cross-references. |
| [`DocxWriter.wrap_bookmark`](#pyreport-export-docx-writer-docxwriter-wrap-bookmark) | Put a bookmark around *elements*. |
| [`DocxWriter.numbered_label`](#pyreport-export-docx-writer-docxwriter-numbered-label) | Runs for "Figure 3" with SEQ / STYLEREF fields, in bookmarks when the block has a label. |
| [`DocxWriter.next_caption`](#pyreport-export-docx-writer-docxwriter-next-caption) | (kind, cached number) for a captionable block, following struct["ordinal"]. |
| [`DocxWriter.caption_para`](#pyreport-export-docx-writer-docxwriter-caption-para) | A caption paragraph: the numbered label ("Figure " + SEQ field, bookmarked for REF fields), ": " and the caption text, in the caption style. Also recorded for the list of figures/tables. |
| [`DocxWriter.inlines`](#pyreport-export-docx-writer-docxwriter-inlines) | Inline nodes as runs: text with marks, line breaks, inline math, images, fields, citations, cross-references, links. |
| [`DocxWriter.hyperlink`](#pyreport-export-docx-writer-docxwriter-hyperlink) | A hyperlink around runs: to a bookmark (#name) or an external URL (a relationship), in the Hyperlink style. |
| [`DocxWriter.field_text`](#pyreport-export-docx-writer-docxwriter-field-text) | The value of a field node from the last run, formatted; an error (and {=expr} in the text) if it has no value. |
| [`DocxWriter.citation_text`](#pyreport-export-docx-writer-docxwriter-citation-text) | A citation as text: [1], [2, p. 4], several joined; in-text citations put the author before the number. Errors for keys not in the reference list. |
| [`DocxWriter.cross_ref`](#pyreport-export-docx-writer-docxwriter-cross-ref) | A cross-reference as a REF field to the label's bookmark ("Figure 1", or only the number, or a page reference); an error and the literal @label if the label doesn't exist. |
| [`DocxWriter._resolve_refs`](#pyreport-export-docx-writer-docxwriter-resolve-refs) | Second pass over the written body: replace each reference placeholder run with its REF field (to the caption's bookmark, or the number-only bookmark for @x[number], PAGEREF for page references; headings use the template's numbering or the text), now that every bookmark exists. |
| [`DocxWriter.picture_runs`](#pyreport-export-docx-writer-docxwriter-picture-runs) | A picture as a run with an inline drawing: from a bundle asset (with its annotations drawn on and its crop applied) or from *data*; *width* ("70%") scales it to the text width. An error and "[missing picture]" if the asset is missing. |
| [`DocxWriter._num_id`](#pyreport-export-docx-writer-docxwriter-num-id) | A numbering instance for bullet or numbered lists (an abstractNum created once per kind in numbering.xml); numbered lists restarting at *start* get their own instance. |
| [`DocxWriter.blocks`](#pyreport-export-docx-writer-docxwriter-blocks) | Write a list of block nodes (see block). |
| [`DocxWriter.block`](#pyreport-export-docx-writer-docxwriter-block) | One block node as WordprocessingML elements: paragraph (body or list style), heading (numbered by the template, or with an appendix prefix), lists, blockquote, code block, math block, figure, grid, table, measurement table, sheet figure, bibliography, toc/lists, page break, horizontal rule, appendices marker, other directives (their content, or nothing). |
| [`DocxWriter.table`](#pyreport-export-docx-writer-docxwriter-table) | A table node as a Word table in the profile's table style (header row repeated on each page, column alignment, inline content in cells). |
| [`DocxWriter.sheet_figure`](#pyreport-export-docx-writer-docxwriter-sheet-figure) | A sheet figure (an Excel/PySheet range or chart) with its caption (out of scope). |
| [`DocxWriter.sheet_body`](#pyreport-export-docx-writer-docxwriter-sheet-body) | The table or picture of a sheet figure, read from the bundled workbook (out of scope). |
| [`DocxWriter.sheet_table`](#pyreport-export-docx-writer-docxwriter-sheet-table) | A range as a native Word table: values as shown, fonts, fills, alignment, borders, merges, widths. |
| [`DocxWriter.measurement_results`](#pyreport-export-docx-writer-docxwriter-measurement-results) | PASS / FAIL in the result column (shaded), then the summary and the sign-off. |
| [`DocxWriter.grid`](#pyreport-export-docx-writer-docxwriter-grid) | A picture grid as a borderless table: *cols* pictures per row, each with its (a), (b) ... sub-caption. |
| [`DocxWriter.math_block`](#pyreport-export-docx-writer-docxwriter-math-block) | A display equation as a Word equation (OMML), numbered in a right tab with its caption label if it has one; a picture or the LaTeX text if it can't be converted. |
| [`DocxWriter.code_block`](#pyreport-export-docx-writer-docxwriter-code-block) | A code block: the code lines in the code style and/or its stored outputs (pictures, tables, text), as *show* says (default: listings show code, others the profile's code_default), with its caption. |
| [`DocxWriter.outputs`](#pyreport-export-docx-writer-docxwriter-outputs) | A code cell's stored outputs: text lines in the code style (stderr skipped), pictures, DataFrame tables as Word tables, LaTeX as equations; errors are reported, not exported. |
| [`DocxWriter.bibliography`](#pyreport-export-docx-writer-docxwriter-bibliography) | The reference list: the profile's heading (as a level-1 heading) and one "[n] text" paragraph per cited reference, in the Bibliography style; errors for keys not in the list. |
| [`DocxWriter._csl_entries`](#pyreport-export-docx-writer-docxwriter-csl-entries) | Bibliography texts from a CSL style, when the profile names one (citeproc-py). |
| [`DocxWriter._all_parts`](#pyreport-export-docx-writer-docxwriter-all-parts) | The document body and each distinct header and footer element. |
| [`DocxWriter._controls`](#pyreport-export-docx-writer-docxwriter-controls) | Content controls (in body, headers and footers) with the given tag or title. |
| [`DocxWriter._set_control_text`](#pyreport-export-docx-writer-docxwriter-set-control-text) | Set a content control's text, keeping its formatting (and removing a "placeholder" style): one run inline, one paragraph per line in block controls. |
| [`DocxWriter._control_to_list`](#pyreport-export-docx-writer-docxwriter-control-to-list) | A content control where a list belongs (a profile field named "toc" ...): a TOC field in a paragraph of its own, filled by _refresh_fields. |
| [`DocxWriter._field_paragraph`](#pyreport-export-docx-writer-docxwriter-field-paragraph) | A new paragraph holding one complex field (instruction and cached text). |
| [`DocxWriter._field_paragraph.run`](#pyreport-export-docx-writer-docxwriter-field-paragraph-run) | Append a run holding *kids* to the paragraph. |
| [`DocxWriter.fill_fields`](#pyreport-export-docx-writer-docxwriter-fill-fields) | Fill the profile's fields from the front matter: content controls get the text, document properties are set. An empty required field is an error, an empty optional one a warning and its place is cleared. Fields named like a list (toc ... from old profiles) become the contents instead. |
| [`DocxWriter._set_property`](#pyreport-export-docx-writer-docxwriter-set-property) | Set a core property (title, author, subject ...) or a custom one. |
| [`DocxWriter._set_custom_property`](#pyreport-export-docx-writer-docxwriter-set-custom-property) | Set (or create) a custom document property (docProps/custom.xml, created if the template has none) as text. |
| [`DocxWriter.fill_revision_table`](#pyreport-export-docx-writer-docxwriter-fill-revision-table) | Fill the profile's revision table from revisions: (a list of {rev, date, text, author ...}): the template row is copied once per entry, cells in the profile's column order. |
| [`DocxWriter._insert_body`](#pyreport-export-docx-writer-docxwriter-insert-body) | Put the written body where the profile says: in place of the block content control (tag/title), after the bookmark's paragraph, or at the end of the document (with a warning if the place wasn't found). |
| [`DocxWriter.list_block`](#pyreport-export-docx-writer-docxwriter-list-block) | A title (not numbered, not in the contents) and a placeholder the real TOC field replaces in build(). |
| [`DocxWriter._has_style`](#pyreport-export-docx-writer-docxwriter-has-style) | True if the template has a style with this name. |
| [`DocxWriter._resolve_lists`](#pyreport-export-docx-writer-docxwriter-resolve-lists) | Placeholders -> TOC fields; their shown result is the current entries (Word updates them, with pages). |
| [`DocxWriter._list_paragraphs`](#pyreport-export-docx-writer-docxwriter-list-paragraphs) | The paragraphs of a TOC field whose shown result is the current entries. |
| [`DocxWriter._refresh_fields`](#pyreport-export-docx-writer-docxwriter-refresh-fields) | Fields already in the template: TOC fields get the current entries, DOCPROPERTY fields their values. |
| [`DocxWriter._toc_entry`](#pyreport-export-docx-writer-docxwriter-toc-entry) | A contents line as Word will write it: "2.1  Title", "Appendix A  Raw data". |
| [`DocxWriter.field_part`](#pyreport-export-docx-writer-docxwriter-field-part) | A run with one field character (begin, separate or end). |
| [`DocxWriter.instr_run`](#pyreport-export-docx-writer-docxwriter-instr-run) | A run with a field instruction. |
| [`DocxWriter._update_fields_on_open`](#pyreport-export-docx-writer-docxwriter-update-fields-on-open) | Set updateFields in settings.xml so Word offers to update fields (page numbers in the contents) when the document is opened. |
| [`DocxWriter.build`](#pyreport-export-docx-writer-docxwriter-build) | Write the whole document: fields and revision table, the body blocks, references and lists resolved, the body inserted, the template's own fields refreshed; returns the python-docx document. |
| [`export_docx`](#pyreport-export-docx-writer-export-docx) | Write *bundle* as DOCX to *path* through *profile*'s template; returns the export log. |

<a id="pyreport-export-docx-writer-w"></a>

#### `w`

```python
w(tag: str) -> str
```

The Clark name of a w: tag, for lxml.

*Called from:* [`nbreport.wordtemplate.el`](#nbreport-wordtemplate-el), [`nbreport.wordtemplate._simple`](#nbreport-wordtemplate-simple), [`nbreport.wordtemplate._run_text`](#nbreport-wordtemplate-run-text), [`nbreport.wordtemplate._set_run_text`](#nbreport-wordtemplate-set-run-text), [`nbreport.wordtemplate._segments`](#nbreport-wordtemplate-segments), [`nbreport.wordtemplate._para_text`](#nbreport-wordtemplate-para-text), [`nbreport.wordtemplate._wrap_placeholder`](#nbreport-wordtemplate-wrap-placeholder), [`nbreport.wordtemplate._revision_table`](#nbreport-wordtemplate-revision-table), [`nbreport.wordtemplate._isolate`](#nbreport-wordtemplate-isolate), [`nbreport.wordtemplate._blank`](#nbreport-wordtemplate-blank), [`nbreport.wordtemplate._list_fields`](#nbreport-wordtemplate-list-fields), [`nbreport.wordtemplate._properties`](#nbreport-wordtemplate-properties), [`nbreport.wordtemplate._body_place`](#nbreport-wordtemplate-body-place), [`nbreport.wordtemplate.convert_template`](#nbreport-wordtemplate-convert-template), [`DocxWriter._style_numpr`](#pyreport-export-docx-writer-docxwriter-style-numpr), [`DocxWriter._abstract_of`](#pyreport-export-docx-writer-docxwriter-abstract-of), [`DocxWriter._heading_ilvl`](#pyreport-export-docx-writer-docxwriter-heading-ilvl), [`DocxWriter.appendix_num_id`](#pyreport-export-docx-writer-docxwriter-appendix-num-id), [`DocxWriter.hyperlink`](#pyreport-export-docx-writer-docxwriter-hyperlink), [`DocxWriter._resolve_refs`](#pyreport-export-docx-writer-docxwriter-resolve-refs), [`DocxWriter._num_id`](#pyreport-export-docx-writer-docxwriter-num-id), [`DocxWriter.block`](#pyreport-export-docx-writer-docxwriter-block), [`DocxWriter.table`](#pyreport-export-docx-writer-docxwriter-table), [`DocxWriter.measurement_results`](#pyreport-export-docx-writer-docxwriter-measurement-results), [`DocxWriter._controls`](#pyreport-export-docx-writer-docxwriter-controls), [`DocxWriter._set_control_text`](#pyreport-export-docx-writer-docxwriter-set-control-text), [`DocxWriter._control_to_list`](#pyreport-export-docx-writer-docxwriter-control-to-list), [`DocxWriter.fill_revision_table`](#pyreport-export-docx-writer-docxwriter-fill-revision-table), [`DocxWriter._insert_body`](#pyreport-export-docx-writer-docxwriter-insert-body), [`DocxWriter._resolve_lists`](#pyreport-export-docx-writer-docxwriter-resolve-lists), [`DocxWriter._refresh_fields`](#pyreport-export-docx-writer-docxwriter-refresh-fields), [`DocxWriter._update_fields_on_open`](#pyreport-export-docx-writer-docxwriter-update-fields-on-open)

<sub>line 48</sub>

<a id="pyreport-export-docx-writer-el"></a>

#### `el`

```python
el(tag: str, *children, **attrs) -> etree._Element
```

``el("p")`` -> <w:p>; attributes become w: attributes.

*Called from:* [`nbreport.wordtemplate._set_run_text`](#nbreport-wordtemplate-set-run-text), [`nbreport.wordtemplate._new_sdt`](#nbreport-wordtemplate-new-sdt), [`nbreport.wordtemplate._revision_table`](#nbreport-wordtemplate-revision-table), [`nbreport.wordtemplate._isolate`](#nbreport-wordtemplate-isolate), [`nbreport.wordtemplate._list_fields`](#nbreport-wordtemplate-list-fields), [`nbreport.wordtemplate._body_place`](#nbreport-wordtemplate-body-place), [`DocxWriter.appendix_num_id`](#pyreport-export-docx-writer-docxwriter-appendix-num-id), [`DocxWriter.para`](#pyreport-export-docx-writer-docxwriter-para), [`DocxWriter.run`](#pyreport-export-docx-writer-docxwriter-run), [`DocxWriter.field_runs`](#pyreport-export-docx-writer-docxwriter-field-runs), [`DocxWriter.field_runs.r`](#pyreport-export-docx-writer-docxwriter-field-runs-r), [`DocxWriter.wrap_bookmark`](#pyreport-export-docx-writer-docxwriter-wrap-bookmark), [`DocxWriter.inlines`](#pyreport-export-docx-writer-docxwriter-inlines), [`DocxWriter.hyperlink`](#pyreport-export-docx-writer-docxwriter-hyperlink), [`DocxWriter.cross_ref`](#pyreport-export-docx-writer-docxwriter-cross-ref), [`DocxWriter.picture_runs`](#pyreport-export-docx-writer-docxwriter-picture-runs), [`DocxWriter._num_id`](#pyreport-export-docx-writer-docxwriter-num-id), [`DocxWriter.block`](#pyreport-export-docx-writer-docxwriter-block), [`DocxWriter.table`](#pyreport-export-docx-writer-docxwriter-table), [`DocxWriter.sheet_table`](#pyreport-export-docx-writer-docxwriter-sheet-table), [`DocxWriter.measurement_results`](#pyreport-export-docx-writer-docxwriter-measurement-results), [`DocxWriter.grid`](#pyreport-export-docx-writer-docxwriter-grid), [`DocxWriter.math_block`](#pyreport-export-docx-writer-docxwriter-math-block), [`DocxWriter.outputs`](#pyreport-export-docx-writer-docxwriter-outputs), [`DocxWriter.bibliography`](#pyreport-export-docx-writer-docxwriter-bibliography), [`DocxWriter._set_control_text`](#pyreport-export-docx-writer-docxwriter-set-control-text), [`DocxWriter._field_paragraph`](#pyreport-export-docx-writer-docxwriter-field-paragraph), [`DocxWriter._field_paragraph.run`](#pyreport-export-docx-writer-docxwriter-field-paragraph-run), [`DocxWriter.fill_revision_table`](#pyreport-export-docx-writer-docxwriter-fill-revision-table), [`DocxWriter.list_block`](#pyreport-export-docx-writer-docxwriter-list-block), [`DocxWriter._list_paragraphs`](#pyreport-export-docx-writer-docxwriter-list-paragraphs), [`DocxWriter.field_part`](#pyreport-export-docx-writer-docxwriter-field-part), [`DocxWriter.instr_run`](#pyreport-export-docx-writer-docxwriter-instr-run), [`DocxWriter._update_fields_on_open`](#pyreport-export-docx-writer-docxwriter-update-fields-on-open), [`DocxWriter.build`](#pyreport-export-docx-writer-docxwriter-build)

<sub>line 53</sub>

<a id="pyreport-export-docx-writer-width-emu"></a>

#### `width_emu`

```python
width_emu(width: str, text_width: int) -> Optional[int]
```

A picture width ("70%", "1cm", "25mm", "2in", "72pt", "300px") in EMU; None if it isn't one.

*Called from:* [`DocxWriter.picture_runs`](#pyreport-export-docx-writer-docxwriter-picture-runs)

<sub>line 68</sub>

<a id="pyreport-export-docx-writer-exportlog"></a>

#### `ExportLog`

```python
class ExportLog
```

The messages of one export: (level, message) with level info, warning or error.

Errors mean the document is wrong (a reference to no label, a citation not in the list, a required field
empty, a picture missing); the document is still written, with the problem visible in it (e.g. "@fig:x"),
and nbreport prints the messages.

<sub>line 81</sub>

<a id="pyreport-export-docx-writer-exportlog-info"></a>

#### `ExportLog.info`

```python
info(self, msg: str) -> None
```

Record an info message.

*Called from:* [`DocxWriter._create_code_style`](#pyreport-export-docx-writer-docxwriter-create-code-style), [`DocxWriter._create_bibliography_style`](#pyreport-export-docx-writer-docxwriter-create-bibliography-style), [`DocxWriter.sheet_body`](#pyreport-export-docx-writer-docxwriter-sheet-body), [`DocxWriter.fill_fields`](#pyreport-export-docx-writer-docxwriter-fill-fields)

<sub>line 90</sub>

<a id="pyreport-export-docx-writer-exportlog-warn"></a>

#### `ExportLog.warn`

```python
warn(self, msg: str) -> None
```

Record a warning (each text once).

*Called from:* [`nbreport.figures.read_range`](#nbreport-figures-read-range), [`DocxWriter.style_id`](#pyreport-export-docx-writer-docxwriter-style-id), [`DocxWriter.heading_style`](#pyreport-export-docx-writer-docxwriter-heading-style), [`DocxWriter.inlines`](#pyreport-export-docx-writer-docxwriter-inlines), [`DocxWriter.field_text`](#pyreport-export-docx-writer-docxwriter-field-text), [`DocxWriter._resolve_refs`](#pyreport-export-docx-writer-docxwriter-resolve-refs), [`DocxWriter.picture_runs`](#pyreport-export-docx-writer-docxwriter-picture-runs), [`DocxWriter.block`](#pyreport-export-docx-writer-docxwriter-block), [`DocxWriter.sheet_body`](#pyreport-export-docx-writer-docxwriter-sheet-body), [`DocxWriter.measurement_results`](#pyreport-export-docx-writer-docxwriter-measurement-results), [`DocxWriter.math_block`](#pyreport-export-docx-writer-docxwriter-math-block), [`DocxWriter.code_block`](#pyreport-export-docx-writer-docxwriter-code-block), [`DocxWriter.outputs`](#pyreport-export-docx-writer-docxwriter-outputs), [`DocxWriter.bibliography`](#pyreport-export-docx-writer-docxwriter-bibliography), [`DocxWriter._csl_entries`](#pyreport-export-docx-writer-docxwriter-csl-entries), [`DocxWriter.fill_fields`](#pyreport-export-docx-writer-docxwriter-fill-fields), [`DocxWriter.fill_revision_table`](#pyreport-export-docx-writer-docxwriter-fill-revision-table), [`DocxWriter._insert_body`](#pyreport-export-docx-writer-docxwriter-insert-body)

<sub>line 94</sub>

<a id="pyreport-export-docx-writer-exportlog-error"></a>

#### `ExportLog.error`

```python
error(self, msg: str) -> None
```

Record an error (each text once).

*Called from:* [`DocxWriter.field_text`](#pyreport-export-docx-writer-docxwriter-field-text), [`DocxWriter.citation_text`](#pyreport-export-docx-writer-docxwriter-citation-text), [`DocxWriter.cross_ref`](#pyreport-export-docx-writer-docxwriter-cross-ref), [`DocxWriter.picture_runs`](#pyreport-export-docx-writer-docxwriter-picture-runs), [`DocxWriter.sheet_body`](#pyreport-export-docx-writer-docxwriter-sheet-body), [`DocxWriter.outputs`](#pyreport-export-docx-writer-docxwriter-outputs), [`DocxWriter.bibliography`](#pyreport-export-docx-writer-docxwriter-bibliography), [`DocxWriter.fill_fields`](#pyreport-export-docx-writer-docxwriter-fill-fields)

<sub>line 99</sub>

<a id="pyreport-export-docx-writer-exportlog-errors"></a>

#### `ExportLog.errors`

```python
errors(self) -> List[str]
```

The error messages.

<sub>line 105</sub>

<a id="pyreport-export-docx-writer-exportlog-warnings"></a>

#### `ExportLog.warnings`

```python
warnings(self) -> List[str]
```

The warning messages.

<sub>line 110</sub>

<a id="pyreport-export-docx-writer-exportlog-text"></a>

#### `ExportLog.text`

```python
text(self) -> str
```

All messages as "LEVEL: message" lines.

*Called from:* [`nbreport.convert.html_paragraphs`](#nbreport-convert-html-paragraphs), [`nbreport.convert.html_paragraphs.add`](#nbreport-convert-html-paragraphs-add), [`nbreport.tour._draw_pictures`](#nbreport-tour-draw-pictures), [`nbreport.testsuite._png`](#nbreport-testsuite-png), [`pyreport.model.markdown_in._Converter.block`](#pyreport-model-markdown-in-converter-block), [`pyreport.model.markdown_in._Converter.code`](#pyreport-model-markdown-in-converter-code), [`pyreport.model.markdown_in._Converter.inlines`](#pyreport-model-markdown-in-converter-inlines), [`pyreport.model.markdown_in.caption_inlines`](#pyreport-model-markdown-in-caption-inlines), [`pyreport.model.markdown_out._Inline.node`](#pyreport-model-markdown-out-inline-node), [`pyreport.model.measure.new_table`](#pyreport-model-measure-new-table), [`DocxWriter.outputs`](#pyreport-export-docx-writer-docxwriter-outputs), [`pyreport.persistence.bundle._load`](#pyreport-persistence-bundle-load)

<sub>line 114</sub>

<a id="pyreport-export-docx-writer-exporterror"></a>

#### `ExportError`

```python
class ExportError(Exception)
```

The export could not be done at all (template missing or unreadable, file can't be written); *log* holds the
messages so far.

<sub>line 119</sub>

<a id="pyreport-export-docx-writer-exporterror-init"></a>

#### `ExportError.__init__`

```python
__init__(self, message: str, log: Optional[ExportLog]=None)
```

The message and the log.

<sub>line 123</sub>

<a id="pyreport-export-docx-writer-mml2omml"></a>

#### `_mml2omml`

```python
_mml2omml()
```

The XSLT that turns MathML into Word equations (Office's MML2OMML.XSL, or PYREPORT_MML2OMML), loaded once;
None if there is none (equations are then written as text).

*Called from:* [`omml`](#pyreport-export-docx-writer-omml)

<sub>line 134</sub>

<a id="pyreport-export-docx-writer-omml"></a>

#### `omml`

```python
omml(latex: str, display: bool) -> Optional[etree._Element]
```

LaTeX -> Office Math (m:oMath), or None if it cannot be converted.

*Called from:* [`DocxWriter.inlines`](#pyreport-export-docx-writer-docxwriter-inlines), [`DocxWriter.math_block`](#pyreport-export-docx-writer-docxwriter-math-block), [`DocxWriter.outputs`](#pyreport-export-docx-writer-docxwriter-outputs)

<sub>line 145</sub>

<a id="pyreport-export-docx-writer-fences"></a>

#### `_fences`

```python
_fences(root) -> None
```

\left( ... \right) arrives as an mrow between stretchy fence operators, and the brackets of a matrix
(pmatrix, bmatrix …) as plain <mo> next to the <mtable>; Office's MML2OMML only makes growing brackets
(m:d) from <mfenced>, so both are rewritten.

*Called from:* [`omml`](#pyreport-export-docx-writer-omml)

<sub>line 174</sub>

<a id="pyreport-export-docx-writer-spaces"></a>

#### `_spaces`

```python
_spaces(root) -> None
```

\quad, \, … arrive as <mspace width="1em"/>, which Office's MML2OMML drops ("Ωif"): they become
<mtext> with the Unicode space of about that width.

*Called from:* [`omml`](#pyreport-export-docx-writer-omml)

<sub>line 214</sub>

<a id="pyreport-export-docx-writer-nary-operands"></a>

#### `_nary_operands`

```python
_nary_operands(omath) -> None
```

Office's MML2OMML turns \sum_{i=1}^{N} and \int_0^1 into an n-ary operator with an empty operand box
and leaves the summand / integrand after it. Move what follows the operator into its box, up to the next
relation (= < > …) or the end of the group.

*Called from:* [`omml`](#pyreport-export-docx-writer-omml)

<sub>line 232</sub>

<a id="pyreport-export-docx-writer-nary-operands-empty"></a>

#### `_nary_operands.empty`

```python
empty(e) -> bool
```

True if the operand box *e* holds nothing but empty runs and properties.

*Called from:* [`_nary_operands`](#pyreport-export-docx-writer-nary-operands)

<sub>line 236</sub>

<a id="pyreport-export-docx-writer-nary-operands-relation"></a>

#### `_nary_operands.relation`

```python
relation(e) -> bool
```

True if *e* is a run with a relation (= < > …) or a comma: the operand ends before it.

*Called from:* [`_nary_operands`](#pyreport-export-docx-writer-nary-operands)

<sub>line 241</sub>

<a id="pyreport-export-docx-writer-math-png"></a>

#### `math_png`

```python
math_png(latex: str) -> Optional[bytes]
```

Fallback: the formula as a picture (Matplotlib MathText).

*Called from:* [`DocxWriter.math_block`](#pyreport-export-docx-writer-docxwriter-math-block)

<sub>line 262</sub>

<a id="pyreport-export-docx-writer-docxwriter"></a>

#### `DocxWriter`

```python
class DocxWriter
```

Writes one bundle into a copy of the profile's Word template: numbers everything with structure(), turns
each block into WordprocessingML (paragraphs, tables, pictures, equations, captions with SEQ fields, REF
fields for references), puts the body at the profile's body place, fills fields, document properties and the
revision table, resolves the contents/lists and the template's own fields. export_docx() drives it.

<sub>line 279</sub>

<a id="pyreport-export-docx-writer-docxwriter-init"></a>

#### `DocxWriter.__init__`

```python
__init__(self, bundle, profile: Profile, log: Optional[ExportLog]=None)
```

Open the template (a .dotx is read as .docx), keep the bundle, profile and log, and number the
document (structure() with the profile's caption formats and chapter numbering). ExportError if the
template is missing or unreadable.

*Called from:* [`ExportError.__init__`](#pyreport-export-docx-writer-exporterror-init)

<sub>line 285</sub>

<a id="pyreport-export-docx-writer-docxwriter-init-field-value"></a>

#### `DocxWriter.__init__.field_value`

```python
field_value(n)
```

The cached value of a field node ({=expr}) from the last run, or None.

*Called from:* [`pyreport.model.measure._cell_text`](#pyreport-model-measure-cell-text)

<sub>line 308</sub>

<a id="pyreport-export-docx-writer-docxwriter-style-id"></a>

#### `DocxWriter.style_id`

```python
style_id(self, role_or_name: str, fallback: Optional[str]='Normal') -> Optional[str]
```

The style id for a role in the profile ("body", "caption", "code", "table" ...) or a style name; a
missing code or bibliography style is created, other missing styles are warned about once and *fallback* is used.

*Called from:* [`DocxWriter.caption_para`](#pyreport-export-docx-writer-docxwriter-caption-para), [`DocxWriter.block`](#pyreport-export-docx-writer-docxwriter-block), [`DocxWriter.table`](#pyreport-export-docx-writer-docxwriter-table), [`DocxWriter.sheet_table`](#pyreport-export-docx-writer-docxwriter-sheet-table), [`DocxWriter.measurement_results`](#pyreport-export-docx-writer-docxwriter-measurement-results), [`DocxWriter.grid`](#pyreport-export-docx-writer-docxwriter-grid), [`DocxWriter.code_block`](#pyreport-export-docx-writer-docxwriter-code-block), [`DocxWriter.outputs`](#pyreport-export-docx-writer-docxwriter-outputs), [`DocxWriter.bibliography`](#pyreport-export-docx-writer-docxwriter-bibliography), [`DocxWriter.list_block`](#pyreport-export-docx-writer-docxwriter-list-block), [`DocxWriter._list_paragraphs`](#pyreport-export-docx-writer-docxwriter-list-paragraphs)

<sub>line 334</sub>

<a id="pyreport-export-docx-writer-docxwriter-heading-style"></a>

#### `DocxWriter.heading_style`

```python
heading_style(self, level: int) -> Optional[str]
```

The style id for a heading level (the profile's heading styles, else "Heading N"); warns once if the
template has no such style.

*Called from:* [`DocxWriter._heading_numbered`](#pyreport-export-docx-writer-docxwriter-heading-numbered), [`DocxWriter._heading_ilvl`](#pyreport-export-docx-writer-docxwriter-heading-ilvl), [`DocxWriter.appendix_num_id`](#pyreport-export-docx-writer-docxwriter-appendix-num-id), [`DocxWriter.block`](#pyreport-export-docx-writer-docxwriter-block), [`DocxWriter.bibliography`](#pyreport-export-docx-writer-docxwriter-bibliography)

<sub>line 359</sub>

<a id="pyreport-export-docx-writer-docxwriter-create-code-style"></a>

#### `DocxWriter._create_code_style`

```python
_create_code_style(self, name: str) -> str
```

Add a paragraph style for code (Consolas 9 pt, no spacing) when the template has none.

*Called from:* [`DocxWriter.style_id`](#pyreport-export-docx-writer-docxwriter-style-id)

<sub>line 373</sub>

<a id="pyreport-export-docx-writer-docxwriter-create-bibliography-style"></a>

#### `DocxWriter._create_bibliography_style`

```python
_create_bibliography_style(self, name: str) -> str
```

Add a paragraph style for the reference list (based on the body text, hanging indent) when the template
has none; Word's own "Bibliography" style is only in a document once it has been used there.

*Called from:* [`DocxWriter.style_id`](#pyreport-export-docx-writer-docxwriter-style-id)

<sub>line 387</sub>

<a id="pyreport-export-docx-writer-docxwriter-heading-numbered"></a>

#### `DocxWriter._heading_numbered`

```python
_heading_numbered(self) -> bool
```

Do the template's heading styles carry numbering (needed for "Section 2.1" references)?

*Called from:* [`DocxWriter._resolve_refs`](#pyreport-export-docx-writer-docxwriter-resolve-refs), [`DocxWriter.block`](#pyreport-export-docx-writer-docxwriter-block), [`DocxWriter._toc_entry`](#pyreport-export-docx-writer-docxwriter-toc-entry)

<sub>line 404</sub>

<a id="pyreport-export-docx-writer-docxwriter-style-numpr"></a>

#### `DocxWriter._style_numpr`

```python
_style_numpr(self, sid: Optional[str])
```

The numPr of a paragraph style (or of a style it is based on).

*Called from:* [`DocxWriter._heading_numbered`](#pyreport-export-docx-writer-docxwriter-heading-numbered), [`DocxWriter._abstract_of`](#pyreport-export-docx-writer-docxwriter-abstract-of), [`DocxWriter._heading_ilvl`](#pyreport-export-docx-writer-docxwriter-heading-ilvl), [`DocxWriter.appendix_num_id`](#pyreport-export-docx-writer-docxwriter-appendix-num-id)

<sub>line 410</sub>

<a id="pyreport-export-docx-writer-docxwriter-abstract-of"></a>

#### `DocxWriter._abstract_of`

```python
_abstract_of(self, numpr)
```

The w:abstractNum a numbering property refers to (following a style link), from numbering.xml; used
to copy the heading numbering for appendices.

*Called from:* [`DocxWriter.appendix_num_id`](#pyreport-export-docx-writer-docxwriter-appendix-num-id)

<sub>line 426</sub>

<a id="pyreport-export-docx-writer-docxwriter-heading-ilvl"></a>

#### `DocxWriter._heading_ilvl`

```python
_heading_ilvl(self, level: int) -> int
```

The list level the template's heading style uses for a heading level.

*Called from:* [`DocxWriter.block`](#pyreport-export-docx-writer-docxwriter-block)

<sub>line 447</sub>

<a id="pyreport-export-docx-writer-docxwriter-appendix-num-id"></a>

#### `DocxWriter.appendix_num_id`

```python
appendix_num_id(self) -> int
```

A copy of the headings' numbering whose first level is "Appendix A", "Appendix B" …

*Called from:* [`DocxWriter.block`](#pyreport-export-docx-writer-docxwriter-block)

<sub>line 453</sub>

<a id="pyreport-export-docx-writer-docxwriter-chapter-text"></a>

#### `DocxWriter.chapter_text`

```python
chapter_text(self) -> str
```

The current chapter as text: "3", or the letter in the appendices.

*Called from:* [`DocxWriter.numbered_label`](#pyreport-export-docx-writer-docxwriter-numbered-label), [`DocxWriter.next_caption`](#pyreport-export-docx-writer-docxwriter-next-caption), [`DocxWriter.block`](#pyreport-export-docx-writer-docxwriter-block)

<sub>line 511</sub>

<a id="pyreport-export-docx-writer-docxwriter-para"></a>

#### `DocxWriter.para`

```python
para(self, style: Optional[str]=None, children=(), jc: Optional[str]=None, keep_next=False, extra_ppr=()) -> etree._Element
```

A new paragraph with a style, children, alignment, keep-with-next and extra paragraph properties.

*Called from:* [`DocxWriter.caption_para`](#pyreport-export-docx-writer-docxwriter-caption-para), [`DocxWriter.block`](#pyreport-export-docx-writer-docxwriter-block), [`DocxWriter.table`](#pyreport-export-docx-writer-docxwriter-table), [`DocxWriter.sheet_body`](#pyreport-export-docx-writer-docxwriter-sheet-body), [`DocxWriter.sheet_table`](#pyreport-export-docx-writer-docxwriter-sheet-table), [`DocxWriter.measurement_results`](#pyreport-export-docx-writer-docxwriter-measurement-results), [`DocxWriter.grid`](#pyreport-export-docx-writer-docxwriter-grid), [`DocxWriter.math_block`](#pyreport-export-docx-writer-docxwriter-math-block), [`DocxWriter.code_block`](#pyreport-export-docx-writer-docxwriter-code-block), [`DocxWriter.outputs`](#pyreport-export-docx-writer-docxwriter-outputs), [`DocxWriter.bibliography`](#pyreport-export-docx-writer-docxwriter-bibliography), [`DocxWriter.list_block`](#pyreport-export-docx-writer-docxwriter-list-block), [`DocxWriter._list_paragraphs`](#pyreport-export-docx-writer-docxwriter-list-paragraphs)

<sub>line 516</sub>

<a id="pyreport-export-docx-writer-docxwriter-run"></a>

#### `DocxWriter.run`

```python
run(text: str, marks=(), style: Optional[str]=None) -> etree._Element
```

A run with *text* and the formatting of its marks (code font, bold, italic, strike, highlight,
underline, sub/superscript) and a character style.

*Called from:* [`nbreport.wordtemplate._list_fields`](#nbreport-wordtemplate-list-fields), [`nbreport.vsix.install`](#nbreport-vsix-install), [`DocxWriter.numbered_label`](#pyreport-export-docx-writer-docxwriter-numbered-label), [`DocxWriter.caption_para`](#pyreport-export-docx-writer-docxwriter-caption-para), [`DocxWriter.inlines`](#pyreport-export-docx-writer-docxwriter-inlines), [`DocxWriter.cross_ref`](#pyreport-export-docx-writer-docxwriter-cross-ref), [`DocxWriter._resolve_refs`](#pyreport-export-docx-writer-docxwriter-resolve-refs), [`DocxWriter.picture_runs`](#pyreport-export-docx-writer-docxwriter-picture-runs), [`DocxWriter.block`](#pyreport-export-docx-writer-docxwriter-block), [`DocxWriter.sheet_body`](#pyreport-export-docx-writer-docxwriter-sheet-body), [`DocxWriter.sheet_table`](#pyreport-export-docx-writer-docxwriter-sheet-table), [`DocxWriter.measurement_results`](#pyreport-export-docx-writer-docxwriter-measurement-results), [`DocxWriter.grid`](#pyreport-export-docx-writer-docxwriter-grid), [`DocxWriter.math_block`](#pyreport-export-docx-writer-docxwriter-math-block), [`DocxWriter.code_block`](#pyreport-export-docx-writer-docxwriter-code-block), [`DocxWriter.outputs`](#pyreport-export-docx-writer-docxwriter-outputs), [`DocxWriter.bibliography`](#pyreport-export-docx-writer-docxwriter-bibliography), [`DocxWriter._set_control_text`](#pyreport-export-docx-writer-docxwriter-set-control-text), [`DocxWriter._field_paragraph`](#pyreport-export-docx-writer-docxwriter-field-paragraph), [`DocxWriter.fill_revision_table`](#pyreport-export-docx-writer-docxwriter-fill-revision-table), [`DocxWriter.list_block`](#pyreport-export-docx-writer-docxwriter-list-block), [`DocxWriter._list_paragraphs`](#pyreport-export-docx-writer-docxwriter-list-paragraphs), [`pyreport.export.word_pdf.convert_in_helper`](#pyreport-export-word-pdf-convert-in-helper)

<sub>line 536</sub>

<a id="pyreport-export-docx-writer-docxwriter-field-runs"></a>

#### `DocxWriter.field_runs`

```python
field_runs(instr: str, cached: str, rpr: Optional[etree._Element]=None) -> List[etree._Element]
```

The runs of a complex field: begin, instruction, separate, cached result, end (the result shows
until Word updates fields).

*Called from:* [`DocxWriter.numbered_label`](#pyreport-export-docx-writer-docxwriter-numbered-label), [`DocxWriter._resolve_refs`](#pyreport-export-docx-writer-docxwriter-resolve-refs)

<sub>line 572</sub>

<a id="pyreport-export-docx-writer-docxwriter-field-runs-r"></a>

#### `DocxWriter.field_runs.r`

```python
r(*kids)
```

A run holding *kids*, with the given formatting.

*Called from:* [`DocxWriter.field_runs`](#pyreport-export-docx-writer-docxwriter-field-runs)

<sub>line 576</sub>

<a id="pyreport-export-docx-writer-docxwriter-bookmark-name"></a>

#### `DocxWriter.bookmark_name`

```python
bookmark_name(self, label: str, suffix: str='') -> str
```

A unique hidden bookmark name (_Ref + 9 digits from the label), as Word itself names them for
cross-references.

*Called from:* [`DocxWriter.numbered_label`](#pyreport-export-docx-writer-docxwriter-numbered-label), [`DocxWriter.block`](#pyreport-export-docx-writer-docxwriter-block)

<sub>line 594</sub>

<a id="pyreport-export-docx-writer-docxwriter-wrap-bookmark"></a>

#### `DocxWriter.wrap_bookmark`

```python
wrap_bookmark(self, name: str, elements: List[etree._Element]) -> List[etree._Element]
```

Put a bookmark around *elements*.

*Called from:* [`DocxWriter.numbered_label`](#pyreport-export-docx-writer-docxwriter-numbered-label), [`DocxWriter.block`](#pyreport-export-docx-writer-docxwriter-block)

<sub>line 606</sub>

<a id="pyreport-export-docx-writer-docxwriter-numbered-label"></a>

#### `DocxWriter.numbered_label`

```python
numbered_label(self, kind: str, cached_number: str, label: Optional[str]) -> List[etree._Element]
```

Runs for "Figure 3" with SEQ / STYLEREF fields, in bookmarks when the block has a label.

*Called from:* [`DocxWriter.caption_para`](#pyreport-export-docx-writer-docxwriter-caption-para), [`DocxWriter.math_block`](#pyreport-export-docx-writer-docxwriter-math-block)

<sub>line 612</sub>

<a id="pyreport-export-docx-writer-docxwriter-next-caption"></a>

#### `DocxWriter.next_caption`

```python
next_caption(self, node: S.Node) -> Optional[Tuple[str, str]]
```

(kind, cached number) for a captionable block, following struct["ordinal"].

*Called from:* [`DocxWriter.block`](#pyreport-export-docx-writer-docxwriter-block), [`DocxWriter.sheet_figure`](#pyreport-export-docx-writer-docxwriter-sheet-figure), [`DocxWriter.math_block`](#pyreport-export-docx-writer-docxwriter-math-block), [`DocxWriter.code_block`](#pyreport-export-docx-writer-docxwriter-code-block)

<sub>line 646</sub>

<a id="pyreport-export-docx-writer-docxwriter-caption-para"></a>

#### `DocxWriter.caption_para`

```python
caption_para(self, kind: str, number: str, label: Optional[str], content: List[S.Node], keep_next: bool=False) -> etree._Element
```

A caption paragraph: the numbered label ("Figure " + SEQ field, bookmarked for REF fields), ": " and
the caption text, in the caption style. Also recorded for the list of figures/tables.

*Called from:* [`DocxWriter.block`](#pyreport-export-docx-writer-docxwriter-block), [`DocxWriter.sheet_figure`](#pyreport-export-docx-writer-docxwriter-sheet-figure), [`DocxWriter.code_block`](#pyreport-export-docx-writer-docxwriter-code-block)

<sub>line 661</sub>

<a id="pyreport-export-docx-writer-docxwriter-inlines"></a>

#### `DocxWriter.inlines`

```python
inlines(self, nodes: List[S.Node], rstyle: Optional[str]=None) -> List[etree._Element]
```

Inline nodes as runs: text with marks, line breaks, inline math, images, fields, citations,
cross-references, links.

*Called from:* [`pyreport.model.markdown_in._Converter.block`](#pyreport-model-markdown-in-converter-block), [`pyreport.model.markdown_in._Converter.table`](#pyreport-model-markdown-in-converter-table), [`DocxWriter.caption_para`](#pyreport-export-docx-writer-docxwriter-caption-para), [`DocxWriter.block`](#pyreport-export-docx-writer-docxwriter-block), [`DocxWriter.table`](#pyreport-export-docx-writer-docxwriter-table), [`DocxWriter.code_block`](#pyreport-export-docx-writer-docxwriter-code-block), [`DocxWriter.outputs`](#pyreport-export-docx-writer-docxwriter-outputs)

<sub>line 675</sub>

<a id="pyreport-export-docx-writer-docxwriter-hyperlink"></a>

#### `DocxWriter.hyperlink`

```python
hyperlink(self, href: str, runs: List[etree._Element]) -> etree._Element
```

A hyperlink around runs: to a bookmark (#name) or an external URL (a relationship), in the Hyperlink
style.

*Called from:* [`DocxWriter.inlines`](#pyreport-export-docx-writer-docxwriter-inlines)

<sub>line 713</sub>

<a id="pyreport-export-docx-writer-docxwriter-field-text"></a>

#### `DocxWriter.field_text`

```python
field_text(self, n: S.Node) -> str
```

The value of a field node from the last run, formatted; an error (and {=expr} in the text) if it has
no value.

*Called from:* [`DocxWriter.inlines`](#pyreport-export-docx-writer-docxwriter-inlines)

<sub>line 740</sub>

<a id="pyreport-export-docx-writer-docxwriter-citation-text"></a>

#### `DocxWriter.citation_text`

```python
citation_text(self, n: S.Node) -> str
```

A citation as text: [1], [2, p. 4], several joined; in-text citations put the author before the
number. Errors for keys not in the reference list.

*Called from:* [`DocxWriter.inlines`](#pyreport-export-docx-writer-docxwriter-inlines)

<sub>line 759</sub>

<a id="pyreport-export-docx-writer-docxwriter-cross-ref"></a>

#### `DocxWriter.cross_ref`

```python
cross_ref(self, n: S.Node) -> List[etree._Element]
```

A cross-reference as a REF field to the label's bookmark ("Figure 1", or only the number, or a page
reference); an error and the literal @label if the label doesn't exist.

*Called from:* [`DocxWriter.inlines`](#pyreport-export-docx-writer-docxwriter-inlines)

<sub>line 775</sub>

<a id="pyreport-export-docx-writer-docxwriter-resolve-refs"></a>

#### `DocxWriter._resolve_refs`

```python
_resolve_refs(self, root) -> None
```

Second pass over the written body: replace each reference placeholder run with its REF field (to the
caption's bookmark, or the number-only bookmark for @x[number], PAGEREF for page references;
headings use the template's numbering or the text), now that every bookmark exists.

*Called from:* [`DocxWriter.build`](#pyreport-export-docx-writer-docxwriter-build)

<sub>line 791</sub>

<a id="pyreport-export-docx-writer-docxwriter-picture-runs"></a>

#### `DocxWriter.picture_runs`

```python
picture_runs(self, src: str, width: Optional[str], inline: bool=False, data: Optional[bytes]=None, logical_width: Optional[int]=None) -> List[etree._Element]
```

A picture as a run with an inline drawing: from a bundle asset (with its annotations drawn on and
its crop applied) or from *data*; *width* ("70%") scales it to the text width. An error and
"[missing picture]" if the asset is missing.

*Called from:* [`DocxWriter.inlines`](#pyreport-export-docx-writer-docxwriter-inlines), [`DocxWriter.block`](#pyreport-export-docx-writer-docxwriter-block), [`DocxWriter.sheet_body`](#pyreport-export-docx-writer-docxwriter-sheet-body), [`DocxWriter.sheet_table`](#pyreport-export-docx-writer-docxwriter-sheet-table), [`DocxWriter.grid`](#pyreport-export-docx-writer-docxwriter-grid), [`DocxWriter.math_block`](#pyreport-export-docx-writer-docxwriter-math-block), [`DocxWriter.outputs`](#pyreport-export-docx-writer-docxwriter-outputs)

<sub>line 854</sub>

<a id="pyreport-export-docx-writer-docxwriter-num-id"></a>

#### `DocxWriter._num_id`

```python
_num_id(self, kind: str, start: int=1) -> int
```

A numbering instance for bullet or numbered lists (an abstractNum created once per kind in
numbering.xml); numbered lists restarting at *start* get their own instance.

*Called from:* [`DocxWriter.block`](#pyreport-export-docx-writer-docxwriter-block)

<sub>line 904</sub>

<a id="pyreport-export-docx-writer-docxwriter-blocks"></a>

#### `DocxWriter.blocks`

```python
blocks(self, nodes: List[S.Node], depth: int=0, list_ctx=None) -> List[etree._Element]
```

Write a list of block nodes (see block).

*Called from:* [`pyreport.model.markdown_in._Converter.block`](#pyreport-model-markdown-in-converter-block), [`pyreport.model.markdown_in._Converter.list`](#pyreport-model-markdown-in-converter-list), [`pyreport.model.markdown_in._Converter.directive`](#pyreport-model-markdown-in-converter-directive), [`pyreport.model.markdown_in.parse`](#pyreport-model-markdown-in-parse), [`DocxWriter.block`](#pyreport-export-docx-writer-docxwriter-block), [`DocxWriter.build`](#pyreport-export-docx-writer-docxwriter-build)

<sub>line 940</sub>

<a id="pyreport-export-docx-writer-docxwriter-block"></a>

#### `DocxWriter.block`

```python
block(self, n: S.Node, depth: int=0, list_ctx=None) -> List[etree._Element]
```

One block node as WordprocessingML elements: paragraph (body or list style), heading (numbered by
the template, or with an appendix prefix), lists, blockquote, code block, math block, figure, grid,
table, measurement table, sheet figure, bibliography, toc/lists, page break, horizontal rule,
appendices marker, other directives (their content, or nothing).

*Called from:* [`pyreport.model.markdown_in._Converter.blocks`](#pyreport-model-markdown-in-converter-blocks), [`pyreport.model.markdown_out._Blocks.seq`](#pyreport-model-markdown-out-blocks-seq), [`pyreport.model.markdown_out._with_marker`](#pyreport-model-markdown-out-with-marker), [`DocxWriter.blocks`](#pyreport-export-docx-writer-docxwriter-blocks)

<sub>line 947</sub>

<a id="pyreport-export-docx-writer-docxwriter-table"></a>

#### `DocxWriter.table`

```python
table(self, n: S.Node, header: bool=True) -> etree._Element
```

A table node as a Word table in the profile's table style (header row repeated on each page, column
alignment, inline content in cells).

*Called from:* [`nbreport.figures.table`](#nbreport-figures-table), [`pyreport.model.markdown_in._Converter.block`](#pyreport-model-markdown-in-converter-block), [`pyreport.model.markdown_out._Blocks.block`](#pyreport-model-markdown-out-blocks-block), [`DocxWriter.block`](#pyreport-export-docx-writer-docxwriter-block), [`DocxWriter.outputs`](#pyreport-export-docx-writer-docxwriter-outputs)

<sub>line 1095</sub>

<a id="pyreport-export-docx-writer-docxwriter-sheet-figure"></a>

#### `DocxWriter.sheet_figure`

```python
sheet_figure(self, n: S.Node) -> List[etree._Element]
```

A sheet figure (an Excel/PySheet range or chart) with its caption (out of scope).

*Called from:* [`DocxWriter.block`](#pyreport-export-docx-writer-docxwriter-block)

<sub>line 1137</sub>

<a id="pyreport-export-docx-writer-docxwriter-sheet-body"></a>

#### `DocxWriter.sheet_body`

```python
sheet_body(self, a: Dict[str, Any], keep_next: bool=False) -> List[etree._Element]
```

The table or picture of a sheet figure, read from the bundled workbook (out of scope).

*Called from:* [`DocxWriter.sheet_figure`](#pyreport-export-docx-writer-docxwriter-sheet-figure)

<sub>line 1150</sub>

<a id="pyreport-export-docx-writer-docxwriter-sheet-table"></a>

#### `DocxWriter.sheet_table`

```python
sheet_table(self, sheet, region) -> etree._Element
```

A range as a native Word table: values as shown, fonts, fills, alignment, borders, merges, widths.

*Called from:* [`DocxWriter.sheet_body`](#pyreport-export-docx-writer-docxwriter-sheet-body)

<sub>line 1201</sub>

<a id="pyreport-export-docx-writer-docxwriter-measurement-results"></a>

#### `DocxWriter.measurement_results`

```python
measurement_results(self, n: S.Node, table: etree._Element) -> List[etree._Element]
```

PASS / FAIL in the result column (shaded), then the summary and the sign-off.

*Called from:* [`DocxWriter.block`](#pyreport-export-docx-writer-docxwriter-block)

<sub>line 1310</sub>

<a id="pyreport-export-docx-writer-docxwriter-grid"></a>

#### `DocxWriter.grid`

```python
grid(self, a: Dict[str, Any]) -> etree._Element
```

A picture grid as a borderless table: *cols* pictures per row, each with its (a), (b) ...
sub-caption.

*Called from:* [`DocxWriter.block`](#pyreport-export-docx-writer-docxwriter-block)

<sub>line 1351</sub>

<a id="pyreport-export-docx-writer-docxwriter-math-block"></a>

#### `DocxWriter.math_block`

```python
math_block(self, n: S.Node) -> List[etree._Element]
```

A display equation as a Word equation (OMML), numbered in a right tab with its caption label if it
has one; a picture or the LaTeX text if it can't be converted.

*Called from:* [`DocxWriter.block`](#pyreport-export-docx-writer-docxwriter-block)

<sub>line 1378</sub>

<a id="pyreport-export-docx-writer-docxwriter-code-block"></a>

#### `DocxWriter.code_block`

```python
code_block(self, n: S.Node) -> List[etree._Element]
```

A code block: the code lines in the code style and/or its stored outputs (pictures, tables, text),
as *show* says (default: listings show code, others the profile's code_default), with its caption.

*Called from:* [`DocxWriter.block`](#pyreport-export-docx-writer-docxwriter-block)

<sub>line 1403</sub>

<a id="pyreport-export-docx-writer-docxwriter-outputs"></a>

#### `DocxWriter.outputs`

```python
outputs(self, stored, bid: str) -> List[etree._Element]
```

A code cell's stored outputs: text lines in the code style (stderr skipped), pictures, DataFrame
tables as Word tables, LaTeX as equations; errors are reported, not exported.

*Called from:* [`DocxWriter.code_block`](#pyreport-export-docx-writer-docxwriter-code-block)

<sub>line 1441</sub>

<a id="pyreport-export-docx-writer-docxwriter-bibliography"></a>

#### `DocxWriter.bibliography`

```python
bibliography(self) -> List[etree._Element]
```

The reference list: the profile's heading (as a level-1 heading) and one "[n] text" paragraph per
cited reference, in the Bibliography style; errors for keys not in the list.

*Called from:* [`DocxWriter.block`](#pyreport-export-docx-writer-docxwriter-block), [`DocxWriter._csl_entries`](#pyreport-export-docx-writer-docxwriter-csl-entries)

<sub>line 1491</sub>

<a id="pyreport-export-docx-writer-docxwriter-csl-entries"></a>

#### `DocxWriter._csl_entries`

```python
_csl_entries(self) -> Dict[str, str]
```

Bibliography texts from a CSL style, when the profile names one (citeproc-py).

*Called from:* [`DocxWriter.bibliography`](#pyreport-export-docx-writer-docxwriter-bibliography)

<sub>line 1511</sub>

<a id="pyreport-export-docx-writer-docxwriter-all-parts"></a>

#### `DocxWriter._all_parts`

```python
_all_parts(self)
```

The document body and each distinct header and footer element.

*Called from:* [`DocxWriter._controls`](#pyreport-export-docx-writer-docxwriter-controls), [`DocxWriter._refresh_fields`](#pyreport-export-docx-writer-docxwriter-refresh-fields)

<sub>line 1534</sub>

<a id="pyreport-export-docx-writer-docxwriter-controls"></a>

#### `DocxWriter._controls`

```python
_controls(self, tag: Optional[str]=None, title: Optional[str]=None)
```

Content controls (in body, headers and footers) with the given tag or title.

*Called from:* [`DocxWriter.fill_fields`](#pyreport-export-docx-writer-docxwriter-fill-fields), [`DocxWriter.fill_revision_table`](#pyreport-export-docx-writer-docxwriter-fill-revision-table), [`DocxWriter._insert_body`](#pyreport-export-docx-writer-docxwriter-insert-body)

<sub>line 1549</sub>

<a id="pyreport-export-docx-writer-docxwriter-set-control-text"></a>

#### `DocxWriter._set_control_text`

```python
_set_control_text(sdt, text: str) -> None
```

Set a content control's text, keeping its formatting (and removing a "placeholder" style): one run
inline, one paragraph per line in block controls.

*Called from:* [`DocxWriter.fill_fields`](#pyreport-export-docx-writer-docxwriter-fill-fields)

<sub>line 1562</sub>

<a id="pyreport-export-docx-writer-docxwriter-control-to-list"></a>

#### `DocxWriter._control_to_list`

```python
_control_to_list(self, sdt, instr: str) -> bool
```

A content control where a list belongs (a profile field named "toc" ...): a TOC field in a paragraph
of its own, filled by _refresh_fields.

*Called from:* [`DocxWriter.fill_fields`](#pyreport-export-docx-writer-docxwriter-fill-fields)

<sub>line 1601</sub>

<a id="pyreport-export-docx-writer-docxwriter-field-paragraph"></a>

#### `DocxWriter._field_paragraph`

```python
_field_paragraph(instr: str, text: str, rpr=None)
```

A new paragraph holding one complex field (instruction and cached text).

*Called from:* [`DocxWriter._control_to_list`](#pyreport-export-docx-writer-docxwriter-control-to-list)

<sub>line 1633</sub>

<a id="pyreport-export-docx-writer-docxwriter-field-paragraph-run"></a>

#### `DocxWriter._field_paragraph.run`

```python
run(*kids)
```

Append a run holding *kids* to the paragraph.

*Called from:* [`nbreport.wordtemplate._list_fields`](#nbreport-wordtemplate-list-fields), [`nbreport.vsix.install`](#nbreport-vsix-install), [`DocxWriter.numbered_label`](#pyreport-export-docx-writer-docxwriter-numbered-label), [`DocxWriter.caption_para`](#pyreport-export-docx-writer-docxwriter-caption-para), [`DocxWriter.inlines`](#pyreport-export-docx-writer-docxwriter-inlines), [`DocxWriter.cross_ref`](#pyreport-export-docx-writer-docxwriter-cross-ref), [`DocxWriter._resolve_refs`](#pyreport-export-docx-writer-docxwriter-resolve-refs), [`DocxWriter.picture_runs`](#pyreport-export-docx-writer-docxwriter-picture-runs), [`DocxWriter.block`](#pyreport-export-docx-writer-docxwriter-block), [`DocxWriter.sheet_body`](#pyreport-export-docx-writer-docxwriter-sheet-body), [`DocxWriter.sheet_table`](#pyreport-export-docx-writer-docxwriter-sheet-table), [`DocxWriter.measurement_results`](#pyreport-export-docx-writer-docxwriter-measurement-results), [`DocxWriter.grid`](#pyreport-export-docx-writer-docxwriter-grid), [`DocxWriter.math_block`](#pyreport-export-docx-writer-docxwriter-math-block), [`DocxWriter.code_block`](#pyreport-export-docx-writer-docxwriter-code-block), [`DocxWriter.outputs`](#pyreport-export-docx-writer-docxwriter-outputs), [`DocxWriter.bibliography`](#pyreport-export-docx-writer-docxwriter-bibliography), [`DocxWriter._set_control_text`](#pyreport-export-docx-writer-docxwriter-set-control-text), [`DocxWriter._field_paragraph`](#pyreport-export-docx-writer-docxwriter-field-paragraph), [`DocxWriter.fill_revision_table`](#pyreport-export-docx-writer-docxwriter-fill-revision-table), [`DocxWriter.list_block`](#pyreport-export-docx-writer-docxwriter-list-block), [`DocxWriter._list_paragraphs`](#pyreport-export-docx-writer-docxwriter-list-paragraphs), [`pyreport.export.word_pdf.convert_in_helper`](#pyreport-export-word-pdf-convert-in-helper)

<sub>line 1637</sub>

<a id="pyreport-export-docx-writer-docxwriter-fill-fields"></a>

#### `DocxWriter.fill_fields`

```python
fill_fields(self) -> None
```

Fill the profile's fields from the front matter: content controls get the text, document properties
are set. An empty required field is an error, an empty optional one a warning and its place is
cleared. Fields named like a list (toc ... from old profiles) become the contents instead.

*Called from:* [`DocxWriter.build`](#pyreport-export-docx-writer-docxwriter-build)

<sub>line 1658</sub>

<a id="pyreport-export-docx-writer-docxwriter-set-property"></a>

#### `DocxWriter._set_property`

```python
_set_property(self, prop: str, value: str) -> None
```

Set a core property (title, author, subject ...) or a custom one.

*Called from:* [`DocxWriter.fill_fields`](#pyreport-export-docx-writer-docxwriter-fill-fields)

<sub>line 1707</sub>

<a id="pyreport-export-docx-writer-docxwriter-set-custom-property"></a>

#### `DocxWriter._set_custom_property`

```python
_set_custom_property(self, name: str, value: str) -> None
```

Set (or create) a custom document property (docProps/custom.xml, created if the template has none)
as text.

*Called from:* [`DocxWriter._set_property`](#pyreport-export-docx-writer-docxwriter-set-property)

<sub>line 1716</sub>

<a id="pyreport-export-docx-writer-docxwriter-fill-revision-table"></a>

#### `DocxWriter.fill_revision_table`

```python
fill_revision_table(self) -> None
```

Fill the profile's revision table from revisions: (a list of {rev, date, text, author ...}): the
template row is copied once per entry, cells in the profile's column order.

*Called from:* [`DocxWriter.build`](#pyreport-export-docx-writer-docxwriter-build)

<sub>line 1748</sub>

<a id="pyreport-export-docx-writer-docxwriter-insert-body"></a>

#### `DocxWriter._insert_body`

```python
_insert_body(self, elements: List[etree._Element]) -> None
```

Put the written body where the profile says: in place of the block content control (tag/title),
after the bookmark's paragraph, or at the end of the document (with a warning if the place wasn't
found).

*Called from:* [`DocxWriter.build`](#pyreport-export-docx-writer-docxwriter-build)

<sub>line 1804</sub>

<a id="pyreport-export-docx-writer-docxwriter-list-block"></a>

#### `DocxWriter.list_block`

```python
list_block(self, kind: str, values: Dict[str, Any]) -> List[etree._Element]
```

A title (not numbered, not in the contents) and a placeholder the real TOC field replaces in build().

*Called from:* [`DocxWriter.block`](#pyreport-export-docx-writer-docxwriter-block)

<sub>line 1851</sub>

<a id="pyreport-export-docx-writer-docxwriter-has-style"></a>

#### `DocxWriter._has_style`

```python
_has_style(self, name: str) -> bool
```

True if the template has a style with this name.

*Called from:* [`DocxWriter.list_block`](#pyreport-export-docx-writer-docxwriter-list-block), [`DocxWriter._list_paragraphs`](#pyreport-export-docx-writer-docxwriter-list-paragraphs)

<sub>line 1874</sub>

<a id="pyreport-export-docx-writer-docxwriter-resolve-lists"></a>

#### `DocxWriter._resolve_lists`

```python
_resolve_lists(self, root) -> None
```

Placeholders -> TOC fields; their shown result is the current entries (Word updates them, with pages).

*Called from:* [`DocxWriter.build`](#pyreport-export-docx-writer-docxwriter-build)

<sub>line 1882</sub>

<a id="pyreport-export-docx-writer-docxwriter-list-paragraphs"></a>

#### `DocxWriter._list_paragraphs`

```python
_list_paragraphs(self, kind: str, levels: int, instr: str) -> List[etree._Element]
```

The paragraphs of a TOC field whose shown result is the current entries.

*Called from:* [`DocxWriter._resolve_lists`](#pyreport-export-docx-writer-docxwriter-resolve-lists), [`DocxWriter._refresh_fields`](#pyreport-export-docx-writer-docxwriter-refresh-fields)

<sub>line 1898</sub>

<a id="pyreport-export-docx-writer-docxwriter-refresh-fields"></a>

#### `DocxWriter._refresh_fields`

```python
_refresh_fields(self) -> None
```

Fields already in the template: TOC fields get the current entries, DOCPROPERTY fields their values.

*Called from:* [`DocxWriter.build`](#pyreport-export-docx-writer-docxwriter-build)

<sub>line 1919</sub>

<a id="pyreport-export-docx-writer-docxwriter-toc-entry"></a>

#### `DocxWriter._toc_entry`

```python
_toc_entry(self, e: Dict[str, Any]) -> str
```

A contents line as Word will write it: "2.1  Title", "Appendix A  Raw data".

*Called from:* [`DocxWriter._list_paragraphs`](#pyreport-export-docx-writer-docxwriter-list-paragraphs)

<sub>line 1984</sub>

<a id="pyreport-export-docx-writer-docxwriter-field-part"></a>

#### `DocxWriter.field_part`

```python
field_part(kind: str) -> etree._Element
```

A run with one field character (begin, separate or end).

*Called from:* [`DocxWriter._list_paragraphs`](#pyreport-export-docx-writer-docxwriter-list-paragraphs)

<sub>line 1994</sub>

<a id="pyreport-export-docx-writer-docxwriter-instr-run"></a>

#### `DocxWriter.instr_run`

```python
instr_run(instr: str) -> etree._Element
```

A run with a field instruction.

*Called from:* [`DocxWriter._list_paragraphs`](#pyreport-export-docx-writer-docxwriter-list-paragraphs)

<sub>line 1999</sub>

<a id="pyreport-export-docx-writer-docxwriter-update-fields-on-open"></a>

#### `DocxWriter._update_fields_on_open`

```python
_update_fields_on_open(self) -> None
```

Set updateFields in settings.xml so Word offers to update fields (page numbers in the contents) when
the document is opened.

*Called from:* [`DocxWriter.build`](#pyreport-export-docx-writer-docxwriter-build)

<sub>line 2006</sub>

<a id="pyreport-export-docx-writer-docxwriter-build"></a>

#### `DocxWriter.build`

```python
build(self)
```

Write the whole document: fields and revision table, the body blocks, references and lists resolved,
the body inserted, the template's own fields refreshed; returns the python-docx document.

*Called from:* [`export_docx`](#pyreport-export-docx-writer-export-docx)

<sub>line 2018</sub>

<a id="pyreport-export-docx-writer-export-docx"></a>

#### `export_docx`

```python
export_docx(bundle, profile: Profile, path: str, log: Optional[ExportLog]=None) -> ExportLog
```

Write *bundle* as DOCX to *path* through *profile*'s template; returns the export log.

*Called from:* [`nbreport.export.export`](#nbreport-export-export)

<sub>line 2039</sub>

<a id="mod-pyreport-export-sample-template"></a>

### pyreport.export.sample_template

`python/pyreport/pyreport/export/sample_template.py`

A sample company-style Word template, made with python-docx (for tests and as a starting point).

It has what company templates typically have: a title page with content
controls (Title, DocNo, Revision, Author, Approver, Date), a revision history
table in a content control (RevHistory), a ``body`` content control where the
report goes, numbered headings, the document number in the header and page
numbers in the footer.

| Name | What it does |
|---|---|
| [`_q`](#pyreport-export-sample-template-q) | The Clark name of a w: tag ("w:p" -> "{...main}p"). |
| [`_el`](#pyreport-export-sample-template-el) | A new WordprocessingML element with w: attributes. |
| [`_sdt_pr`](#pyreport-export-sample-template-sdt-pr) | The properties of a content control: title, tag, "showing placeholder", and text or date (yyyy-MM-dd) kind. |
| [`_run`](#pyreport-export-sample-template-run) | A run with *text* (spaces kept). |
| [`inline_control`](#pyreport-export-sample-template-inline-control) | Append an inline content control (tag, title, placeholder text) to a python-docx paragraph. |
| [`block_control`](#pyreport-export-sample-template-block-control) | A block content control (rich text) holding *elements* (paragraphs/tables), e.g. the body place. |
| [`_field`](#pyreport-export-sample-template-field) | Append a Word field (begin, instruction, separate, cached result, end) to a paragraph, e.g. PAGE or DOCPROPERTY. |
| [`_heading_numbering`](#pyreport-export-sample-template-heading-numbering) | Multilevel numbering 1 / 1.1 / 1.1.1 linked to Heading 1-3, as company templates have. |
| [`build_sample_template`](#pyreport-export-sample-template-build-sample-template) | Write the sample template to *path* (.dotx) and return a profile for it. |

<a id="pyreport-export-sample-template-q"></a>

#### `_q`

```python
_q(tag: str) -> str
```

The Clark name of a w: tag ("w:p" -> "{...main}p").

*Called from:* [`_el`](#pyreport-export-sample-template-el)

<sub>line 20</sub>

<a id="pyreport-export-sample-template-el"></a>

#### `_el`

```python
_el(tag: str, **attrs) -> etree._Element
```

A new WordprocessingML element with w: attributes.

*Called from:* [`_sdt_pr`](#pyreport-export-sample-template-sdt-pr), [`_run`](#pyreport-export-sample-template-run), [`inline_control`](#pyreport-export-sample-template-inline-control), [`block_control`](#pyreport-export-sample-template-block-control), [`_field`](#pyreport-export-sample-template-field), [`_heading_numbering`](#pyreport-export-sample-template-heading-numbering)

<sub>line 26</sub>

<a id="pyreport-export-sample-template-sdt-pr"></a>

#### `_sdt_pr`

```python
_sdt_pr(tag: str, title: str, kind: str='text') -> etree._Element
```

The properties of a content control: title, tag, "showing placeholder", and text or date (yyyy-MM-dd) kind.

*Called from:* [`inline_control`](#pyreport-export-sample-template-inline-control), [`block_control`](#pyreport-export-sample-template-block-control)

<sub>line 34</sub>

<a id="pyreport-export-sample-template-run"></a>

#### `_run`

```python
_run(text: str) -> etree._Element
```

A run with *text* (spaces kept).

*Called from:* [`inline_control`](#pyreport-export-sample-template-inline-control), [`_field`](#pyreport-export-sample-template-field)

<sub>line 50</sub>

<a id="pyreport-export-sample-template-inline-control"></a>

#### `inline_control`

```python
inline_control(paragraph, tag: str, title: str, placeholder: str, kind: str='text') -> None
```

Append an inline content control (tag, title, placeholder text) to a python-docx paragraph.

*Called from:* [`build_sample_template`](#pyreport-export-sample-template-build-sample-template)

<sub>line 60</sub>

<a id="pyreport-export-sample-template-block-control"></a>

#### `block_control`

```python
block_control(doc, tag: str, title: str, elements) -> etree._Element
```

A block content control (rich text) holding *elements* (paragraphs/tables), e.g. the body place.

*Called from:* [`build_sample_template`](#pyreport-export-sample-template-build-sample-template)

<sub>line 70</sub>

<a id="pyreport-export-sample-template-field"></a>

#### `_field`

```python
_field(paragraph, instr: str, cached: str) -> None
```

Append a Word field (begin, instruction, separate, cached result, end) to a paragraph, e.g. PAGE or
DOCPROPERTY.

*Called from:* [`build_sample_template`](#pyreport-export-sample-template-build-sample-template)

<sub>line 82</sub>

<a id="pyreport-export-sample-template-heading-numbering"></a>

#### `_heading_numbering`

```python
_heading_numbering(doc) -> None
```

Multilevel numbering 1 / 1.1 / 1.1.1 linked to Heading 1-3, as company templates have.

*Called from:* [`build_sample_template`](#pyreport-export-sample-template-build-sample-template)

<sub>line 105</sub>

<a id="pyreport-export-sample-template-build-sample-template"></a>

#### `build_sample_template`

```python
build_sample_template(path: str) -> Profile
```

Write the sample template to *path* (.dotx) and return a profile for it.

*Called from:* [`nbreport.export.find_profile`](#nbreport-export-find-profile)

<sub>line 139</sub>

<a id="mod-pyreport-export-word-pdf"></a>

### pyreport.export.word_pdf

`python/pyreport/pyreport/export/word_pdf.py`

PDF through Word (SPEC §10.3), in a helper process so a stuck Word never freezes the app.

```text
python -m pyreport.export.word_pdf <input.docx> <output.pdf> [--no-save-docx]

```
Word opens the DOCX invisibly, updates every field (body, headers, footers,
text boxes) and the tables of contents twice, saves the DOCX (so it carries
the updated numbers too) and exports a PDF with bookmarks from the headings.
Exit code 0 on success; the last stderr line is the error otherwise.

| Name | What it does |
|---|---|
| [`WordError`](#pyreport-export-word-pdf-worderror) | Word could not open, update or save the document as PDF. |
| [`word_available`](#pyreport-export-word-pdf-word-available) | True on Windows when Word is installed (registry Word.Application) and pywin32 is importable. |
| [`_update_all_fields`](#pyreport-export-word-pdf-update-all-fields) | Update every field in every part of the document (body, headers, footers, text boxes) and every table of contents, twice so page numbers settle. |
| [`convert`](#pyreport-export-word-pdf-convert) | Run in the helper process: Word updates fields, saves, exports the PDF. |
| [`convert_in_helper`](#pyreport-export-word-pdf-convert-in-helper) | Run :func:`convert` in a separate process (raises WordError). |
| [`main`](#pyreport-export-word-pdf-main) | Command line of the PDF helper process: python -m pyreport.export.word_pdf input.docx output.pdf [--no-save-docx]; exit code 0 ok, 1 Word failed, 2 usage. |

<a id="pyreport-export-word-pdf-worderror"></a>

#### `WordError`

```python
class WordError(RuntimeError)
```

Word could not open, update or save the document as PDF.

<sub>line 25</sub>

<a id="pyreport-export-word-pdf-word-available"></a>

#### `word_available`

```python
word_available() -> bool
```

True on Windows when Word is installed (registry Word.Application) and pywin32 is importable.

*Called from:* [`nbreport.export.export`](#nbreport-export-export)

<sub>line 30</sub>

<a id="pyreport-export-word-pdf-update-all-fields"></a>

#### `_update_all_fields`

```python
_update_all_fields(doc) -> None
```

Update every field in every part of the document (body, headers, footers, text boxes) and every table of
contents, twice so page numbers settle.

*Called from:* [`convert`](#pyreport-export-word-pdf-convert)

<sub>line 48</sub>

<a id="pyreport-export-word-pdf-convert"></a>

#### `convert`

```python
convert(docx_path: str, pdf_path: str, save_docx: bool=True) -> None
```

Run in the helper process: Word updates fields, saves, exports the PDF.

*Called from:* [`nbreport.convert.convert`](#nbreport-convert-convert), [`nbreport.export.export`](#nbreport-export-export), [`pyreport.export.docx_writer.omml`](#pyreport-export-docx-writer-omml), [`main`](#pyreport-export-word-pdf-main)

<sub>line 65</sub>

<a id="pyreport-export-word-pdf-convert-in-helper"></a>

#### `convert_in_helper`

```python
convert_in_helper(docx_path: str, pdf_path: str, save_docx: bool=True, timeout: float=300.0, python: Optional[str]=None) -> None
```

Run :func:`convert` in a separate process (raises WordError).

*Called from:* [`nbreport.export.export`](#nbreport-export-export)

<sub>line 104</sub>

<a id="pyreport-export-word-pdf-main"></a>

#### `main`

```python
main(argv=None) -> int
```

Command line of the PDF helper process: python -m pyreport.export.word_pdf input.docx output.pdf
[--no-save-docx]; exit code 0 ok, 1 Word failed, 2 usage.

*Called from:* [`pyreport.export.helper.main`](#pyreport-export-helper-main)

<sub>line 125</sub>

<a id="mod-pyreport-export-helper"></a>

### pyreport.export.helper

`python/pyreport/pyreport/export/helper.py`

Running the Office helpers (Word PDF, Excel charts) in a separate process.

From source the helper is ``python -m pyreport.export.<name>``; in the
portable build it is ``pyreport-helper.exe <name>`` next to PyReport.exe
(a console program started without a window, so errors reach stderr).

| Name | What it does |
|---|---|
| [`command`](#pyreport-export-helper-command) | The command line to run helper *name* (word_pdf or excel_charts) in its own process: python -m pyreport.export.NAME ..., or the bundled helper .exe in a frozen build. Word and Excel run out of process so a hanging Office can be killed. |
| [`environment`](#pyreport-export-helper-environment) | The environment for a helper process; from source, this checkout is put on PYTHONPATH. |
| [`main`](#pyreport-export-helper-main) | Entry point of the bundled helper executable: pyreport-helper word_pdf\|excel_charts ARGS. |

<a id="pyreport-export-helper-command"></a>

#### `command`

```python
command(name: str, args: List[str], python: Optional[str]=None) -> List[str]
```

The command line to run helper *name* (word_pdf or excel_charts) in its own process: python -m
pyreport.export.NAME ..., or the bundled helper .exe in a frozen build. Word and Excel run out of process so
a hanging Office can be killed.

*Called from:* [`pyreport.export.word_pdf.convert_in_helper`](#pyreport-export-word-pdf-convert-in-helper)

<sub>line 18</sub>

<a id="pyreport-export-helper-environment"></a>

#### `environment`

```python
environment() -> Dict[str, str]
```

The environment for a helper process; from source, this checkout is put on PYTHONPATH.

*Called from:* [`pyreport.export.word_pdf.convert_in_helper`](#pyreport-export-word-pdf-convert-in-helper)

<sub>line 31</sub>

<a id="pyreport-export-helper-main"></a>

#### `main`

```python
main(argv: List[str]) -> int
```

Entry point of the bundled helper executable: pyreport-helper word_pdf|excel_charts ARGS.

<sub>line 40</sub>

---

## PyReport: report files and pictures

<a id="mod-pyreport-persistence-bundle"></a>

### pyreport.persistence.bundle

`python/pyreport/pyreport/persistence/bundle.py`

The ``.pyreport`` file: a ZIP container (SPEC §4).

Layout::

```text
manifest.json                format id and version, document id, timestamps
document.md                  the document in PyReport Markdown: the single source of truth
assets/index.json            asset id -> {kind, name, mime, size, sha256, meta}
assets/<id>.<ext>            pictures, data files, sketches
annotations/<asset-id>.json  vector annotation layers for pictures
workbooks/index.json         workbook id -> {name, ext, size, sha256}
workbooks/<id>.pysheet|xlsx  embedded workbooks for sheet figures
workbooks/<id>.render/...    cached renders (rebuildable)
outputs/<block>/outputs.json last outputs of a code block (+ outputs/<block>/<n>.bin blobs; rebuildable)
cache/fields.json            last values of inline fields (rebuildable)
refs/library.json            the document's reference list (CSL-JSON)
refs/<name>.bib              imported BibTeX files
settings/document.json       per-document settings

```
Rules:

* Loading never executes code and never unpickles: Markdown, safe YAML and
  JSON only.  Member names must be safe paths; sizes are bounded.
* Members this version does not know are kept and written back unchanged,
  so a newer version's data survives a round trip through an older one.
* Rebuildable members (outputs, caches, renders) that are damaged are
  dropped with a warning; the document still opens.
* Saving writes a temporary file, loads it back to verify it, then swaps it
  in (see :mod:`pyshared.persistence.container`).

| Name | What it does |
|---|---|
| [`BundleError`](#pyreport-persistence-bundle-bundleerror) | The file is not a valid PyReport document. |
| [`content_id`](#pyreport-persistence-bundle-content-id) | The id of stored data: the first 16 hex digits of its SHA-256, so the same picture is stored once. |
| [`_ext_of`](#pyreport-persistence-bundle-ext-of) | A safe file extension from a name (letters/digits only), or *fallback*. |
| [`Asset`](#pyreport-persistence-bundle-asset) | A file stored in the bundle: id (content hash), bytes, kind (picture, data, sketch, file), original name, MIME type, metadata and extension. |
| [`Asset.index_entry`](#pyreport-persistence-bundle-asset-index-entry) | The asset's entry in assets/index.json (kind, name, mime, ext, size, sha256, meta). |
| [`AssetStore`](#pyreport-persistence-bundle-assetstore) | Embedded files, keyed by a content id (the same bytes are stored once). |
| [`AssetStore.__init__`](#pyreport-persistence-bundle-assetstore-init) | An empty store. |
| [`AssetStore.add`](#pyreport-persistence-bundle-assetstore-add) | Store *data* (once per content) and return its id; documents refer to it as asset:<id>. |
| [`AssetStore.get`](#pyreport-persistence-bundle-assetstore-get) | The Asset with this id (KeyError if missing). |
| [`AssetStore.__contains__`](#pyreport-persistence-bundle-assetstore-contains) | True if an asset with this id is stored. |
| [`AssetStore.__len__`](#pyreport-persistence-bundle-assetstore-len) | The number of stored assets. |
| [`AssetStore.ids`](#pyreport-persistence-bundle-assetstore-ids) | The stored ids, sorted. |
| [`AssetStore.remove`](#pyreport-persistence-bundle-assetstore-remove) | Forget an asset (no error if it isn't there). |
| [`AssetStore._put`](#pyreport-persistence-bundle-assetstore-put) | Store an Asset as it is (when loading a file). |
| [`Workbook`](#pyreport-persistence-bundle-workbook) | An embedded workbook (.xlsx; .pysheet in older documents) for sheet figures: id, bytes, name, extension (out of scope). |
| [`Outputs`](#pyreport-persistence-bundle-outputs) | Stored outputs of one code block: a JSON description and binary blobs it refers to by index. |
| [`Bundle`](#pyreport-persistence-bundle-bundle) | Everything a report consists of, in memory: the document, the assets (pictures, data), annotation layers per picture, workbooks and their renders, the last outputs of each code block, the last field values, the reference library (CSL items), BibTeX files, settings and members kept for newer versions. nbreport builds one per export (convert.py); PyReport saves it as a .pyreport file. |
| [`Bundle.add_workbook`](#pyreport-persistence-bundle-bundle-add-workbook) | Embed a workbook and return its id; BundleError for other file types. |
| [`Bundle.unreferenced_assets`](#pyreport-persistence-bundle-bundle-unreferenced-assets) | Ids of assets nothing in the document (or an annotation layer) uses. |
| [`block_dir`](#pyreport-persistence-bundle-block-dir) | Block ids contain ':'; member names may not. |
| [`block_id_of`](#pyreport-persistence-bundle-block-id-of) | A block id from its outputs/ folder name ("+" stands for ":", which isn't allowed in file names). |
| [`build_members`](#pyreport-persistence-bundle-build-members) | Serialise *b* into archive members (fast; no compression). |
| [`save_bundle`](#pyreport-persistence-bundle-save-bundle) | Save a bundle as a .pyreport file (written to a temporary file, verified, then swapped in). |
| [`write_members`](#pyreport-persistence-bundle-write-members) | Compress, write, verify by loading, swap in (safe on a background thread). |
| [`_expect`](#pyreport-persistence-bundle-expect) | BundleError(*message*) unless *cond*. |
| [`_json`](#pyreport-persistence-bundle-json) | A JSON member of the archive. |
| [`load_bundle`](#pyreport-persistence-bundle-load-bundle) | Read a ``.pyreport`` file.  Returns the bundle and warnings (damaged caches, id fixes). |
| [`_load`](#pyreport-persistence-bundle-load) | Build a Bundle from an opened archive, checking every member (format version, ids, sizes, JSON shapes); damaged rebuildable members are dropped with a warning. Returns (bundle, warnings). |
| [`_load_outputs`](#pyreport-persistence-bundle-load-outputs) | Load one code block's stored outputs (outputs.json and its binary blobs) into the bundle. |
| [`new_bundle`](#pyreport-persistence-bundle-new-bundle) | An empty bundle with a new document holding *meta* as its front matter. |

<a id="pyreport-persistence-bundle-bundleerror"></a>

#### `BundleError`

```python
class BundleError(ContainerError)
```

The file is not a valid PyReport document.

<sub>line 67</sub>

<a id="pyreport-persistence-bundle-content-id"></a>

#### `content_id`

```python
content_id(data: bytes) -> str
```

The id of stored data: the first 16 hex digits of its SHA-256, so the same picture is stored once.

*Called from:* [`AssetStore.add`](#pyreport-persistence-bundle-assetstore-add), [`Bundle.add_workbook`](#pyreport-persistence-bundle-bundle-add-workbook)

<sub>line 73</sub>

<a id="pyreport-persistence-bundle-ext-of"></a>

#### `_ext_of`

```python
_ext_of(name: str, fallback: str='bin') -> str
```

A safe file extension from a name (letters/digits only), or *fallback*.

*Called from:* [`AssetStore.add`](#pyreport-persistence-bundle-assetstore-add), [`Bundle.add_workbook`](#pyreport-persistence-bundle-bundle-add-workbook)

<sub>line 78</sub>

<a id="pyreport-persistence-bundle-asset"></a>

#### `Asset`

```python
class Asset
```

A file stored in the bundle: id (content hash), bytes, kind (picture, data, sketch, file), original name,
MIME type, metadata and extension.

<sub>line 85</sub>

<a id="pyreport-persistence-bundle-asset-index-entry"></a>

#### `Asset.index_entry`

```python
index_entry(self) -> Dict[str, Any]
```

The asset's entry in assets/index.json (kind, name, mime, ext, size, sha256, meta).

*Called from:* [`build_members`](#pyreport-persistence-bundle-build-members)

<sub>line 97</sub>

<a id="pyreport-persistence-bundle-assetstore"></a>

#### `AssetStore`

```python
class AssetStore
```

Embedded files, keyed by a content id (the same bytes are stored once).

<sub>line 103</sub>

<a id="pyreport-persistence-bundle-assetstore-init"></a>

#### `AssetStore.__init__`

```python
__init__(self)
```

An empty store.

*Called from:* [`pyreport.export.docx_writer.ExportError.__init__`](#pyreport-export-docx-writer-exporterror-init)

<sub>line 106</sub>

<a id="pyreport-persistence-bundle-assetstore-add"></a>

#### `AssetStore.add`

```python
add(self, data: bytes, name: str='', mime: str='application/octet-stream', kind: str='file', meta: Optional[Dict[str, Any]]=None) -> str
```

Store *data* (once per content) and return its id; documents refer to it as asset:<id>.

*Called from:* [`nbreport.figures.read_range`](#nbreport-figures-read-range), [`nbreport.convert._Converter._picture`](#nbreport-convert-converter-picture), [`nbreport.convert._Converter._grid`](#nbreport-convert-converter-grid), [`nbreport.convert.html_paragraphs`](#nbreport-convert-html-paragraphs), [`nbreport.convert.html_paragraphs.visit`](#nbreport-convert-html-paragraphs-visit), [`nbreport.wordtemplate._parts`](#nbreport-wordtemplate-parts), [`nbreport.testsuite.results_sheet`](#nbreport-testsuite-results-sheet), [`pyreport.model.schema._inlines`](#pyreport-model-schema-inlines), [`pyreport.model.markdown_in.assign_ids`](#pyreport-model-markdown-in-assign-ids), [`pyreport.model.markdown_out._Inline.text`](#pyreport-model-markdown-out-inline-text), [`pyreport.export.profile.inspect_template`](#pyreport-export-profile-inspect-template), [`pyreport.export.docx_writer.DocxWriter.style_id`](#pyreport-export-docx-writer-docxwriter-style-id), [`pyreport.export.docx_writer.DocxWriter.heading_style`](#pyreport-export-docx-writer-docxwriter-heading-style), [`pyreport.export.docx_writer.DocxWriter._style_numpr`](#pyreport-export-docx-writer-docxwriter-style-numpr), [`pyreport.export.docx_writer.DocxWriter.bookmark_name`](#pyreport-export-docx-writer-docxwriter-bookmark-name), [`pyreport.export.docx_writer.DocxWriter.sheet_body`](#pyreport-export-docx-writer-docxwriter-sheet-body), [`pyreport.export.docx_writer.DocxWriter._all_parts`](#pyreport-export-docx-writer-docxwriter-all-parts), [`_load`](#pyreport-persistence-bundle-load)

<sub>line 110</sub>

<a id="pyreport-persistence-bundle-assetstore-get"></a>

#### `AssetStore.get`

```python
get(self, aid: str) -> Asset
```

The Asset with this id (KeyError if missing).

*Called from:* [`nbreport._this_notebook`](#nbreport-this-notebook), [`nbreport.figures._exported`](#nbreport-figures-exported), [`nbreport.figures.Caption.word`](#nbreport-figures-caption-word), [`nbreport.figures._show_caption`](#nbreport-figures-show-caption), [`nbreport.figures._pre_run_cell`](#nbreport-figures-pre-run-cell), [`nbreport.figures._post_run_cell`](#nbreport-figures-post-run-cell), [`nbreport.figures.FigureGrid._src`](#nbreport-figures-figuregrid-src), [`nbreport.figures.FigureGrid._repr_mimebundle_`](#nbreport-figures-figuregrid-repr-mimebundle), [`nbreport.figures.figure_grid`](#nbreport-figures-figure-grid), [`nbreport.figures.table`](#nbreport-figures-table), [`nbreport.figures.read_range`](#nbreport-figures-read-range), [`nbreport.convert.read_notebook`](#nbreport-convert-read-notebook), [`nbreport.convert.front_matter`](#nbreport-convert-front-matter), [`nbreport.convert._cell_id`](#nbreport-convert-cell-id), [`nbreport.convert._Converter._picture`](#nbreport-convert-converter-picture), [`nbreport.convert._Converter.markdown_cell`](#nbreport-convert-converter-markdown-cell), [`nbreport.convert._Converter._outputs`](#nbreport-convert-converter-outputs), [`nbreport.convert._Converter._measurement`](#nbreport-convert-converter-measurement), [`nbreport.convert._Converter._sheet`](#nbreport-convert-converter-sheet), [`nbreport.convert._Converter._grid`](#nbreport-convert-converter-grid), [`nbreport.convert._Converter._table`](#nbreport-convert-converter-table), [`nbreport.convert._Converter._collect_aliases`](#nbreport-convert-converter-collect-aliases), [`nbreport.convert._Converter.code_cell`](#nbreport-convert-converter-code-cell), [`nbreport.convert._Converter.convert`](#nbreport-convert-converter-convert), [`nbreport.convert._Converter._cites`](#nbreport-convert-converter-cites), [`nbreport.convert.html_paragraphs`](#nbreport-convert-html-paragraphs), [`nbreport.convert.html_paragraphs.visit`](#nbreport-convert-html-paragraphs-visit), [`nbreport.convert.html_output`](#nbreport-convert-html-output), [`nbreport.references.to_csl`](#nbreport-references-to-csl), [`nbreport.references.load_file`](#nbreport-references-load-file), [`nbreport.references.load`](#nbreport-references-load), [`nbreport.export.numbering_of`](#nbreport-export-numbering-of), [`nbreport.export.export`](#nbreport-export-export), [`nbreport.wordtemplate._revision_table`](#nbreport-wordtemplate-revision-table), [`nbreport.wordtemplate._properties`](#nbreport-wordtemplate-properties), [`nbreport.wordtemplate._body_place`](#nbreport-wordtemplate-body-place), [`nbreport.wordtemplate.make_profile`](#nbreport-wordtemplate-make-profile), [`nbreport.wordtemplate.summary`](#nbreport-wordtemplate-summary), [`nbreport.wordtemplate.summary.placed`](#nbreport-wordtemplate-summary-placed), [`nbreport.files._is_sketch`](#nbreport-files-is-sketch), [`nbreport.files.extract_attachments`](#nbreport-files-extract-attachments), [`nbreport.testsuite.area_notebook`](#nbreport-testsuite-area-notebook), [`nbreport.testsuite.run_notebook`](#nbreport-testsuite-run-notebook), [`nbreport.vsix.manifest`](#nbreport-vsix-manifest), [`nbreport.vsix.code_cli`](#nbreport-vsix-code-cli), [`nbreport.__main__.main`](#nbreport-main-main), [`pyreport.model.schema.node`](#pyreport-model-schema-node), [`pyreport.model.schema.attrs_of`](#pyreport-model-schema-attrs-of), [`pyreport.model.schema.walk`](#pyreport-model-schema-walk), [`pyreport.model.schema.validate`](#pyreport-model-schema-validate), [`pyreport.model.schema._check_keys`](#pyreport-model-schema-check-keys), [`pyreport.model.schema._check_attrs`](#pyreport-model-schema-check-attrs), [`pyreport.model.schema._block`](#pyreport-model-schema-block), [`pyreport.model.schema._inlines`](#pyreport-model-schema-inlines), [`pyreport.model.schema._clean_attrs`](#pyreport-model-schema-clean-attrs), [`pyreport.model.schema._mark_key`](#pyreport-model-schema-mark-key), [`pyreport.model.schema._norm_marks`](#pyreport-model-schema-norm-marks), [`pyreport.model.schema._same_marks`](#pyreport-model-schema-same-marks), [`pyreport.model.schema._has`](#pyreport-model-schema-has), [`pyreport.model.schema._without`](#pyreport-model-schema-without), [`pyreport.model.schema.normalize_inlines`](#pyreport-model-schema-normalize-inlines), [`pyreport.model.schema._link_attrs`](#pyreport-model-schema-link-attrs), [`pyreport.model.schema._pair_ok`](#pyreport-model-schema-pair-ok), [`pyreport.model.schema._can_be_tight`](#pyreport-model-schema-can-be-tight), [`pyreport.model.schema._must_be_tight`](#pyreport-model-schema-must-be-tight), [`pyreport.model.schema.normalize`](#pyreport-model-schema-normalize), [`pyreport.model.schema._norm_block`](#pyreport-model-schema-norm-block), [`pyreport.model.markdown_in._Converter.block`](#pyreport-model-markdown-in-converter-block), [`pyreport.model.markdown_in._Converter.list`](#pyreport-model-markdown-in-converter-list), [`pyreport.model.markdown_in._Converter._strip_task_marker`](#pyreport-model-markdown-in-converter-strip-task-marker), [`pyreport.model.markdown_in._Converter._caption`](#pyreport-model-markdown-in-converter-caption), [`pyreport.model.markdown_in._Converter._images_then_caption`](#pyreport-model-markdown-in-converter-images-then-caption), [`pyreport.model.markdown_in._Converter.known_directive`](#pyreport-model-markdown-in-converter-known-directive), [`pyreport.model.markdown_in._Converter.inlines`](#pyreport-model-markdown-in-converter-inlines), [`pyreport.model.markdown_in.assign_ids`](#pyreport-model-markdown-in-assign-ids), [`pyreport.model.markdown_in._image_widths`](#pyreport-model-markdown-in-image-widths), [`pyreport.model.markdown_in.caption_inlines`](#pyreport-model-markdown-in-caption-inlines), [`pyreport.model.markdown_out._Inline.close_mark`](#pyreport-model-markdown-out-inline-close-mark), [`pyreport.model.markdown_out._Inline.write`](#pyreport-model-markdown-out-inline-write), [`pyreport.model.markdown_out._Inline.node`](#pyreport-model-markdown-out-inline-node), [`pyreport.model.markdown_out._Blocks.block`](#pyreport-model-markdown-out-blocks-block), [`pyreport.model.markdown_out._Blocks.captions`](#pyreport-model-markdown-out-blocks-captions), [`pyreport.model.markdown_out._Blocks.table`](#pyreport-model-markdown-out-blocks-table), [`pyreport.model.markdown_out._Blocks.list`](#pyreport-model-markdown-out-blocks-list), [`pyreport.model.markdown_out._Blocks._bullet`](#pyreport-model-markdown-out-blocks-bullet), [`pyreport.model.markdown_out._Blocks._delim`](#pyreport-model-markdown-out-blocks-delim), [`pyreport.model.markdown_out._strip_private`](#pyreport-model-markdown-out-strip-private), [`pyreport.model.markdown_out.to_markdown`](#pyreport-model-markdown-out-to-markdown), [`pyreport.model.document.ReportDocument.blocks_with_ids`](#pyreport-model-document-reportdocument-blocks-with-ids), [`pyreport.model.document.ReportDocument.executable_items`](#pyreport-model-document-reportdocument-executable-items), [`pyreport.model.document.ReportDocument.broken_refs`](#pyreport-model-document-reportdocument-broken-refs), [`pyreport.model.document.ReportDocument.broken_refs.ok`](#pyreport-model-document-reportdocument-broken-refs-ok), [`pyreport.model.document.ReportDocument._sources`](#pyreport-model-document-reportdocument-sources), [`pyreport.model.structure.is_appendices_marker`](#pyreport-model-structure-is-appendices-marker), [`pyreport.model.structure._caption_text`](#pyreport-model-structure-caption-text), [`pyreport.model.structure.kind_of`](#pyreport-model-structure-kind-of), [`pyreport.model.structure._walk_top`](#pyreport-model-structure-walk-top), [`pyreport.model.structure._year`](#pyreport-model-structure-year), [`pyreport.model.structure._names`](#pyreport-model-structure-names), [`pyreport.model.structure.short_author`](#pyreport-model-structure-short-author), [`pyreport.model.structure.short_reference`](#pyreport-model-structure-short-reference), [`pyreport.model.structure.reference_text`](#pyreport-model-structure-reference-text), [`pyreport.model.structure.structure`](#pyreport-model-structure-structure), [`pyreport.model.bibtex.latex_to_text`](#pyreport-model-bibtex-latex-to-text), [`pyreport.model.bibtex.latex_to_text.accent`](#pyreport-model-bibtex-latex-to-text-accent), [`pyreport.model.bibtex._value`](#pyreport-model-bibtex-value), [`pyreport.model.bibtex.to_csl`](#pyreport-model-bibtex-to-csl), [`pyreport.model.measure.roles_of`](#pyreport-model-measure-roles-of), [`pyreport.model.measure._cell_text`](#pyreport-model-measure-cell-text), [`pyreport.model.measure.header_texts`](#pyreport-model-measure-header-texts), [`pyreport.model.measure.table_values`](#pyreport-model-measure-table-values), [`pyreport.model.measure.verdict_of`](#pyreport-model-measure-verdict-of), [`pyreport.export.profile.list_field`](#pyreport-export-profile-list-field), [`pyreport.export.profile.Profile.from_dict`](#pyreport-export-profile-profile-from-dict), [`pyreport.export.profile._sdt_info`](#pyreport-export-profile-sdt-info), [`pyreport.export.profile.inspect_template`](#pyreport-export-profile-inspect-template), [`pyreport.export.profile.suggest_profile`](#pyreport-export-profile-suggest-profile), [`pyreport.export.docx_writer._mml2omml`](#pyreport-export-docx-writer-mml2omml), [`pyreport.export.docx_writer._fences`](#pyreport-export-docx-writer-fences), [`pyreport.export.docx_writer._spaces`](#pyreport-export-docx-writer-spaces), [`pyreport.export.docx_writer.DocxWriter.__init__`](#pyreport-export-docx-writer-docxwriter-init), [`pyreport.export.docx_writer.DocxWriter.__init__.field_value`](#pyreport-export-docx-writer-docxwriter-init-field-value), [`pyreport.export.docx_writer.DocxWriter.style_id`](#pyreport-export-docx-writer-docxwriter-style-id), [`pyreport.export.docx_writer.DocxWriter.heading_style`](#pyreport-export-docx-writer-docxwriter-heading-style), [`pyreport.export.docx_writer.DocxWriter._create_bibliography_style`](#pyreport-export-docx-writer-docxwriter-create-bibliography-style), [`pyreport.export.docx_writer.DocxWriter._abstract_of`](#pyreport-export-docx-writer-docxwriter-abstract-of), [`pyreport.export.docx_writer.DocxWriter._heading_ilvl`](#pyreport-export-docx-writer-docxwriter-heading-ilvl), [`pyreport.export.docx_writer.DocxWriter.appendix_num_id`](#pyreport-export-docx-writer-docxwriter-appendix-num-id), [`pyreport.export.docx_writer.DocxWriter.numbered_label`](#pyreport-export-docx-writer-docxwriter-numbered-label), [`pyreport.export.docx_writer.DocxWriter.next_caption`](#pyreport-export-docx-writer-docxwriter-next-caption), [`pyreport.export.docx_writer.DocxWriter.caption_para`](#pyreport-export-docx-writer-docxwriter-caption-para), [`pyreport.export.docx_writer.DocxWriter.inlines`](#pyreport-export-docx-writer-docxwriter-inlines), [`pyreport.export.docx_writer.DocxWriter.field_text`](#pyreport-export-docx-writer-docxwriter-field-text), [`pyreport.export.docx_writer.DocxWriter.citation_text`](#pyreport-export-docx-writer-docxwriter-citation-text), [`pyreport.export.docx_writer.DocxWriter.cross_ref`](#pyreport-export-docx-writer-docxwriter-cross-ref), [`pyreport.export.docx_writer.DocxWriter._resolve_refs`](#pyreport-export-docx-writer-docxwriter-resolve-refs), [`pyreport.export.docx_writer.DocxWriter.picture_runs`](#pyreport-export-docx-writer-docxwriter-picture-runs), [`pyreport.export.docx_writer.DocxWriter._num_id`](#pyreport-export-docx-writer-docxwriter-num-id), [`pyreport.export.docx_writer.DocxWriter.block`](#pyreport-export-docx-writer-docxwriter-block), [`pyreport.export.docx_writer.DocxWriter.table`](#pyreport-export-docx-writer-docxwriter-table), [`pyreport.export.docx_writer.DocxWriter.sheet_figure`](#pyreport-export-docx-writer-docxwriter-sheet-figure), [`pyreport.export.docx_writer.DocxWriter.sheet_body`](#pyreport-export-docx-writer-docxwriter-sheet-body), [`pyreport.export.docx_writer.DocxWriter.sheet_table`](#pyreport-export-docx-writer-docxwriter-sheet-table), [`pyreport.export.docx_writer.DocxWriter.measurement_results`](#pyreport-export-docx-writer-docxwriter-measurement-results), [`pyreport.export.docx_writer.DocxWriter.grid`](#pyreport-export-docx-writer-docxwriter-grid), [`pyreport.export.docx_writer.DocxWriter.code_block`](#pyreport-export-docx-writer-docxwriter-code-block), [`pyreport.export.docx_writer.DocxWriter.outputs`](#pyreport-export-docx-writer-docxwriter-outputs), [`pyreport.export.docx_writer.DocxWriter.bibliography`](#pyreport-export-docx-writer-docxwriter-bibliography), [`pyreport.export.docx_writer.DocxWriter._controls`](#pyreport-export-docx-writer-docxwriter-controls), [`pyreport.export.docx_writer.DocxWriter._set_control_text`](#pyreport-export-docx-writer-docxwriter-set-control-text), [`pyreport.export.docx_writer.DocxWriter.fill_fields`](#pyreport-export-docx-writer-docxwriter-fill-fields), [`pyreport.export.docx_writer.DocxWriter._set_custom_property`](#pyreport-export-docx-writer-docxwriter-set-custom-property), [`pyreport.export.docx_writer.DocxWriter.fill_revision_table`](#pyreport-export-docx-writer-docxwriter-fill-revision-table), [`pyreport.export.docx_writer.DocxWriter._insert_body`](#pyreport-export-docx-writer-docxwriter-insert-body), [`pyreport.export.docx_writer.DocxWriter.list_block`](#pyreport-export-docx-writer-docxwriter-list-block), [`pyreport.export.docx_writer.DocxWriter._resolve_lists`](#pyreport-export-docx-writer-docxwriter-resolve-lists), [`pyreport.export.docx_writer.DocxWriter._list_paragraphs`](#pyreport-export-docx-writer-docxwriter-list-paragraphs), [`pyreport.export.docx_writer.DocxWriter._refresh_fields`](#pyreport-export-docx-writer-docxwriter-refresh-fields), [`pyreport.export.docx_writer.DocxWriter._toc_entry`](#pyreport-export-docx-writer-docxwriter-toc-entry), [`pyreport.export.docx_writer.DocxWriter.build`](#pyreport-export-docx-writer-docxwriter-build), [`pyreport.export.helper.environment`](#pyreport-export-helper-environment), [`build_members`](#pyreport-persistence-bundle-build-members), [`_load`](#pyreport-persistence-bundle-load), [`_load_outputs`](#pyreport-persistence-bundle-load-outputs), [`pyreport.pictures.normalize_layer`](#pyreport-pictures-normalize-layer), [`pyreport.pictures.is_empty`](#pyreport-pictures-is-empty), [`pyreport.pictures.next_marker`](#pyreport-pictures-next-marker), [`pyreport.pictures.offscreen_fonts`](#pyreport-pictures-offscreen-fonts), [`pyreport.pictures.draw_shapes`](#pyreport-pictures-draw-shapes), [`pyreport.pictures.composite`](#pyreport-pictures-composite), [`pyreport.pictures.Compositor.picture`](#pyreport-pictures-compositor-picture), [`pyreport.pictures.Compositor.version`](#pyreport-pictures-compositor-version)

<sub>line 118</sub>

<a id="pyreport-persistence-bundle-assetstore-contains"></a>

#### `AssetStore.__contains__`

```python
__contains__(self, aid: str) -> bool
```

True if an asset with this id is stored.

<sub>line 122</sub>

<a id="pyreport-persistence-bundle-assetstore-len"></a>

#### `AssetStore.__len__`

```python
__len__(self) -> int
```

The number of stored assets.

<sub>line 126</sub>

<a id="pyreport-persistence-bundle-assetstore-ids"></a>

#### `AssetStore.ids`

```python
ids(self) -> List[str]
```

The stored ids, sorted.

*Called from:* [`Bundle.unreferenced_assets`](#pyreport-persistence-bundle-bundle-unreferenced-assets), [`build_members`](#pyreport-persistence-bundle-build-members)

<sub>line 130</sub>

<a id="pyreport-persistence-bundle-assetstore-remove"></a>

#### `AssetStore.remove`

```python
remove(self, aid: str) -> None
```

Forget an asset (no error if it isn't there).

*Called from:* [`nbreport.inputs._forget_annotations`](#nbreport-inputs-forget-annotations), [`nbreport.figures.uninstall_captions`](#nbreport-figures-uninstall-captions), [`nbreport.wordtemplate._set_run_text`](#nbreport-wordtemplate-set-run-text), [`nbreport.wordtemplate._wrap_placeholder`](#nbreport-wordtemplate-wrap-placeholder), [`nbreport.wordtemplate._revision_table`](#nbreport-wordtemplate-revision-table), [`nbreport.wordtemplate._isolate`](#nbreport-wordtemplate-isolate), [`nbreport.wordtemplate._list_fields`](#nbreport-wordtemplate-list-fields), [`nbreport.wordtemplate._body_place`](#nbreport-wordtemplate-body-place), [`nbreport.files.save_annotation`](#nbreport-files-save-annotation), [`nbreport.files.restore_js`](#nbreport-files-restore-js), [`pyreport.export.docx_writer._fences`](#pyreport-export-docx-writer-fences), [`pyreport.export.docx_writer._nary_operands`](#pyreport-export-docx-writer-nary-operands), [`pyreport.export.docx_writer.DocxWriter.appendix_num_id`](#pyreport-export-docx-writer-docxwriter-appendix-num-id), [`pyreport.export.docx_writer.DocxWriter._resolve_refs`](#pyreport-export-docx-writer-docxwriter-resolve-refs), [`pyreport.export.docx_writer.DocxWriter.measurement_results`](#pyreport-export-docx-writer-docxwriter-measurement-results), [`pyreport.export.docx_writer.DocxWriter._set_control_text`](#pyreport-export-docx-writer-docxwriter-set-control-text), [`pyreport.export.docx_writer.DocxWriter._control_to_list`](#pyreport-export-docx-writer-docxwriter-control-to-list), [`pyreport.export.docx_writer.DocxWriter._set_custom_property`](#pyreport-export-docx-writer-docxwriter-set-custom-property), [`pyreport.export.docx_writer.DocxWriter.fill_revision_table`](#pyreport-export-docx-writer-docxwriter-fill-revision-table), [`pyreport.export.docx_writer.DocxWriter._insert_body`](#pyreport-export-docx-writer-docxwriter-insert-body), [`pyreport.export.docx_writer.DocxWriter._resolve_lists`](#pyreport-export-docx-writer-docxwriter-resolve-lists), [`pyreport.export.docx_writer.DocxWriter._refresh_fields`](#pyreport-export-docx-writer-docxwriter-refresh-fields), [`pyreport.export.docx_writer.export_docx`](#pyreport-export-docx-writer-export-docx), [`pyreport.export.sample_template.block_control`](#pyreport-export-sample-template-block-control), [`pyreport.export.sample_template.build_sample_template`](#pyreport-export-sample-template-build-sample-template)

<sub>line 134</sub>

<a id="pyreport-persistence-bundle-assetstore-put"></a>

#### `AssetStore._put`

```python
_put(self, asset: Asset) -> None
```

Store an Asset as it is (when loading a file).

*Called from:* [`_load`](#pyreport-persistence-bundle-load)

<sub>line 138</sub>

<a id="pyreport-persistence-bundle-workbook"></a>

#### `Workbook`

```python
class Workbook
```

An embedded workbook (.xlsx; .pysheet in older documents) for sheet figures: id, bytes, name, extension (out of scope).

<sub>line 144</sub>

<a id="pyreport-persistence-bundle-outputs"></a>

#### `Outputs`

```python
class Outputs
```

Stored outputs of one code block: a JSON description and binary blobs it refers to by index.

<sub>line 153</sub>

<a id="pyreport-persistence-bundle-bundle"></a>

#### `Bundle`

```python
class Bundle
```

Everything a report consists of, in memory: the document, the assets (pictures, data), annotation layers per
picture, workbooks and their renders, the last outputs of each code block, the last field values, the
reference library (CSL items), BibTeX files, settings and members kept for newer versions. nbreport builds
one per export (convert.py); PyReport saves it as a .pyreport file.

<sub>line 160</sub>

<a id="pyreport-persistence-bundle-bundle-add-workbook"></a>

#### `Bundle.add_workbook`

```python
add_workbook(self, data: bytes, name: str) -> str
```

Embed a workbook and return its id; BundleError for other file types.

*Called from:* [`nbreport.convert._Converter._sheet`](#nbreport-convert-converter-sheet)

<sub>line 180</sub>

<a id="pyreport-persistence-bundle-bundle-unreferenced-assets"></a>

#### `Bundle.unreferenced_assets`

```python
unreferenced_assets(self) -> List[str]
```

Ids of assets nothing in the document (or an annotation layer) uses.

<sub>line 189</sub>

<a id="pyreport-persistence-bundle-block-dir"></a>

#### `block_dir`

```python
block_dir(block_id: str) -> str
```

Block ids contain ':'; member names may not.

*Called from:* [`build_members`](#pyreport-persistence-bundle-build-members)

<sub>line 197</sub>

<a id="pyreport-persistence-bundle-block-id-of"></a>

#### `block_id_of`

```python
block_id_of(dirname: str) -> str
```

A block id from its outputs/ folder name ("+" stands for ":", which isn't allowed in file names).

*Called from:* [`_load_outputs`](#pyreport-persistence-bundle-load-outputs)

<sub>line 202</sub>

<a id="pyreport-persistence-bundle-build-members"></a>

#### `build_members`

```python
build_members(b: Bundle) -> Dict[str, bytes]
```

Serialise *b* into archive members (fast; no compression).

*Called from:* [`save_bundle`](#pyreport-persistence-bundle-save-bundle)

<sub>line 207</sub>

<a id="pyreport-persistence-bundle-save-bundle"></a>

#### `save_bundle`

```python
save_bundle(b: Bundle, path: str, keep_backup: bool=False) -> None
```

Save a bundle as a .pyreport file (written to a temporary file, verified, then swapped in).

<sub>line 255</sub>

<a id="pyreport-persistence-bundle-write-members"></a>

#### `write_members`

```python
write_members(members: Dict[str, bytes], path: str, keep_backup: bool=False) -> None
```

Compress, write, verify by loading, swap in (safe on a background thread).

*Called from:* [`save_bundle`](#pyreport-persistence-bundle-save-bundle)

<sub>line 260</sub>

<a id="pyreport-persistence-bundle-expect"></a>

#### `_expect`

```python
_expect(cond: bool, message: str) -> None
```

BundleError(*message*) unless *cond*.

*Called from:* [`_load`](#pyreport-persistence-bundle-load), [`_load_outputs`](#pyreport-persistence-bundle-load-outputs)

<sub>line 268</sub>

<a id="pyreport-persistence-bundle-json"></a>

#### `_json`

```python
_json(ar: C.Archive, name: str) -> Any
```

A JSON member of the archive.

*Called from:* [`_load`](#pyreport-persistence-bundle-load)

<sub>line 274</sub>

<a id="pyreport-persistence-bundle-load-bundle"></a>

#### `load_bundle`

```python
load_bundle(path: str) -> Tuple[Bundle, List[str]]
```

Read a ``.pyreport`` file.  Returns the bundle and warnings (damaged caches, id fixes).

*Called from:* [`write_members`](#pyreport-persistence-bundle-write-members)

<sub>line 279</sub>

<a id="pyreport-persistence-bundle-load"></a>

#### `_load`

```python
_load(ar: C.Archive) -> Tuple[Bundle, List[str]]
```

Build a Bundle from an opened archive, checking every member (format version, ids, sizes, JSON shapes);
damaged rebuildable members are dropped with a warning. Returns (bundle, warnings).

*Called from:* [`load_bundle`](#pyreport-persistence-bundle-load-bundle)

<sub>line 292</sub>

<a id="pyreport-persistence-bundle-load-outputs"></a>

#### `_load_outputs`

```python
_load_outputs(ar: C.Archive, dirname: str, b: Bundle) -> None
```

Load one code block's stored outputs (outputs.json and its binary blobs) into the bundle.

*Called from:* [`_load`](#pyreport-persistence-bundle-load)

<sub>line 415</sub>

<a id="pyreport-persistence-bundle-new-bundle"></a>

#### `new_bundle`

```python
new_bundle(meta: Optional[Dict[str, Any]]=None) -> Bundle
```

An empty bundle with a new document holding *meta* as its front matter.

*Called from:* [`nbreport.convert._Converter.__init__`](#nbreport-convert-converter-init)

<sub>line 428</sub>

<a id="mod-pyreport-pictures"></a>

### pyreport.pictures

`python/pyreport/pyreport/pictures.py`

Annotation layers and sketches: the vector model and the one renderer.

A layer is stored per picture in the bundle (``annotations/<asset-id>.json``)
and never changes the original picture::

```text
{"version": 1,
 "crop": [x, y, w, h] | null,                 # in picture pixels
 "shapes": [{"type": "arrow", "points": [[x, y], [x, y]], "color": "#e11d48", "width": 4}, ...]}

```
Shape types: ``arrow line rect ellipse pen`` (outline, ``fill`` optional for
rect/ellipse), ``text`` (``text``, ``size``), ``marker`` (numbered circle,
``n``), ``highlight`` (translucent box), ``blur`` (pixelated box, for
redaction in what is shown and exported; the original stays in the file).

A *sketch* is a blank picture (asset kind ``sketch``) with a layer: the same
editor, storage and renderer.

:func:`draw_shapes` paints with Qt for both the interactive editor and
:func:`composite` (what the document shows and the export writes), so they
always look the same.

| Name | What it does |
|---|---|
| [`LayerError`](#pyreport-pictures-layererror) | An annotation layer is malformed (bad coordinates, unknown shape) or a picture can't be read. |
| [`empty_layer`](#pyreport-pictures-empty-layer) | A new annotation layer: no crop, no shapes. |
| [`_num`](#pyreport-pictures-num) | A coordinate as float; LayerError for anything that isn't a finite number. |
| [`normalize_layer`](#pyreport-pictures-normalize-layer) | Validate a layer (from a file or the editor) and return a clean copy. |
| [`layer_hash`](#pyreport-pictures-layer-hash) | A short hash of a layer's content ("" for none); identifies a rendered version for caching. |
| [`is_empty`](#pyreport-pictures-is-empty) | True if a layer draws nothing (no shapes, no crop). |
| [`next_marker`](#pyreport-pictures-next-marker) | The number for the next numbered marker shape (one more than the highest). |
| [`_app`](#pyreport-pictures-app) | An application for painting (text needs fonts); created offscreen when none exists. |
| [`offscreen_fonts`](#pyreport-pictures-offscreen-fonts) | Qt's offscreen platform finds no fonts on Windows unless pointed at them (text would be boxes). |
| [`draw_shapes`](#pyreport-pictures-draw-shapes) | Paint *shapes* in picture coordinates on *painter* (the caller sets any scaling). |
| [`_pixelate`](#pyreport-pictures-pixelate) | Paint a pixelated copy of *rect* of the source picture (the blur shape, for redaction); grey if there is no source. |
| [`load_image`](#pyreport-pictures-load-image) | Picture bytes as a Qt image (ARGB32); LayerError if Qt can't read them. |
| [`image_png`](#pyreport-pictures-image-png) | A Qt image as PNG bytes. |
| [`composite`](#pyreport-pictures-composite) | The picture as shown: annotations drawn, crop applied (PNG). The original is unchanged. |
| [`blank_png`](#pyreport-pictures-blank-png) | The canvas of a new sketch. |
| [`Compositor`](#pyreport-pictures-compositor) | Caches composited pictures for the open document: (asset id, layer hash) -> PNG. |
| [`Compositor.__init__`](#pyreport-pictures-compositor-init) | An empty cache of rendered pictures. |
| [`Compositor.picture`](#pyreport-pictures-compositor-picture) | (bytes, mime) of a bundle picture as shown: the original if it has no annotations, else the picture with its layer drawn on (cached per layer version, at most ~64 entries). None if the asset doesn't exist. |
| [`Compositor.version`](#pyreport-pictures-compositor-version) | The version key of a picture's annotations (changes when the layer changes). |

<a id="pyreport-pictures-layererror"></a>

#### `LayerError`

```python
class LayerError(ValueError)
```

An annotation layer is malformed (bad coordinates, unknown shape) or a picture can't be read.

<sub>line 37</sub>

<a id="pyreport-pictures-empty-layer"></a>

#### `empty_layer`

```python
empty_layer() -> Dict[str, Any]
```

A new annotation layer: no crop, no shapes.

<sub>line 42</sub>

<a id="pyreport-pictures-num"></a>

#### `_num`

```python
_num(v: Any) -> float
```

A coordinate as float; LayerError for anything that isn't a finite number.

*Called from:* [`normalize_layer`](#pyreport-pictures-normalize-layer)

<sub>line 47</sub>

<a id="pyreport-pictures-normalize-layer"></a>

#### `normalize_layer`

```python
normalize_layer(layer: Any) -> Dict[str, Any]
```

Validate a layer (from a file or the editor) and return a clean copy.

*Called from:* [`nbreport.files.save_annotation`](#nbreport-files-save-annotation), [`nbreport.files.load_annotation`](#nbreport-files-load-annotation), [`pyreport.export.docx_writer.DocxWriter.picture_runs`](#pyreport-export-docx-writer-docxwriter-picture-runs)

<sub>line 54</sub>

<a id="pyreport-pictures-layer-hash"></a>

#### `layer_hash`

```python
layer_hash(layer: Optional[Dict[str, Any]]) -> str
```

A short hash of a layer's content ("" for none); identifies a rendered version for caching.

*Called from:* [`Compositor.picture`](#pyreport-pictures-compositor-picture), [`Compositor.version`](#pyreport-pictures-compositor-version)

<sub>line 98</sub>

<a id="pyreport-pictures-is-empty"></a>

#### `is_empty`

```python
is_empty(layer: Optional[Dict[str, Any]]) -> bool
```

True if a layer draws nothing (no shapes, no crop).

*Called from:* [`nbreport.files.save_annotation`](#nbreport-files-save-annotation), [`composite`](#pyreport-pictures-composite), [`Compositor.picture`](#pyreport-pictures-compositor-picture)

<sub>line 105</sub>

<a id="pyreport-pictures-next-marker"></a>

#### `next_marker`

```python
next_marker(layer: Dict[str, Any]) -> int
```

The number for the next numbered marker shape (one more than the highest).

<sub>line 110</sub>

<a id="pyreport-pictures-app"></a>

#### `_app`

```python
_app()
```

An application for painting (text needs fonts); created offscreen when none exists.

A full QApplication, not a QGuiApplication: widgets made later in the same
process (dialogs) need it, and a bare QGuiApplication cannot be replaced.

*Called from:* [`load_image`](#pyreport-pictures-load-image), [`blank_png`](#pyreport-pictures-blank-png)

<sub>line 117</sub>

<a id="pyreport-pictures-offscreen-fonts"></a>

#### `offscreen_fonts`

```python
offscreen_fonts() -> None
```

Qt's offscreen platform finds no fonts on Windows unless pointed at them (text would be boxes).

*Called from:* [`_app`](#pyreport-pictures-app)

<sub>line 137</sub>

<a id="pyreport-pictures-draw-shapes"></a>

#### `draw_shapes`

```python
draw_shapes(painter, shapes: List[Dict[str, Any]], source=None) -> None
```

Paint *shapes* in picture coordinates on *painter* (the caller sets any scaling).

*source* (a QImage of the picture) is needed for ``blur``.

*Called from:* [`composite`](#pyreport-pictures-composite)

<sub>line 148</sub>

<a id="pyreport-pictures-pixelate"></a>

#### `_pixelate`

```python
_pixelate(painter, source, rect) -> None
```

Paint a pixelated copy of *rect* of the source picture (the blur shape, for redaction); grey if there is no
source.

*Called from:* [`draw_shapes`](#pyreport-pictures-draw-shapes)

<sub>line 231</sub>

<a id="pyreport-pictures-load-image"></a>

#### `load_image`

```python
load_image(data: bytes)
```

Picture bytes as a Qt image (ARGB32); LayerError if Qt can't read them.

*Called from:* [`composite`](#pyreport-pictures-composite)

<sub>line 250</sub>

<a id="pyreport-pictures-image-png"></a>

#### `image_png`

```python
image_png(img) -> bytes
```

A Qt image as PNG bytes.

*Called from:* [`composite`](#pyreport-pictures-composite), [`blank_png`](#pyreport-pictures-blank-png)

<sub>line 261</sub>

<a id="pyreport-pictures-composite"></a>

#### `composite`

```python
composite(data: bytes, layer: Optional[Dict[str, Any]]) -> bytes
```

The picture as shown: annotations drawn, crop applied (PNG). The original is unchanged.

*Called from:* [`nbreport.files.save_annotation`](#nbreport-files-save-annotation), [`pyreport.export.docx_writer.DocxWriter.picture_runs`](#pyreport-export-docx-writer-docxwriter-picture-runs), [`Compositor.picture`](#pyreport-pictures-compositor-picture)

<sub>line 271</sub>

<a id="pyreport-pictures-blank-png"></a>

#### `blank_png`

```python
blank_png(width: int=900, height: int=500, color: str='#ffffff') -> bytes
```

The canvas of a new sketch.

*Called from:* [`nbreport.files.new_sketch`](#nbreport-files-new-sketch)

<sub>line 294</sub>

<a id="pyreport-pictures-compositor"></a>

#### `Compositor`

```python
class Compositor
```

Caches composited pictures for the open document: (asset id, layer hash) -> PNG.

<sub>line 304</sub>

<a id="pyreport-pictures-compositor-init"></a>

#### `Compositor.__init__`

```python
__init__(self)
```

An empty cache of rendered pictures.

*Called from:* [`pyreport.export.docx_writer.ExportError.__init__`](#pyreport-export-docx-writer-exporterror-init)

<sub>line 307</sub>

<a id="pyreport-pictures-compositor-picture"></a>

#### `Compositor.picture`

```python
picture(self, bundle, aid: str) -> Optional[Tuple[bytes, str]]
```

(bytes, mime) of a bundle picture as shown: the original if it has no annotations, else the picture
with its layer drawn on (cached per layer version, at most ~64 entries). None if the asset doesn't
exist.

*Called from:* [`nbreport.__main__.main`](#nbreport-main-main)

<sub>line 311</sub>

<a id="pyreport-pictures-compositor-version"></a>

#### `Compositor.version`

```python
version(self, bundle, aid: str) -> str
```

The version key of a picture's annotations (changes when the layer changes).

<sub>line 332</sub>

---

## VS Code extension

<a id="mod-numbering-js"></a>

### numbering.js

`python/nbreport/vscode-extension/numbering.js`

Numbering of a report notebook, by the same rules as the Word export
(nbreport/convert.py + pyreport/model/structure.py), so the notebook and the
report always agree.  Plain functions, no VS Code: tested with Node.

Numbered things, in document order:
headings                          # Title {#sec:x}            "Section 1.2" (only labelled ones can be referenced)
picture paragraphs                ![Caption](images/a.png){#fig:x}   "Figure n" (numbered with a caption or a label)
display equations                 $$ ... $$ {#eq:x}           "(n)"
code cells with option lines      #| label: fig:x / tbl:x / code:x   "Figure n" / "Table n" / "Listing n"
measurement_table() / sheet()     outputs with a caption are numbered even without a label
figure_grid() / table()           likewise; a grid's pictures are fig:x.a, fig:x.b … ("Figure 3a")
and also have the sub-labels given to figure_grid(labels=...)
markdown tables                   with a paragraph "Table: Caption {#tbl:x}" right before or after
::: appendices                    the level-1 headings after it are "Appendix A", "Appendix B" … (A.1 below)
::: bibliography                  the reference list; the export puts a "References" heading in front of it
when the text before it is not a heading (that heading is numbered too)
::: toc / ::: figures / ::: tables (also [TOC])   the contents and lists of figures and tables: shown from
`lists` ({toc, fig, tbl, code}), like the Word export fills its TOC fields
Citations [@key] / @key (not sec:/fig:/… labels) are numbered [1], [2] … in the order they are first cited.

| Name | What it does |
|---|---|
| [`isLabel`](#numbering-js-islabel) | True if *value* is a cross-reference label: a known prefix (sec, fig, tbl, eq, code), a colon, then letters, digits, _ : . - (not ending in . : -). Same rule as pyreport.model.attrs.is_label. |
| [`attrId`](#numbering-js-attrid) | The id of an attribute block's inside: "#fig:x width=70%" -> "fig:x". |
| [`cellOptions`](#numbering-js-celloptions) | "#\| key: value" lines at the top of a code cell. |
| [`withoutFences`](#numbering-js-withoutfences) | Markdown with fenced code blocks blanked (same length, so positions stay). |
| [`appendixLetter`](#numbering-js-appendixletter) | 1 -> "A", 27 -> "AA" (as Word numbers appendices). |
| [`markdownBlocks`](#numbering-js-markdownblocks) | The numbered blocks of a markdown cell, in order: [{type, level?, label, caption, pos, afterHeading?}]. |
| [`isTable`](#numbering-js-istable) | True if a paragraph is a pipe table (header row and a ---\|--- rule). |
| [`specialOutputs`](#numbering-js-specialoutputs) | nbreport's own outputs of a code cell (measurement table, sheet, grid, table), recognised by their MIME types; captions shown in the notebook are skipped. Each becomes a numbered block like in the export. |
| [`hasPlainOutput`](#numbering-js-hasplainoutput) | True if a code cell has an ordinary output (a plot, text, a DataFrame), which makes the cell a figure/table when it has a label. |
| [`formatText`](#numbering-js-formattext) | A caption format ("Fig. {n}", "Figure {chapter}-{n}") with the number and the chapter filled in. |
| [`kindFromLabel`](#numbering-js-kindfromlabel) | The kind a label numbers ("fig", "tbl", "eq", "code"), or null for section labels and non-labels. |
| [`computeNumbers`](#numbering-js-computenumbers) | Number a notebook the way the Word export does (pyreport.model.structure). *cells*: [{kind: "markdown"\|"code", source, outputs: [{data: {mime: value}}], tags?}]. |
| [`chapter`](#numbering-js-chapter) | The current chapter number as text (the appendix letter after ::: appendices). |
| [`heading1`](#numbering-js-heading1) | Count a level-1 heading the export adds itself ("References" before an automatic reference list) and put it in the contents. |
| [`number`](#numbering-js-number) | Give the next number of *kind* to a block: records "Figure 3" for its label, the cell it is in, and its entry in the list of figures/tables. |
| [`subFigures`](#numbering-js-subfigures) | the pictures of a grid: fig:x.a -> "Figure 3a", and their own labels |
| [`findCitations`](#numbering-js-findcitations) | Citation keys in markdown text, in order: [@a; @b, p. 4] and @a (not labels, not e-mail addresses). |
| [`findCitationSpans`](#numbering-js-findcitationspans) | [{keys, start, end}] of the citations in markdown text (positions of each key: keyRanges). |
| [`keyAt`](#numbering-js-keyat) | The citation key at the start of *s* (trailing . : - removed), or null. |
| [`findRefs`](#numbering-js-findrefs) | Cross-references in markdown text: [{label, form, start, end}] (form: "default" \| "page" \| "number"). Code spans and fenced code are skipped; "@fig:x." does not take the full stop. |
| [`refText`](#numbering-js-reftext) | What a reference shows: "Figure 1", "1" (number form), "Figure 1 (page)". |

<a id="numbering-js-islabel"></a>

#### `isLabel`

```js
isLabel(value)
```

True if *value* is a cross-reference label: a known prefix (sec, fig, tbl, eq, code), a colon, then letters,
digits, _ : . - (not ending in . : -). Same rule as pyreport.model.attrs.is_label.

<sub>line 42</sub>

<a id="numbering-js-attrid"></a>

#### `attrId`

```js
attrId(text)
```

The id of an attribute block's inside: "#fig:x width=70%" -> "fig:x".

*Called from:* [`renderer.js.displayEquationLabels`](#renderer-js-displayequationlabels), [`renderer.js.nbreport`](#renderer-js-nbreport)

<sub>line 48</sub>

<a id="numbering-js-celloptions"></a>

#### `cellOptions`

```js
cellOptions(source)
```

"#| key: value" lines at the top of a code cell.

<sub>line 54</sub>

<a id="numbering-js-withoutfences"></a>

#### `withoutFences`

```js
withoutFences(text)
```

Markdown with fenced code blocks blanked (same length, so positions stay).

<sub>line 65</sub>

<a id="numbering-js-appendixletter"></a>

#### `appendixLetter`

```js
appendixLetter(k)
```

1 -> "A", 27 -> "AA" (as Word numbers appendices).

<sub>line 70</sub>

<a id="numbering-js-markdownblocks"></a>

#### `markdownBlocks`

```js
markdownBlocks(text)
```

The numbered blocks of a markdown cell, in order: [{type, level?, label, caption, pos, afterHeading?}].

<sub>line 76</sub>

<a id="numbering-js-istable"></a>

#### `isTable`

```js
isTable(t)
```

True if a paragraph is a pipe table (header row and a ---|--- rule).

<sub>line 118</sub>

<a id="numbering-js-specialoutputs"></a>

#### `specialOutputs`

```js
specialOutputs(cell)
```

nbreport's own outputs of a code cell (measurement table, sheet, grid, table), recognised by their MIME types;
captions shown in the notebook are skipped. Each becomes a numbered block like in the export.

<sub>line 143</sub>

<a id="numbering-js-hasplainoutput"></a>

#### `hasPlainOutput`

```js
hasPlainOutput(cell)
```

True if a code cell has an ordinary output (a plot, text, a DataFrame), which makes the cell a figure/table when
it has a label.

<sub>line 159</sub>

<a id="numbering-js-formattext"></a>

#### `formatText`

```js
formatText(fmt, n, chapter)
```

A caption format ("Fig. {n}", "Figure {chapter}-{n}") with the number and the chapter filled in.

<sub>line 164</sub>

<a id="numbering-js-kindfromlabel"></a>

#### `kindFromLabel`

```js
kindFromLabel(label)
```

The kind a label numbers ("fig", "tbl", "eq", "code"), or null for section labels and non-labels.

<sub>line 169</sub>

<a id="numbering-js-computenumbers"></a>

#### `computeNumbers`

```js
computeNumbers(cells, numbering)
```

Number a notebook the way the Word export does (pyreport.model.structure). *cells*: [{kind: "markdown"|"code",
source, outputs: [{data: {mime: value}}], tags?}].

Returns {labels: {label: {text, number, kind, kindName, caption, cell}}, cells: [[label, ...] per cell],
citations: {key: number in order of first use}, lists: {toc: [{level, number, text, appendix, label}],
fig: [{text, label}], tbl: [...], code: [...]}}. Headings, appendices (::: appendices), figures, tables,
equations and listings are numbered; a "References" heading is counted where the export adds one.
*numbering* (from the report's template profile, as `python -m nbreport references --json` gives it):
{formats: {fig: "Fig. {n}", ...}, chapters: true for "Figure 2.1"}; the default words without it.

*Called from:* [`extension.js.activate`](#extension-js-activate), [`extension.js.update`](#extension-js-update)

<sub>line 186</sub>

<a id="numbering-js-chapter"></a>

#### `chapter`

```js
chapter()
```

The current chapter number as text (the appendix letter after ::: appendices).

<sub>line 195</sub>

<a id="numbering-js-heading1"></a>

#### `heading1`

```js
heading1(title)
```

Count a level-1 heading the export adds itself ("References" before an automatic reference list) and put it
in the contents.

<sub>line 205</sub>

<a id="numbering-js-number"></a>

#### `number`

```js
number(kind, label, caption, index)
```

Give the next number of *kind* to a block: records "Figure 3" for its label, the cell it is in, and its
entry in the list of figures/tables.

<sub>line 216</sub>

<a id="numbering-js-subfigures"></a>

#### `subFigures`

```js
subFigures(label, spec, numbered, index)
```

the pictures of a grid: fig:x.a -> "Figure 3a", and their own labels

<sub>line 230</sub>

<a id="numbering-js-findcitations"></a>

#### `findCitations`

```js
findCitations(text)
```

Citation keys in markdown text, in order: [@a; @b, p. 4] and @a (not labels, not e-mail addresses).

<sub>line 343</sub>

<a id="numbering-js-findcitationspans"></a>

#### `findCitationSpans`

```js
findCitationSpans(text)
```

[{keys, start, end}] of the citations in markdown text (positions of each key: keyRanges).

*Called from:* [`extension.js.update`](#extension-js-update)

<sub>line 348</sub>

<a id="numbering-js-keyat"></a>

#### `keyAt`

```js
keyAt(s)
```

The citation key at the start of *s* (trailing . : - removed), or null.

*Called from:* [`renderer.js.cite`](#renderer-js-cite), [`renderer.js.citeGroup`](#renderer-js-citegroup)

<sub>line 354</sub>

<a id="numbering-js-findrefs"></a>

#### `findRefs`

```js
findRefs(text)
```

Cross-references in markdown text: [{label, form, start, end}] (form: "default" | "page" | "number").
Code spans and fenced code are skipped; "@fig:x." does not take the full stop.

*Called from:* [`extension.js.update`](#extension-js-update)

<sub>line 387</sub>

<a id="numbering-js-reftext"></a>

#### `refText`

```js
refText(info, form)
```

What a reference shows: "Figure 1", "1" (number form), "Figure 1 (page)".

<sub>line 405</sub>

<a id="mod-extension-js"></a>

### extension.js

`python/nbreport/vscode-extension/extension.js`

nbreport references for VS Code: live numbers for @fig:x / @tbl:x / @sec:x / @eq:x / @code:x in notebooks.

The extension host reads the whole notebook, numbers it (numbering.js, the
export's rules) and sends the numbers to the Markdown renderer (renderer.js),
which shows "Figure 1" for @fig:setup.  It also completes labels after "@",
marks references to labels that do not exist, and shows each cell's numbers
in the cell's status bar.

Citations [@key] / @key are numbered [1], [2] … and checked against the
report's reference list, which Python reads (python -m nbreport references:
the front matter's references:, or references.yaml / .bib next to the
notebook).  The list is read again when the front matter or a reference
file changes.

| Name | What it does |
|---|---|
| [`cellsOf`](#extension-js-cellsof) | The cells as plain data for numbering.js. |
| [`frontText`](#extension-js-fronttext) | The front matter: the raw cell at the top that starts with "---" (as typed, maybe unsaved). |
| [`activate`](#extension-js-activate) | Called by VS Code when a notebook opens: creates the renderer messaging channel, the diagnostics collection, the reference-file watcher, the @ completion provider and the cell status bar provider, and subscribes to notebook open/change/close/save events. Every change re-numbers the notebook (update), debounced by later(). |
| [`isReport`](#extension-js-isreport) | True for Jupyter notebooks (every .ipynb is treated as a report). |
| [`numberingOf`](#extension-js-numberingof) | The caption words and chapter numbering of the report's template profile (read with the reference list). |
| [`loadReferences`](#extension-js-loadreferences) | Read the reference list with Python (again if *force* or the front matter changed). |
| [`update`](#extension-js-update) | Re-number a notebook and push the result everywhere: computeNumbers() on its cells; labels, citations (numbered, checked against the reference list), the bibliography and the lists are sent to the renderer of each editor showing it; warnings for references to labels that don't exist and citations not in the list; problems with the reference list on the front matter; the status bar is refreshed. |
| [`referenceFileChanged`](#extension-js-referencefilechanged) | A reference file changed: read the lists of the reports that use it (or sit next to it) again. |
| [`later`](#extension-js-later) | Update a notebook 250 ms after the last change (typing doesn't re-number on every key). |
| [`deactivate`](#extension-js-deactivate) | Called by VS Code when the extension stops; nothing to clean up (subscriptions are disposed by VS Code). |

<a id="extension-js-cellsof"></a>

#### `cellsOf`

```js
cellsOf(notebook)
```

The cells as plain data for numbering.js.

*Called from:* [`activate`](#extension-js-activate), [`update`](#extension-js-update)

<sub>line 28</sub>

<a id="extension-js-fronttext"></a>

#### `frontText`

```js
frontText(notebook)
```

The front matter: the raw cell at the top that starts with "---" (as typed, maybe unsaved).

*Called from:* [`loadReferences`](#extension-js-loadreferences)

<sub>line 52</sub>

<a id="extension-js-activate"></a>

#### `activate`

```js
activate(context)
```

Called by VS Code when a notebook opens: creates the renderer messaging channel, the diagnostics collection, the
reference-file watcher, the @ completion provider and the cell status bar provider, and subscribes to notebook
open/change/close/save events. Every change re-numbers the notebook (update), debounced by later().

<sub>line 67</sub>

<a id="extension-js-isreport"></a>

#### `isReport`

```js
isReport(nb)
```

True for Jupyter notebooks (every .ipynb is treated as a report).

*Called from:* [`loadReferences`](#extension-js-loadreferences), [`update`](#extension-js-update), [`referenceFileChanged`](#extension-js-referencefilechanged), [`later`](#extension-js-later)

<sub>line 78</sub>

<a id="extension-js-numberingof"></a>

#### `numberingOf`

```js
numberingOf(notebook)
```

The caption words and chapter numbering of the report's template profile (read with the reference list).

*Called from:* [`activate`](#extension-js-activate), [`update`](#extension-js-update)

<sub>line 81</sub>

<a id="extension-js-loadreferences"></a>

#### `loadReferences`

```js
loadReferences(notebook, force)
```

Read the reference list with Python (again if *force* or the front matter changed).

*Called from:* [`update`](#extension-js-update), [`referenceFileChanged`](#extension-js-referencefilechanged)

<sub>line 84</sub>

<a id="extension-js-update"></a>

#### `update`

```js
update(notebook, fromLoad)
```

Re-number a notebook and push the result everywhere: computeNumbers() on its cells; labels, citations
(numbered, checked against the reference list), the bibliography and the lists are sent to the renderer of
each editor showing it; warnings for references to labels that don't exist and citations not in the list;
problems with the reference list on the front matter; the status bar is refreshed.

*Called from:* [`activate`](#extension-js-activate), [`loadReferences`](#extension-js-loadreferences), [`later`](#extension-js-later)

<sub>line 137</sub>

<a id="extension-js-referencefilechanged"></a>

#### `referenceFileChanged`

```js
referenceFileChanged(uri)
```

A reference file changed: read the lists of the reports that use it (or sit next to it) again.

*Called from:* [`activate`](#extension-js-activate)

<sub>line 219</sub>

<a id="extension-js-later"></a>

#### `later`

```js
later(notebook)
```

Update a notebook 250 ms after the last change (typing doesn't re-number on every key).

*Called from:* [`activate`](#extension-js-activate)

<sub>line 233</sub>

<a id="extension-js-deactivate"></a>

#### `deactivate`

```js
deactivate()
```

Called by VS Code when the extension stops; nothing to clean up (subscriptions are disposed by VS Code).

<sub>line 323</sub>

<a id="mod-renderer-js"></a>

### renderer.js

`python/nbreport/vscode-extension/renderer.js`

Extends VS Code's Markdown renderer for notebook cells (markdown-it):

See @fig:setup        ->  See Figure 1          (red when the label does not exist)
@eq:x[number]         ->  1
![Caption](a.png){#fig:x width=70%}   ->  the picture, 70% wide, with "Figure 1: Caption" under it
# Title {#sec:intro}  ->  the heading, with its label shown small instead of "{#sec:intro}"
==important==         ->  highlighted text
Table: Caption {#tbl:x}  (a paragraph right before or after a table)  ->  "Table 1: Caption"
[@ds-amp; @iec61000, p. 4]  ->  [1], [2, p. 4]      (red when the key is not in the reference list)
::: bibliography / :::   ->  the numbered reference list
::: appendices / :::     ->  a divider: the level-1 headings after it are Appendix A, B …
::: toc / ::: figures / ::: tables (with :::), or [TOC]  ->  the live contents / list of figures / of tables

<nbr-cap> also works in code-cell outputs: nbreport shows "#| caption:" lines
under the outputs with one, so they get the live number too.

Numbers come from the extension (extension.js), which reads the whole notebook.
References are small custom elements, so they update in place whenever the
numbers change (cells are not re-rendered for that).  In an untrusted folder
VS Code removes custom elements and the text stays "@fig:setup".

| Name | What it does |
|---|---|
| [`textFor`](#renderer-js-textfor) | The text for a reference to *label* in *form* ("Figure 1", only the number, or a page reference), or null if the label isn't known (yet). |
| [`report`](#renderer-js-report) | Tell the extension (50 ms later, once per batch) what the live elements now show; used by the extension's tests. |
| [`NbrRef`](#renderer-js-nbrref) | <nbr-ref label=... form=...>: a cross-reference. Shows "Figure 1" from the latest numbers, red with a tooltip when the label doesn't exist; updates in place when the numbers change. |
| [`NbrRef.connectedCallback`](#renderer-js-nbrref-connectedcallback) | Called by the browser when the element is put on the page: register it for updates and draw it. |
| [`NbrRef.disconnectedCallback`](#renderer-js-nbrref-disconnectedcallback) | Called by the browser when the element is removed: stop updating it. |
| [`NbrRef.update`](#renderer-js-nbrref-update) | Show the reference's current text (or @label, red once numbers are known and the label is missing). |
| [`NbrCap`](#renderer-js-nbrcap) | <nbr-cap label=...>: the "Figure 2: " in front of a caption (figures, tables, and the captions nbreport shows under code-cell outputs); data-fallback is shown until the numbers arrive. |
| [`NbrCap.connectedCallback`](#renderer-js-nbrcap-connectedcallback) | Register for updates and draw. |
| [`NbrCap.disconnectedCallback`](#renderer-js-nbrcap-disconnectedcallback) | Stop updating. |
| [`NbrCap.update`](#renderer-js-nbrcap-update) | Show "Figure 2: " for the label, or the fallback text. |
| [`NbrCite`](#renderer-js-nbrcite) | [@a; @b, p. 4] -> "[1], [2, p. 4]"; @a -> "Smith [1]" (as in the Word export). |
| [`NbrCite.connectedCallback`](#renderer-js-nbrcite-connectedcallback) | Register for updates and draw. |
| [`NbrCite.disconnectedCallback`](#renderer-js-nbrcite-disconnectedcallback) | Stop updating. |
| [`NbrCite.update`](#renderer-js-nbrcite-update) | Show the citation's numbers ([1], [2, p. 4]; author first for in-text citations), red when a key isn't in the reference list; the tooltip shows each reference. |
| [`NbrBib`](#renderer-js-nbrbib) | ::: bibliography — the cited references, numbered. |
| [`NbrBib.connectedCallback`](#renderer-js-nbrbib-connectedcallback) | Register for updates and draw. |
| [`NbrBib.disconnectedCallback`](#renderer-js-nbrbib-disconnectedcallback) | Stop updating. |
| [`NbrBib.update`](#renderer-js-nbrbib-update) | Show the numbered list of cited references (missing ones marked), or a hint if nothing is cited. |
| [`NbrList`](#renderer-js-nbrlist) | ::: toc / figures / tables — the entries as the Word export writes them (Word adds the page numbers). |
| [`NbrList.connectedCallback`](#renderer-js-nbrlist-connectedcallback) | Register for updates and draw. |
| [`NbrList.disconnectedCallback`](#renderer-js-nbrlist-disconnectedcallback) | Stop updating. |
| [`NbrList.update`](#renderer-js-nbrlist-update) | Show the contents (headings up to *levels*, indented, with their numbers; "Appendix A" for appendices) or the list of figures/tables/listings, with its title (heading attribute; "" for none). |
| [`NbrEqno`](#renderer-js-nbreqno) | <nbr-eqno label=...>: the live "(1)" at the right of a labelled display equation. |
| [`NbrEqno.connectedCallback`](#renderer-js-nbreqno-connectedcallback) | Register for updates and draw. |
| [`NbrEqno.disconnectedCallback`](#renderer-js-nbreqno-disconnectedcallback) | Stop updating. |
| [`NbrEqno.update`](#renderer-js-nbreqno-update) | Show "(1)", or the label until the numbers arrive. |
| [`displayEquationLabels`](#renderer-js-displayequationlabels) | "$$ ... $$ {#eq:x}" -> "$$ ... $$" on its own, then a "::: nbr-eqno eq:x" line. VS Code's math only takes a display equation whose closing $$ ends the line; with the label after it, KaTeX got "$$ {#eq:x}" as inline math and failed ("Can't use function '$' in math mode"). Fenced code is left alone. Exported for the tests. |
| [`define`](#renderer-js-define) | Register the custom elements (nbr-list, nbr-ref, nbr-cap, nbr-cite, nbr-bib, nbr-eqno) once. |
| [`styles`](#renderer-js-styles) | Add the extension's CSS as a <template class="markdown-style">, which VS Code copies into every Markdown cell. |
| [`escapeHtml`](#renderer-js-escapehtml) | Text made safe for HTML (& < > " '). |
| [`attrId`](#renderer-js-attrid) | The id in an attribute block's inside ("#fig:x width=70%" -> "fig:x"), or null. |
| [`attrValue`](#renderer-js-attrvalue) | The value of key=value (or key="value") in an attribute block's inside, or null. |
| [`nbreport`](#renderer-js-nbreport) | markdown-it plugin: references, picture captions, label attributes. |
| [`ref`](#renderer-js-ref) | @label (not in "mail@x"), with an optional [number] / [page] form |
| [`bracketRef`](#renderer-js-bracketref) | [@label] |
| [`highlight`](#renderer-js-highlight) | ==highlighted== (not "a == b", not "===") |
| [`keyAt`](#renderer-js-keyat) | The citation key or label at the start of *text* (trailing . : - removed), or null. |
| [`cite`](#renderer-js-cite) | @key (a citation: not a label, not "mail@x") |
| [`citeGroup`](#renderer-js-citegroup) | [@a; @b, p. 4] |
| [`directiveHtml`](#renderer-js-directivehtml) | ::: toc / figures / tables / bibliography / appendices / pagebreak … ":::" — parsed like the export does (markdown-it's container rule): the opening line may follow text directly, have more colons (::::) and up to 3 spaces of indent; it ends at the next line of only colons (as many or more). These directives hold nothing: lines between the opener and the closer are shown as normal text, as the export keeps them. |
| [`lineAt`](#renderer-js-lineat) | The text of line *n* of a markdown-it block state, without its indentation. |
| [`directiveBlock`](#renderer-js-directiveblock) | markdown-it block rule for ::: toc / figures / tables / bibliography / appendices / pagebreak (registered before "fence"; it may interrupt a paragraph). Emits the live element and skips to the closing ::: (lines in between are rendered as normal Markdown); without a closer only the opening line is used. Other directives (figure, grid ...) are left alone. |
| [`activate`](#renderer-js-activate) | Called by VS Code when the renderer loads: defines the elements and styles, connects messaging (the extension sends {type: "numbers", labels, citations, bibliography, lists}; every live element updates) and extends VS Code's Markdown renderer with the nbreport plugin, then says "ready" so the extension sends the numbers. |

<a id="renderer-js-textfor"></a>

#### `textFor`

```js
textFor(label, form)
```

The text for a reference to *label* in *form* ("Figure 1", only the number, or a page reference), or null if the
label isn't known (yet).

*Called from:* [`NbrRef.update`](#renderer-js-nbrref-update), [`NbrCap.update`](#renderer-js-nbrcap-update), [`NbrEqno.update`](#renderer-js-nbreqno-update), [`nbreport`](#renderer-js-nbreport)

<sub>line 38</sub>

<a id="renderer-js-report"></a>

#### `report`

```js
report()
```

Tell the extension (50 ms later, once per batch) what the live elements now show; used by the extension's tests.

*Called from:* [`NbrRef.update`](#renderer-js-nbrref-update), [`NbrCap.update`](#renderer-js-nbrcap-update), [`NbrCite.update`](#renderer-js-nbrcite-update), [`NbrBib.update`](#renderer-js-nbrbib-update), [`NbrList.update`](#renderer-js-nbrlist-update), [`NbrEqno.update`](#renderer-js-nbreqno-update), [`activate`](#renderer-js-activate)

<sub>line 49</sub>

<a id="renderer-js-nbrref"></a>

#### `NbrRef`

```js
class NbrRef extends HTMLElement
```

<nbr-ref label=... form=...>: a cross-reference. Shows "Figure 1" from the latest numbers, red with a tooltip
when the label doesn't exist; updates in place when the numbers change.

<sub>line 64</sub>

<a id="renderer-js-nbrref-connectedcallback"></a>

#### `NbrRef.connectedCallback`

```js
connectedCallback()
```

Called by the browser when the element is put on the page: register it for updates and draw it.

<sub>line 66</sub>

<a id="renderer-js-nbrref-disconnectedcallback"></a>

#### `NbrRef.disconnectedCallback`

```js
disconnectedCallback()
```

Called by the browser when the element is removed: stop updating it.

<sub>line 68</sub>

<a id="renderer-js-nbrref-update"></a>

#### `NbrRef.update`

```js
update()
```

Show the reference's current text (or @label, red once numbers are known and the label is missing).

*Called from:* [`activate`](#renderer-js-activate)

<sub>line 70</sub>

<a id="renderer-js-nbrcap"></a>

#### `NbrCap`

```js
class NbrCap extends HTMLElement
```

<nbr-cap label=...>: the "Figure 2: " in front of a caption (figures, tables, and the captions nbreport shows
under code-cell outputs); data-fallback is shown until the numbers arrive.

<sub>line 91</sub>

<a id="renderer-js-nbrcap-connectedcallback"></a>

#### `NbrCap.connectedCallback`

```js
connectedCallback()
```

Register for updates and draw.

<sub>line 93</sub>

<a id="renderer-js-nbrcap-disconnectedcallback"></a>

#### `NbrCap.disconnectedCallback`

```js
disconnectedCallback()
```

Stop updating.

<sub>line 95</sub>

<a id="renderer-js-nbrcap-update"></a>

#### `NbrCap.update`

```js
update()
```

Show "Figure 2: " for the label, or the fallback text.

*Called from:* [`activate`](#renderer-js-activate)

<sub>line 97</sub>

<a id="renderer-js-nbrcite"></a>

#### `NbrCite`

```js
class NbrCite extends HTMLElement
```

[@a; @b, p. 4] -> "[1], [2, p. 4]"; @a -> "Smith [1]" (as in the Word export).

<sub>line 105</sub>

<a id="renderer-js-nbrcite-connectedcallback"></a>

#### `NbrCite.connectedCallback`

```js
connectedCallback()
```

Register for updates and draw.

<sub>line 107</sub>

<a id="renderer-js-nbrcite-disconnectedcallback"></a>

#### `NbrCite.disconnectedCallback`

```js
disconnectedCallback()
```

Stop updating.

<sub>line 109</sub>

<a id="renderer-js-nbrcite-update"></a>

#### `NbrCite.update`

```js
update()
```

Show the citation's numbers ([1], [2, p. 4]; author first for in-text citations), red when a key isn't in
the reference list; the tooltip shows each reference.

*Called from:* [`activate`](#renderer-js-activate)

<sub>line 114</sub>

<a id="renderer-js-nbrbib"></a>

#### `NbrBib`

```js
class NbrBib extends HTMLElement
```

::: bibliography — the cited references, numbered.

<sub>line 136</sub>

<a id="renderer-js-nbrbib-connectedcallback"></a>

#### `NbrBib.connectedCallback`

```js
connectedCallback()
```

Register for updates and draw.

<sub>line 138</sub>

<a id="renderer-js-nbrbib-disconnectedcallback"></a>

#### `NbrBib.disconnectedCallback`

```js
disconnectedCallback()
```

Stop updating.

<sub>line 140</sub>

<a id="renderer-js-nbrbib-update"></a>

#### `NbrBib.update`

```js
update()
```

Show the numbered list of cited references (missing ones marked), or a hint if nothing is cited.

*Called from:* [`activate`](#renderer-js-activate)

<sub>line 142</sub>

<a id="renderer-js-nbrlist"></a>

#### `NbrList`

```js
class NbrList extends HTMLElement
```

::: toc / figures / tables — the entries as the Word export writes them (Word adds the page numbers).

<sub>line 152</sub>

<a id="renderer-js-nbrlist-connectedcallback"></a>

#### `NbrList.connectedCallback`

```js
connectedCallback()
```

Register for updates and draw.

<sub>line 154</sub>

<a id="renderer-js-nbrlist-disconnectedcallback"></a>

#### `NbrList.disconnectedCallback`

```js
disconnectedCallback()
```

Stop updating.

<sub>line 156</sub>

<a id="renderer-js-nbrlist-update"></a>

#### `NbrList.update`

```js
update()
```

Show the contents (headings up to *levels*, indented, with their numbers; "Appendix A" for appendices) or
the list of figures/tables/listings, with its title (heading attribute; "" for none).

*Called from:* [`activate`](#renderer-js-activate)

<sub>line 161</sub>

<a id="renderer-js-nbreqno"></a>

#### `NbrEqno`

```js
class NbrEqno extends HTMLElement
```

<nbr-eqno label=...>: the live "(1)" at the right of a labelled display equation.

<sub>line 183</sub>

<a id="renderer-js-nbreqno-connectedcallback"></a>

#### `NbrEqno.connectedCallback`

```js
connectedCallback()
```

Register for updates and draw.

<sub>line 185</sub>

<a id="renderer-js-nbreqno-disconnectedcallback"></a>

#### `NbrEqno.disconnectedCallback`

```js
disconnectedCallback()
```

Stop updating.

<sub>line 187</sub>

<a id="renderer-js-nbreqno-update"></a>

#### `NbrEqno.update`

```js
update()
```

Show "(1)", or the label until the numbers arrive.

*Called from:* [`activate`](#renderer-js-activate)

<sub>line 189</sub>

<a id="renderer-js-displayequationlabels"></a>

#### `displayEquationLabels`

```js
displayEquationLabels(src)
```

"$$ ... $$ {#eq:x}" -> "$$ ... $$" on its own, then a "::: nbr-eqno eq:x" line. VS Code's math only takes a
display equation whose closing $$ ends the line; with the label after it, KaTeX got "$$ {#eq:x}" as inline math
and failed ("Can't use function '$' in math mode"). Fenced code is left alone. Exported for the tests.

*Called from:* [`nbreport`](#renderer-js-nbreport)

<sub>line 202</sub>

<a id="renderer-js-define"></a>

#### `define`

```js
define()
```

Register the custom elements (nbr-list, nbr-ref, nbr-cap, nbr-cite, nbr-bib, nbr-eqno) once.

*Called from:* [`activate`](#renderer-js-activate)

<sub>line 214</sub>

<a id="renderer-js-styles"></a>

#### `styles`

```js
styles()
```

Add the extension's CSS as a <template class="markdown-style">, which VS Code copies into every Markdown cell.

*Called from:* [`activate`](#renderer-js-activate)

<sub>line 226</sub>

<a id="renderer-js-escapehtml"></a>

#### `escapeHtml`

```js
escapeHtml(s)
```

Text made safe for HTML (& < > " ').

*Called from:* [`nbreport`](#renderer-js-nbreport)

<sub>line 265</sub>

<a id="renderer-js-attrid"></a>

#### `attrId`

```js
attrId(text)
```

The id in an attribute block's inside ("#fig:x width=70%" -> "fig:x"), or null.

*Called from:* [`displayEquationLabels`](#renderer-js-displayequationlabels), [`nbreport`](#renderer-js-nbreport)

<sub>line 268</sub>

<a id="renderer-js-attrvalue"></a>

#### `attrValue`

```js
attrValue(text, key)
```

The value of key=value (or key="value") in an attribute block's inside, or null.

*Called from:* [`nbreport`](#renderer-js-nbreport), [`directiveHtml`](#renderer-js-directivehtml)

<sub>line 274</sub>

<a id="renderer-js-nbreport"></a>

#### `nbreport`

```js
nbreport(md)
```

markdown-it plugin: references, picture captions, label attributes.

<sub>line 280</sub>

<a id="renderer-js-ref"></a>

#### `ref`

```js
ref(state, silent)
```

@label (not in "mail@x"), with an optional [number] / [page] form

<sub>line 282</sub>

<a id="renderer-js-bracketref"></a>

#### `bracketRef`

```js
bracketRef(state, silent)
```

[@label]

<sub>line 301</sub>

<a id="renderer-js-highlight"></a>

#### `highlight`

```js
highlight(state, silent)
```

==highlighted== (not "a == b", not "===")

<sub>line 314</sub>

<a id="renderer-js-keyat"></a>

#### `keyAt`

```js
keyAt(text)
```

The citation key or label at the start of *text* (trailing . : - removed), or null.

*Called from:* [`cite`](#renderer-js-cite), [`citeGroup`](#renderer-js-citegroup)

<sub>line 340</sub>

<a id="renderer-js-cite"></a>

#### `cite`

```js
cite(state, silent)
```

@key (a citation: not a label, not "mail@x")

<sub>line 342</sub>

<a id="renderer-js-citegroup"></a>

#### `citeGroup`

```js
citeGroup(state, silent)
```

[@a; @b, p. 4]

<sub>line 356</sub>

<a id="renderer-js-directivehtml"></a>

#### `directiveHtml`

```js
directiveHtml(name, rest)
```

::: toc / figures / tables / bibliography / appendices / pagebreak … ":::" — parsed like the export does
(markdown-it's container rule): the opening line may follow text directly, have more colons (::::) and up
to 3 spaces of indent; it ends at the next line of only colons (as many or more). These directives hold
nothing: lines between the opener and the closer are shown as normal text, as the export keeps them.

*Called from:* [`directiveBlock`](#renderer-js-directiveblock)

<sub>line 392</sub>

<a id="renderer-js-lineat"></a>

#### `lineAt`

```js
lineAt(state, n)
```

The text of line *n* of a markdown-it block state, without its indentation.

*Called from:* [`directiveBlock`](#renderer-js-directiveblock)

<sub>line 407</sub>

<a id="renderer-js-directiveblock"></a>

#### `directiveBlock`

```js
directiveBlock(state, startLine, endLine, silent)
```

markdown-it block rule for ::: toc / figures / tables / bibliography / appendices / pagebreak (registered
before "fence"; it may interrupt a paragraph). Emits the live element and skips to the closing ::: (lines in
between are rendered as normal Markdown); without a closer only the opening line is used. Other directives
(figure, grid ...) are left alone.

<sub>line 416</sub>

<a id="renderer-js-activate"></a>

#### `activate`

```js
activate(ctx)
```

Called by VS Code when the renderer loads: defines the elements and styles, connects messaging (the extension
sends {type: "numbers", labels, citations, bibliography, lists}; every live element updates) and extends VS
Code's Markdown renderer with the nbreport plugin, then says "ready" so the extension sends the numbers.

<sub>line 538</sub>

---

## Not covered

- `pyreport/sheets.py, pyreport/app/workbooks.py, pyreport/export/excel_charts.py`: Excel ranges and charts (`sheet()`, `read_range()`); to be replaced by xlwings.
- `pyreport/gui/*, pyreport/kernel/*, pyreport/app/* (other than workbooks), shared/pyshared/*`: the PyReport desktop application. nbreport uses only `AnnotateDialog` (the picture annotation window, `python -m nbreport annotate`) and `kernel.session.code_hash` (a hash of a cell's code).
