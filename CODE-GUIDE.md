# How the code works: nbreport and the VS Code extension

This guide explains every part of **nbreport** (Python) and the **nbreport references** VS Code extension (JavaScript), how they fit together, and where to change things. It assumes you know Python; the JavaScript parts are explained line by line where it matters.

Two more documents go with it: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) (how the parts interact, with the real data passed between them) and [docs/REFERENCE.md](docs/REFERENCE.md) (every function, generated from the code).

## The big picture

```
                    VS Code
 ┌──────────────────────────────────────────────────────────────┐
 │ report.ipynb (Jupyter notebook)                              │
 │   Markdown cells ── drawn by VS Code's Markdown renderer ◄───┼── renderer.js   (extension:
 │   code cells ────── run in the Python kernel (ipykernel)     │                  shows @fig:x as
 │                       │                                      │                  "Figure 1")
 │   tasks (Ctrl+Shift+B) ──► python -m nbreport …              │   extension.js  (numbers, @ completion,
 └───────────────────────┼──────────────────────────────────────┘                  warnings, status bar)
                         │                                           numbering.js  (the numbering rules)
          in the kernel: │ from nbreport import picture, annotate, add_data,
                         │                      measurement_table, sheet, export_report
                         ▼
 nbreport (Python) ──────────────────────────────────────────────────────────────
   inputs.py    pictures from the clipboard/files, annotate(), add_data()
   figures.py   captions in the notebook, figure_grid(), table(), read_range()
   __init__.py  measurement_table(), sheet(), export_report()   (what a notebook imports)
   convert.py   notebook  ──►  PyReport document (Markdown + pictures + outputs + workbooks)
   export.py    PyReport document  ──►  report.docx (+ PDF through Word)
   files.py     annotation files, sketches, pasted pictures, pack/unpack, new report, VS Code files
   template.py  the starter notebook, tasks.json, settings.json
   vsix.py      packaging/installing the extension
   __main__.py  the command line: python -m nbreport new|export|paste|add-data|annotate|…
                         │
                         ▼  reused unchanged
 pyreport ── Markdown parser · Word export · annotation editor · Excel reading · measurement verdicts
```

The key idea: **nbreport does not have its own Word export.** It turns the notebook into the same kind of document PyReport edits, and hands that to PyReport's export, which already handles the template, captions, cross-references, equations, tables and PDF. nbreport is the bridge between Jupyter notebooks and PyReport; the extension makes the notebook show the same numbers the export will produce.

## A report folder

```
my-report/
    report.ipynb
    images/       setup.png, setup.orig.png (original), setup.annot.json (shapes)
    data/         CSV, Excel, Touchstone files
    .vscode/
        settings.json   python.defaultInterpreterPath (the Python with nbreport) + paste settings
        tasks.json      Annotate picture, Export report (Word), Pack report, …
```

Everything is referenced **relative to the notebook**. VS Code starts the kernel in the notebook's folder (`jupyter.notebookFileRoot` = `${fileDirname}`), so `data/run3.csv` works in code, and the export resolves paths against the notebook's folder.

---

# Part 1: nbreport (Python)

## `nbreport/__init__.py` — what a notebook imports

```python
from nbreport import add_data, annotate, export_report, measurement_table, picture, sheet
```

`picture`, `annotate` and `add_data` come from `inputs.py` (re-exported here). The rest is defined in this file.

### How outputs carry extra data: MIME bundles

Jupyter shows an object by calling its `_repr_mimebundle_()`, which returns a dict of formats: `{"text/html": "...", "text/plain": "..."}`. VS Code shows the best one it understands. nbreport adds **its own format** to the bundle, which VS Code ignores but which is saved in the notebook:

| Object | Shown in VS Code | Extra format saved in the notebook |
|---|---|---|
| `MeasurementTable` | HTML table with green PASS / red FAIL | `application/vnd.nbreport.measurement+json`: `{columns, rows, roles, tested_by, …}` |
| `SheetFigure` | HTML table of the range (or the chart picture) | `application/vnd.nbreport.sheet+json`: `{path, range, chart, as}` |
| `FigureGrid` | CSS grid of the pictures with (a), (b) … sub-captions | `application/vnd.nbreport.grid+json`: `{cols, images: [{path` or `format, data` (base64)`, caption, label}]}` |
| `Table` | HTML table | `application/vnd.nbreport.table+json`: `{columns, rows}` (all text) |
| `Caption` | "Figure 2: caption" under/above the output | `application/vnd.nbreport.caption+json`: `{label, caption}`; **ignored** by the export and the numbering |

At export, `convert.py` looks for these formats and creates a real measurement table or sheet figure instead of a plain output. This is how a code cell becomes a Word measurement table with shading.

### `measurement_table(df, roles=None, **signoff)`

1. Takes a DataFrame (or a list `[header, *rows]`); converts every value to text (`_fmt`: floats with up to 6 significant digits; `None`/NaN become empty).
2. A DataFrame with a meaningful index (not 0, 1, 2 …) gets the index as a first "Parameter" column (`_default_index`).
3. Column **roles** (label, unit, min, nom, max, measured, result, note) are guessed from the column names by PyReport's `guess_roles` (min/lower/LSL, max/upper/USL, measured/value/actual, …), or given.
4. If there is no Result column, one is added.
5. `MeasurementTable.__init__` computes each row's verdict with PyReport's `verdict_of` (PASS when min ≤ measured ≤ max, either bound optional), the counts and the overall verdict.
6. `_repr_mimebundle_` builds the HTML (CSS classes `nbr-pass`, `nbr-fail`, `nbr-mfail` in `_CSS`) and adds the measurement format.

### `sheet(path, range=None, chart=None, as_="table")`

Returns a `SheetFigure`. Its `_repr_mimebundle_` reads the workbook with PyReport's `sheets.load_book` (openpyxl for `.xlsx`), resolves the address (`"Results!A1:C5"`; empty means the print area or everything used) and renders:

- a range: `sheets.range_table` (cells, merges, widths) → an HTML table with each cell's style (`sheets.cell_css`)
- a chart: a note that Excel draws it at export
- errors (missing file, unknown sheet) as a red message, never an exception, so the notebook keeps running

Values are the ones saved in the workbook; nothing is recalculated.

### `export_report(notebook=None, pdf=False, profile=None)`

Finds the notebook it runs in (`_this_notebook`): VS Code puts the notebook's path into the kernel as the variable `__vsc_ipynb_file__`; otherwise the only `.ipynb` in the folder. Then calls `export.export()` and returns an `_Exported` object that shows the log and links to the written files. The export reads the **saved** file, so save first.

## `nbreport/figures.py` — captions, picture grids, tables, Excel ranges

### Captions in the notebook

Importing `nbreport` calls `install_captions()`, which registers two IPython events (also available as `%load_ext nbreport`):

- `pre_run_cell(info)` reads the cell's `#|` lines (`convert.cell_options` on `info.raw_cell`) into `_state.options`. For a `tbl:` label it displays the caption **before** the cell runs, so it lands above the table (Word's default for tables).
- `post_run_cell(result)` displays the caption **after** the outputs (matplotlib's inline backend draws its figures in `post_execute`, which comes before), unless it was shown above, the cell failed, or it has `export: false`, `show: none` or `captions: false`.

The caption is a `Caption` object. Its HTML is `<nbr-cap label="fig:x" data-fallback="Figure (fig:x): ">` plus the caption (simple Markdown: code, bold, italic, `==`). `<nbr-cap>` is the extension's custom element: custom elements are registered for the whole notebook web view, so the one in a code output gets the live number like the ones in Markdown cells. Without the extension the fallback text stays. The output carries `CAPTION_MIME`, which `convert.py` skips and `numbering.js` does not count as an output.

`current_options()` gives the running cell's options to other objects (the grid uses it to show `@fig:x.a` hints and to warn when sub-labels have no grid label).

### `figure_grid(*items, cols, captions, labels, dpi)`

Each item becomes `{"path": "images/a.png"}` (a picture file, found like `annotate()` finds it) or `{"format": "png", "data": base64}` (a matplotlib figure saved at `dpi` and then closed with `plt.close`, so the inline backend does not draw it again; also axes, bytes, PIL images). Sub-labels are checked (`"front"` is short for `fig:front`). `FigureGrid._repr_mimebundle_` shows a CSS grid and adds `GRID_MIME`.

### `table(data, index, fmt, columns)`

DataFrame, Series, list of rows or dict of columns → `Table(columns, rows, numeric)` with every cell already text (`_cell_text`: `fmt` as a format string, function or per-column dict; floats with up to 6 significant digits; NaN/None empty; dates ISO). Numeric columns are right-aligned in the notebook.

### `read_range(path, range, header, index_col)`

Loads the workbook with PyReport's `sheets.load_book`, resolves the address with `sheets.resolve` (named ranges and tables included, see below) and builds a DataFrame from the cells' saved values (`Cell.value`, else its text).

## `nbreport/inputs.py` — pictures and data from a cell

All paths are relative to the current folder, which is the notebook's folder.

| Function | What it does |
|---|---|
| `picture_path(name)` | `"setup"` → `images/setup.png`; keeps a given folder or picture extension; cleans characters Windows does not allow |
| `clipboard_png()` | The clipboard picture as PNG bytes, through Qt (`QApplication.clipboard().image()`); `None` if there is no picture |
| `picture(name, source=None, replace=False, width=None)` | If `images/<name>.png` exists (and not `replace`): just show it. Otherwise save the clipboard picture (or copy `source`) there, and drop old annotation files (`_forget_annotations`). Returns a `Picture` |
| `Picture._repr_mimebundle_` | Returns the file as `image/png` (or `image/jpeg`), plus `{"width": …}` metadata when a width is given (Jupyter's way to size an image). GIF/BMP/WebP are converted to PNG (`_to_png`) |
| `annotate(name)` | Opens the annotation editor (`files.annotate`) on the picture, with the window kept on top (`_exec_on_top`), then shows the result |
| `add_data(*paths, replace=False)` | Copies files into `data/` (a Qt file dialog when no path is given, `choose_files`). Same content: left alone; different content: error unless `replace`; original gone but copy present: the copy is used. Returns the relative path(s) |

`_qt_app()` creates the Qt application inside the kernel once. It also registers it with PyReport's `pictures` module, which needs an application to paint.

## `nbreport/convert.py` — notebook → PyReport document

This is the heart of the export. `convert(nb_path)` returns a `Converted(bundle, markdown, warnings)`:

- **`bundle`** is a PyReport `Bundle` (the in-memory form of a `.pyreport` file): the document, pictures (`bundle.assets`), code outputs (`bundle.outputs`), workbooks (`bundle.workbooks`)
- **`markdown`** is the PyReport Markdown text built from the cells, kept for debugging and tests

The notebook is read as plain JSON (`read_notebook`; nbformat 4). `_Converter.convert()` walks the cells in order and appends Markdown pieces to `self.parts`:

### Raw cell at the top → front matter

A raw cell that starts with `---` becomes the YAML front matter (title, docno, revision, …). Only the first one, and only before any other content.

### Markdown cells (`markdown_cell`)

The text is used as it is: it is already PyReport Markdown (`# Title {#sec:x}`, `@fig:x`, `$$ … $$ {#eq:x}`). Two things are rewritten:

1. **A paragraph that is only a picture** (regex `FIGURE_PARA`), `![Caption.](images/a.png){#fig:x width=70%}`, becomes a figure directive:

   ```
   ::: figure {#fig:x}
   ![](asset:<id>){width=70%}

   Caption.
   :::
   ```

   The alt text becomes the caption; `#fig:x` the label; `width` is kept.
2. **Every picture link** is replaced by `asset:<id>`; a `{width=1cm}` right after an inline picture stays with it (PyReport reads it as the picture's `width`: a percentage of the text width, or cm, mm, in, pt, px). `_picture(src, cell)` reads the file next to the notebook, or decodes a pasted attachment (`attachment:image.png`, stored base64 in the cell), and adds it to `bundle.assets`. Content is hashed, so the same picture is stored once. Web links and missing files give warnings.

### Code cells (`code_cell`)

1. `cell_options` reads the `#| key: value` lines at the top (`label`, `caption`, `show`, `export`) and removes them from the code.
2. `#| export: false` or the cell tag `remove-cell` → the cell is skipped.
3. `_outputs` converts the saved Jupyter outputs into PyReport's output items:

   | Jupyter output | PyReport item |
   |---|---|
   | `stream` (print) | `{"type": "stream", "name": "stdout", "text": …}` (consecutive ones merged) |
   | `image/png`, `image/jpeg` | `{"type": "image", "blob": k, "width": …}` + the bytes in `blobs` |
   | `text/html` of a pandas DataFrame | `{"type": "table", "columns", "index", "rows"}`, parsed by `html_table` with lxml |
   | `text/latex` | `{"type": "latex", "latex": …}` |
   | other `text/html` (`IPython.display.HTML`, an object's `_repr_html_`) | `html_output`: an HTML table as a table item; otherwise `{"type": "text", "text", "paragraphs"}`, the text as paragraphs of inline nodes with bold, italic, code and links (`html_paragraphs`), which the export writes as body text. Nothing for HTML without text, rather than `<… object>` |
   | `text/plain` | `{"type": "text", "text": …}` |
   | `error` | `{"type": "error", …}` (the export logs it, does not print it) |
   | the nbreport formats | collected separately as *special* outputs |

4. **Special outputs** (measurement table, sheet, grid, table) replace the cell. `_grid` stores each picture as an asset and writes `::: grid {#fig:x cols=N}` with one `![sub-caption](asset:<id>)` per picture (sub-captions escaped with `_md_text`); `_table` writes `::: table {#tbl:x}` with a pipe table (cells escaped with `_md_text`, so `*`, `_`, `|` … stay text). `_measurement` writes a `::: measurement {#tbl:x roles="…"}` directive with a Markdown table (cells escaped by `_md_escape_cell`); `_sheet` embeds the workbook (`bundle.add_workbook`) and writes `::: sheet {#tbl:x src=workbook:<id> range="…"}`. For Excel charts, `_excel_charts` asks Excel (through PyReport's helper process) to draw the chart pictures and stores them with the workbook.
5. Otherwise the cell becomes a fenced code block ```` ```python {#fig:gain caption="…" show=…} ```` and its items go into `bundle.outputs[<id>]`, together with `code_hash(code)` (PyReport warns when code changed after its output was made). The id is the label, or a hidden id `_xxxxxxxx` from the cell's id. The caption is Markdown: PyReport reads it with `markdown_in.caption_inlines`, so `@fig:a`, citations and emphasis work in it as in a paragraph (`structure()` counts its references and citations too). A caption without a label is written under the output, not numbered, as the notebook shows it.
6. Cells without outputs (imports, setup) are left out, unless `show` includes the code.

### Sub-figure labels and table captions

Before the cells are converted, `_collect_aliases` reads every grid output: a picture with its own label (`fig:gain`) becomes an alias of `<grid label>.<letter>` (`fig:board.c`). `markdown_cell` first replaces `@fig:gain` with `@fig:board.c` (`_apply_aliases`), because PyReport itself knows sub-figures only as `fig:board.a`, `.b` … ("Figure 3a").

`_table_captions` turns a paragraph `Table: Caption {#tbl:x}` directly before or after a pipe table (`_is_pipe_table`) into `::: table {#tbl:x}` with the caption. A table takes the first such caption.

Finally all parts are joined, front matter first, and parsed by PyReport (`ReportDocument.from_markdown`), which validates the result.

### References and the bibliography heading

`references.load(front_matter(nb), folder)` reads the reference list (`references:` in the front matter, a list of entries and/or file names, or else `references.yaml/.yml/.json/.bib` next to the notebook) into CSL-JSON items in `bundle.library`. `to_csl` maps the friendly names (`company`, `revision`, `docno`, `year` …) to CSL names. `.bib` files go through PyReport's `bibtex_to_csl`. The `references:` key is then removed from the document's properties.

`_with_bibliography(body, heading)` puts `# References` in front of a `::: bibliography` block that has no heading before it. If the report cites something and has no such block, it adds one at the end, or just before `::: appendices`. The heading becomes part of the document, so it is numbered like any chapter. `export.py` reads the profile first, passes its `bibliography_heading` to `convert`, and then sets it to `None` for PyReport's writer, so the heading is not written twice.

## `nbreport/export.py` — to Word and PDF

`export(nb_path, out_base=None, profile=None, pdf=False, docx=True)`:

1. `find_profile`: a profile `.json` path, a profile name from PyReport's profiles folder (`%APPDATA%\PyReport\templates`), the `template:` front-matter key, the only profile if there is one, the default profile (`default-profile.txt` in that folder) if there are several, or PyReport's sample template if there is none.
2. `convert()` the notebook, with the profile's reference-list heading.
3. PyReport's `export_docx(bundle, profile, tmp)` writes the DOCX into a temporary folder and returns a log.
4. With `pdf=True`, PyReport's `convert_in_helper` asks Word, in a separate process, to update all fields and save a PDF.
5. The files are copied next to the notebook (or to `out_base`), and the written paths are returned with the log lines.

## `nbreport/files.py` — files of a report

### Annotation without losing the original

`annotation_paths("images/setup.png")` → `images/setup.orig.png` and `images/setup.annot.json`.

- `save_annotation(picture, original, layer)` writes the shapes (JSON) and the untouched original, then draws the shapes onto the original with PyReport's `pictures.composite` and saves the result as `setup.png`, which the notebook shows. An empty layer restores the original and removes the two extra files.
- `load_annotation` returns the original and the shapes (from the extra files), or the picture itself with no shapes.
- `annotate(picture, exec_dialog=None)` opens PyReport's `AnnotateDialog` (arrows, boxes, pen, text, markers, blur, crop …) and saves on OK. `exec_dialog` lets tests replace the interactive part.
- `new_sketch(picture)` opens the same dialog on a blank canvas; the layer gets `"sketch": true` so re-annotating keeps it a sketch (`_is_sketch`).

### Other functions

| Function | What it does |
|---|---|
| `extract_attachments(nb_path)` | Pictures pasted *into* the notebook (base64 attachments in Markdown cells) become files in `images/` (`report-1.png`, …); the links are rewritten |
| `pack(folder)` | Zips the folder into `<folder>.nbz` next to it (skips `.ipynb_checkpoints`, `__pycache__`, `.git`) |
| `unpack(packed, dest)` | Restores it; refuses to overwrite and refuses paths that would leave the folder (zip-slip protection) |
| `new_report(folder, title)` | Creates the folder, `images/`, `data/`, the starter notebook and the VS Code files |
| `write_vscode(folder, python)` | Rewrites `tasks.json`, merges `settings.json` (only nbreport's keys are set, yours are kept), with *python* as the folder's Python |

## `nbreport/references.py` — the reference list

`load(meta, folder)` → (CSL items, warnings, files read). `to_csl(entry)` maps one friendly entry and checks its id: citation keys may use only letters, digits and `- _ : .`, and must not look like a `fig:`/`sec:` label. `notebook_references(nb_path, front_text)` is what `python -m nbreport references --json` prints for the VS Code extension: key, IEEE text, short text and author per reference, plus warnings and `numbering` (the template profile's caption words and chapter numbering, `export.numbering_of`). The extension passes the unsaved front matter on stdin (`--front-stdin`).

## `nbreport/wordtemplate.py` — template profiles from a Word document

`make_profile(src, name, keep_content, default, check)`:

1. `convert_template` opens the document with python-docx (`.dotx` through PyReport's `template_bytes_as_docx`).
   - `_body_place` turns a `{{body}}` paragraph into a block content control tagged `body`. Without one, it removes everything from the first *Heading 1* to the end (paragraphs with a section break stay, emptied) and puts the control there.
   - `_revision_table` finds a table row with `{{rev}}`/`{{date}}`/`{{text}}`, keeps only the header row and that row, empties the placeholders and gives the table the title (`tblCaption`) "Revisions".
   - Every other `{{key}}`, in the body, tables, text boxes, headers and footers (`_parts`), becomes an inline content control tagged with the front-matter name (`_field_name` maps `{{Prepared_by}}` to `author` through PyReport's `KNOWN_FIELDS`). A placeholder can span several runs. `_wrap_placeholder` splits the first and last run at the placeholder's edges and moves the runs in between into the control. Runs with tabs or fields inside a placeholder are reported, not converted.
2. The converted copy is saved as `<profiles>/<name>/<name>.docx`. PyReport's `suggest_profile` and `inspect_template` make the profile: fields, body, revision table, and styles that exist (missing roles fall back to the body style). The profile is saved as `<profiles>/<name>.json` with a relative template path.
3. `write_check` exports a small notebook (`CHECK_MD`: every element, sample values for every field, two references, an appendix with a picture) through the new profile.

It also turns `{{toc}}`, `{{list_of_figures}}`, `{{list_of_tables}}` paragraphs into Word TOC fields (`_list_fields`). It reads the custom document properties and the names `DOCPROPERTY` fields use (`_properties`), and adds each as a field with `document_property` (key from `_property_key`: a known field, or the name in snake_case). Title and author always get the core properties too.

`summary` prints what was found. `default_profile_name`/`set_default` read and write `default-profile.txt`.

## Appendices (in PyReport)

`::: appendices` is a generic directive (PyReport keeps unknown directives, so the editor and the Markdown round trip are unaffected). `structure.is_appendices_marker` recognises it. After it, `structure()` resets the heading counters and numbers level-1 headings with `appendix_letter` (A … Z, AA). Labels get the `appendix` format ("Appendix {n}"), and `struct["appendices"]` maps their labels to heading levels. With chapter numbers, captions become "A.1".

In `docx_writer.py`, the marker sets `_appendix`. Appendix headings get an explicit `numPr` pointing at `appendix_num_id()`: a copy of the heading styles' numbering (`_abstract_of`, following `numStyleLink`) whose first level is `upperLetter` with the text "Appendix %1" and a space after it. Templates without heading numbering get "Appendix A: " as text instead. Caption chapter numbers in appendices are written as text, because `STYLEREF` would give "Appendix A". A cross-reference to a level-1 appendix is the heading's `REF \r` field alone, since the number already says "Appendix A".

## Contents and lists (in PyReport)

`::: toc` / `::: figures` / `::: tables` / `::: listings` are generic directives (`structure.LIST_DIRECTIVES`). `[TOC]` is the older form of the contents. `docx_writer.list_block` writes the title, a paragraph in the *TOC Heading* style with numbering switched off (`numId 0`) and outline level 9 so it is neither numbered nor in the contents, followed by a placeholder. `_resolve_lists` replaces the placeholder with a TOC field (`TOC \o "1-3" \h \z \u` or `TOC \h \z \c "Figure"`) whose shown result is the current entries (`_list_paragraphs`: headings from `struct["toc"]`, captions as `caption_para` wrote them). Word adds the page numbers when it updates the fields (`updateFields` is set).

After the report is in the template, `_refresh_fields` walks every field of the document (body, headers, footers). TOC fields that were already in the template get the same entries. `DOCPROPERTY` fields get the value of the property from the front matter, so they are right before Word updates them.

## `nbreport/tour.py` — the feature tour

`new_tour(folder)` writes the tour notebook (`tour_notebook_json`, every feature with its explanation), draws the sample pictures with matplotlib (`_draw_pictures`), writes `data/example.xlsx`, a `references.bib` and the VS Code files. `tests/test_references_appendices_templates.py::test_tour` runs it in a kernel and checks its numbers. Change the tour together with the features.

## `nbreport/template.py` — the starter files

- `notebook_json(title)` — the starter notebook as JSON: front-matter raw cell, introduction, imports, a `picture("setup")` cell, results with a plot and a measurement table, conclusion, a commented `export_report()` cell. Edit this to change what new reports start with.
- `tasks_json()` — the VS Code tasks. Each runs `${config:python.defaultInterpreterPath} -m nbreport <command>` in the report folder and always shows the terminal (`"reveal": "always"`). The *Export report (Word)* task is the default build task (Ctrl+Shift+B).
- `settings_json(python)` — `python.defaultInterpreterPath` (the Python with nbreport, so VS Code offers it as the kernel and the tasks use it), paste-as-file settings, `jupyter.notebookFileRoot`.

## `nbreport/vsix.py` — the extension package

A `.vsix` is a zip with `extension/` (the files), `extension.vsixmanifest` (identity, version, VS Code version) and `[Content_Types].xml`. `build_vsix()` writes one from `vscode-extension/`; `install()` runs `code --install-extension <file> --force` (or installs a given `.vsix`). No Node tools are needed.

## `nbreport/__main__.py` — the command line

`python -m nbreport <command>`; every command is a thin wrapper around the functions above. Errors are printed as one line (`nbreport: …`) so they read well in VS Code's terminal; set `NBREPORT_DEBUG=1` for the full traceback.

| Command | Calls |
|---|---|
| `new <folder> [--title] [--template]` | `files.new_report` |
| `references <notebook> [--json] [--front-stdin]` | `references.notebook_references` |
| `tour [folder] [--template]` | `tour.new_tour` |
| `template <document.docx> [--name] [--default] [--keep-content] [--no-check]`, `template --list`, `template --set-default NAME` | `wordtemplate.make_profile` / `list_lines` / `set_default` |
| `export <notebook> [--pdf] [--profile] [--out]` | `export.export` |
| `paste <folder> <name>` | `inputs.picture` (in that folder) |
| `add-data <folder> [files…]` | `inputs.add_data` |
| `annotate <picture>` / `sketch <picture>` | `files.annotate` / `files.new_sketch` |
| `extract <notebook>` | `files.extract_attachments` |
| `pack <folder>` / `unpack <file.nbz> [--dest]` | `files.pack` / `files.unpack` (+ `write_vscode`) |
| `vscode <folder>` | `files.write_vscode` |
| `install-extension [--vsix FILE] [--vsix-only FILE]` | `vsix.install` / `vsix.build_vsix` |

## What nbreport uses from PyReport

| PyReport module | Used for |
|---|---|
| `pyreport.model.document`, `model.markdown_in`, `model.attrs` | Parsing the Markdown built from the notebook; label syntax (`is_label`, `format_attrs`) |
| `pyreport.persistence.bundle` | The in-memory document with pictures, outputs and workbooks |
| `pyreport.export.docx_writer`, `export.profile`, `export.sample_template`, `export.word_pdf` | The Word export, template profiles, the sample template, PDF through Word |
| `pyreport.pictures`, `pyreport.gui.annotate_dialog` | Drawing annotations; the annotation editor window |
| `pyreport.sheets`, `pyreport.app.workbooks`, `pyreport.export.excel_charts` | Reading Excel workbooks, rendering ranges, Excel chart pictures. `sheets.resolve` also takes **named ranges and Excel tables** (`Book.names`, read by `_xlsx_names` from openpyxl's defined names and `ws.tables`; only names that point at one rectangular range) |
| `pyreport.model.measure` | Column roles and PASS/FAIL |
| `pyreport.model.markdown_in`, `export.docx_writer` | `==highlight==`: the `highlight` mark (`rule_highlight` in the parser, `<w:highlight w:val="yellow"/>` in Word, `[text]{.highlight}` when PyReport writes Markdown; PyReport's own editor has no highlight and drops it) |
| `pyreport.kernel.session.code_hash` | Detecting outputs made from older code |

PyReport has its own documentation in `python/pyreport/README.md` and `python/pyreport/docs/` (in the repository).

---

# Part 2: the VS Code extension (JavaScript)

Folder `python/nbreport/vscode-extension/`; plain JavaScript, no build step, no dependencies.

## Why an extension at all

Markdown cells are drawn by VS Code itself, in JavaScript, inside a sandboxed web view. Python cannot change how they look. The only way to show `@fig:setup` as "Figure 1" is to plug into VS Code's Markdown renderer, which is JavaScript.

## The three parts and how they talk

```
 extension host (Node.js)                          notebook web view (browser)
 ┌────────────────────────────┐   messages      ┌──────────────────────────────┐
 │ extension.js               │ ──────────────► │ renderer.js                  │
 │  reads all cells           │  {type:"numbers"│  extends VS Code's markdown-it│
 │  numbering.js → labels     │   labels:{…}}   │  draws <nbr-ref> elements     │
 │  completion, warnings,     │ ◄────────────── │  updates them in place        │
 │  status bar                │  {type:"ready"} │                              │
 └────────────────────────────┘  {type:"applied"}└──────────────────────────────┘
```

A renderer only ever sees **one cell's** text, but numbering needs the **whole notebook** ("Figure 3" depends on the figures before it). So the extension host, which can read every cell, computes the numbers and sends them to the renderer. When something changes, the host sends new numbers and the renderer updates what it already drew; cells are not re-rendered.

## `package.json` — the manifest

- `"main": "./extension.js"` — the part that runs in VS Code's extension host
- `"activationEvents": ["onNotebook:jupyter-notebook"]` — start when a notebook opens
- `"contributes.notebookRenderer"` — the renderer, with `"entrypoint": {"extends": "vscode.markdown-it-renderer", "path": "./renderer.js"}`, which means "add to the built-in Markdown renderer", and `"requiresMessaging": "optional"`, which gives the renderer a message channel to the extension host

## `numbering.js` — the rules (no VS Code inside)

Pure functions, so they can be tested with plain Node (`node test/numbering.test.js`). They must give exactly the numbers the Word export gives; a Python test (`tests/test_vscode_extension.py`) runs both on the same notebook and compares.

- **`computeNumbers(cells, numbering)`** — input: `[{kind: "markdown"|"code", source, outputs: [{data: {mime: value}}], tags}]`, and the template profile's `{formats, chapters}` (without it the default words, "Figure {n}"). It walks the cells in order with counters per kind (`seq`) and for headings (`heading`):
  - Markdown cells: `markdownBlocks(text)` finds, in order, headings (with `{#sec:x}`), picture paragraphs (same regex as the Python side) and display equations `$$ … $$ {#eq:x}`, ignoring fenced code. Headings update the section counters; labelled ones get "Section 1.2". A picture paragraph is numbered as a figure when it has a label or a caption. Labelled equations get "(n)".
  - Markdown tables with a `Table: …` paragraph next to them are numbered as tables (one caption per table, like `convert.py`).
  - Picture grids are figures; their pictures get `label.a`, `label.b` … and their own labels, with the grid's number plus the letter ("Figure 3a"). `CAPTION_MIME` outputs are ignored.
  - Code cells: the same rules as `convert.py`: skipped when `#| export: false`; nbreport measurement/sheet outputs are numbered as tables or figures (captioned ones even without a label; a sheet with a chart or `as="image"` is a figure); otherwise the label's prefix decides (`fig:` Figure, `tbl:` Table, `code:` Listing), and cells without output (and without `show: code`) are not counted, because the export leaves them out.
  - `::: appendices` resets the heading counters; level-1 headings after it are A, B … ("Appendix A", "A.1"), like PyReport.
  - `::: bibliography` without a heading right before it (in the same cell, or at the end of the previous Markdown cell) counts as a level-1 heading, because the export adds "References" there.
  - With `chapters`, the counters restart at every level-1 heading and numbers read "2.1" ("A.1" in the appendices), like `structure()` with chapter numbers.
  - Citations (`findCitations`) are numbered in the order they are first cited, including those in a code cell's `#| caption:` (counted where the export puts the caption).
  - Returns `{labels: {label: {text, number, kind, caption, cell}}, cells: [[labels of cell 0], …], citations: {key: "1"}}`.
- **`findCitationSpans(text)`** — `[@a; @b, p. 4]` and `@a` citations (not labels, e-mail addresses, code or math), with the position of every key, for the warnings.
- **`findRefs(text)`** — the references in a Markdown text, with positions: `@fig:x`, `[@fig:x]`, `@fig:x[number]`, `@fig:x[page]`. It skips code spans and fenced code, does not match `mail@fig:x` or `\@fig:x`, and drops a trailing `.`, `:` or `-` ("See @fig:x." refers to `fig:x`).
- `FORMATS` — `"Figure {n}"`, `"Table {n}"`, `"({n})"`, `"Listing {n}"`, `"Section {n}"`. Change these together with PyReport's `DEFAULT_FORMATS` if you want other wording.

## `extension.js` — the extension host part

`activate(context)` runs when a notebook opens:

1. `cellsOf(notebook)` turns VS Code's cells into the plain data `numbering.js` wants (text, tags, output formats; the nbreport JSON formats are decoded).
2. `update(notebook)` computes the numbers, sends `{type: "numbers", labels}` to the renderer of every editor showing that notebook (`messaging.postMessage(…, editor)`), sets **warnings** for references to unknown labels (a `DiagnosticCollection`, shown in the Problems panel and underlined while editing), and tells the status bar to refresh.
3. It listens for: notebook opened, notebook changed (debounced 250 ms in `later`), notebook closed, visible editors changed, and messages from the renderer: `"ready"` (a renderer started and needs the numbers) and `"applied"` (what it drew, kept for the tests).
4. **Completion** — `registerCompletionItemProvider({notebookType: "jupyter-notebook", language: "markdown"}, …, "@")`: after `@`, it lists the notebook's labels with their numbers (`detail`) and captions (`documentation`).
5. **Status bar** — `registerNotebookCellStatusBarItemProvider`: under each cell, the numbers of what it contains ("Figure 2 · fig:gain"). This is how code cells show their numbers, since the extension cannot add captions under code outputs.
6. **The reference list**: `loadReferences(notebook)` runs `<python> -m nbreport references --json --front-stdin <notebook>` with `child_process.execFile`. The Python is the `nbreport.python` setting or `python.defaultInterpreterPath`, which `nbreport new` writes. The front matter as typed is sent on stdin. It runs again when the front matter changes, or when a `references.*`/`.bib` file in the report folder (or one the list names) is saved or changed (a `FileSystemWatcher`). `update` sends `citations` (key → number, text, author) and `bibliography` with the numbers. It warns about unknown citation keys and puts problems with the list itself on the front-matter cell. Completion after `@` also offers the reference ids.
7. It returns a small API (`numbersFor`, `referencesFor`, `appliedFor`) used by the integration test.

## `renderer.js` — inside the notebook view

Runs in the browser-like web view that draws the notebook. It is an ES module with `activate(ctx)`:

1. **Custom elements** `<nbr-ref label="fig:x" form="default">` and `<nbr-cap label="fig:x">`. A custom element runs code when it appears on the page (`connectedCallback`), so each one registers itself in the `live` set and fills in its text from the current numbers (`update()`). When new numbers arrive, every live element updates. This works even though VS Code puts each Markdown cell into its own *shadow DOM*, where a normal page-wide search could not find them.
2. **The markdown-it plugin** (`nbreport(md)`), added with `ctx.getRenderer("vscode.markdown-it-renderer").extendMarkdownIt(...)`:
   - an inline rule `ref` turns `@label` (and `[@label]`, `bracketRef`) into an `nbr_ref` token, rendered as `<nbr-ref …>Figure 1</nbr-ref>`, or `@label` while the numbers are not known yet
   - a core rule `nbr_attributes` looks for `{…}` after a lone picture (it stores the label and width on the picture token and removes the text) and after a heading (it removes the text and adds a small `<span class="nbr-label">sec:x</span>`)
   - the picture rule wraps a labelled picture in `<span class="nbr-figure">` with the width applied and `<span class="nbr-caption"><nbr-cap></nbr-cap>Caption</span>` underneath
   - an inline rule `nbr_highlight` turns `==text==` into `<mark>` (same rules as PyReport: no space just inside, not `===`)
   - a core rule `nbr_table_captions` turns a `Table: …` paragraph next to a table into a centred caption with `<nbr-cap>`
   - inline rules `nbr_cite_group` (`[@a; @b, p. 4]`) and `nbr_cite` (`@a`, not a label) make `<nbr-cite items='[…]'>` elements that show [1], [2, p. 4] (red when unknown)
   - a core rule `nbr_directives` replaces the paragraph `::: bibliography` / `:::` with `<nbr-bib>` (the numbered list) and `::: appendices` / `:::` with a divider
3. **Styles** are added as `<template class="markdown-style">`; VS Code copies these into every Markdown cell's shadow DOM. References use the theme's link colour; missing ones are red with a wavy underline.
4. **Messages**: on start it sends `{type: "ready"}`; on `{type: "numbers"}` it stores the labels and updates every live element; after updating it reports what it drew (`{type: "applied", refs, captions}`), which the integration test reads.

In an **untrusted** folder VS Code does not run the extension (and cleans the Markdown HTML), so references stay as written.

## Tests

| Test | Checks |
|---|---|
| `vscode-extension/test/numbering.test.js` (`node …`) | The numbering rules and reference finding, grids, tables, notebook captions |
| `tests/test_vscode_extension.py::test_extension_numbers_like_the_export` | numbering.js and the Word export give the same numbers for the same notebook |
| `tests/test_vscode_extension.py::test_extension_in_vscode` (`NBREPORT_TEST_VSCODE=1`) | Starts a real VS Code with the extension (`test/suite.js`): the renderer draws "Figure 1", captions, completion, warnings, and renumbering after inserting a cell |
| `tests/test_vscode_extension.py::test_vsix_*` | The `.vsix` is complete and installs |
| `tests/test_nbreport.py` | Conversion, export, measurement tables, sheets, pictures, annotation, data, packing, the commands, a real kernel run of the starter notebook |

Run them from the `nbreport` folder of the repository: `python -m pytest -q`.

## Changing things — where to look

| You want to… | Change |
|---|---|
| a new `#|` cell option | `convert.py` (`code_cell`) and, if it affects numbering, `numbering.js` (`computeNumbers`) |
| other caption wording ("Fig. 1") | the template profile's numbering formats (export) and `FORMATS` in `numbering.js` (notebook) |
| what new reports start with | `template.py` (`notebook_json`) |
| how reference entries are written | `pyreport/model/structure.py` (`reference_text`), or a CSL style in the profile (`"csl": "ieee.csl"`) |
| more friendly reference field names | `references.py` (`_ALIASES`, `_TYPES`) |
| "Annex A" instead of "Appendix A" | the profile's `numbering`: `"appendix": "Annex {n}"` (export) and `FORMATS.appendix` in `numbering.js` |
| what the template command recognises | `wordtemplate.py` (`REV_COLUMNS`, `BODY_KEYS`, `_field_name`) |
| new VS Code tasks | `template.py` (`tasks_json`), then `python -m nbreport vscode <folder>` for existing reports |
| another kind of special output | a new MIME type in `__init__.py`, handled in `convert.py` (`_outputs`, then a writer like `_sheet`) and counted in `numbering.js` (`specialOutputs`) |
| how references look | `renderer.js` (the `styles()` CSS) |
| a new version of the extension | change `version` in `package.json`, then `python -m nbreport install-extension` (it rebuilds and reinstalls) |
