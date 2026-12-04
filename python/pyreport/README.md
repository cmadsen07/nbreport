# PyReport

A block-based report editor: formatted text, Python code that runs inside the document, measurements, pictures and spreadsheets in one `.pyreport` file. See [SPEC.md](../SPEC.md) for the whole design.

**Status: 1.0 (M9 done).** The 0.1 scope (M5), picture annotation, sketches and picture grids (M6), data files and measurement tables (M7), PySheet and Excel workbooks as sheet figures (M8), and release polish (M9): a self-test, the portable build in CI, the user-journey test suite and a full user guide.

**The user guide is in [docs/](docs/index.md)** (also Help ▸ User guide, F1): every feature, every shortcut, the file format, troubleshooting and the developer notes. The editor works, code blocks run, the document has structure (numbering, cross-references, citations, contents, properties), and it exports to DOCX through your Word template and to PDF through Word: a desktop window with a formatted block editor, Markdown source view, outline, pictures, saving and crash recovery, plus Python code blocks that run in your own Python, with plots, tables and inline fields.

Start it with `python -m pyreport [file.pyreport]`; `--self-test` checks the installation, `--version` prints the version.

| Module | What |
|---|---|
| `pyreport.model.schema` | Node and mark types (ProseMirror JSON with TipTap names), `validate()`, `normalize()` |
| `pyreport.model.markdown_in` | PyReport Markdown → front matter + document JSON (`parse`) |
| `pyreport.model.markdown_out` | Document JSON → canonical PyReport Markdown (`to_markdown`) |
| `pyreport.model.document` | `ReportDocument`: labels, code blocks, fields, executable content (trust), references, assets |
| `pyreport.persistence.bundle` | The `.pyreport` ZIP file: `save_bundle`, `load_bundle`, assets, workbooks, outputs, references |
| `pyreport.model.editor_json` | Document JSON ↔ the editor's (TipTap) JSON |
| `pyreport.app` | Paths, settings, logging, `DocumentController` (unsaved state, background save, recovery), `main` |
| `pyreport.gui` | `MainWindow`, `EditorView` (QtWebEngine + bridge + local URL schemes + offline guard), outline and source docks |
| `pyreport.kernel` | The worker that runs in your Python: `session.NotebookSession` (one namespace per document, outputs, fields, completion), `protocol`, `worker_main`; `client.KernelClient` is the app side |
| `pyreport.app.runner`, `pyreport.app.outputs` | Which run belongs to which block, stale outputs, field values; storing outputs and rendering them as escaped HTML |
| `pyreport.model.structure` | Numbering, table of contents, citation numbers, bibliography preview, labels, problems |
| `pyreport.model.bibtex` | BibTeX → CSL-JSON (no dependencies) |
| `pyreport.gui.structure_ui`, `structure_docks` | Problems, Properties (front matter) and References docks; the label dialog |
| `pyreport.export` | `profile` (template profiles, inspector), `docx_writer` (the DOCX export), `word_pdf` (PDF through Word in a helper process), `sample_template` |
| `pyreport.pictures` | Annotation layers and sketches: the model, the one renderer (Qt) and the compositor |
| `pyreport.gui.annotate_dialog`, `grid_dialog`, `pictures_ui` | The annotation / sketch editor, the grid dialog, their wiring |
| `pyreport.model.measure` | Measurement tables: column roles, reading values with units, verdicts |
| `pyreport.kernel.data` | In the kernel: `data()`, `touchstone()`, `table()`, `workbook()`, `asset_path()`, `verdict()`; the Touchstone reader |
| `pyreport.app.datafiles`, `pyreport.gui.measure_ui`, `import_dialog` | Data files for the kernel; measurement dialogs; data import (PySheet's CSV wizard) |
| `pyreport.gui.export_ui` | Export dialog, template profile manager and editor, export log |
| `pyreport.sheets` | Workbooks as figures: reading `.pysheet` (PySheet's own modules) and `.xlsx` (openpyxl) into one model, addresses, Excel number formats, the HTML render, the picture render |
| `pyreport.app.workbooks`, `pyreport.gui.sheets_ui` | Book cache, chart pictures kept with the bundle, figure renders, values for `workbook()`; the sheet figure dialog, editing workbooks in PySheet/Excel with a file watcher |
| `pyreport.export.excel_charts` | Pictures of Excel charts, drawn by Excel in a helper process |
| `pyreport.export.helper` | How the Word and Excel helpers are started (from source, or `pyreport-helper.exe` in the portable build) |
| `pyreport.app.selftest`, `pyreport.gui.help_ui` | `--self-test` and Help ▸ Run self-test; the user guide window |
| `packaging/` | The PyInstaller spec and build script for the portable folder (run by CI; never builds into the repository) |
| `pyreport/editor_web` | The editor page: `src/editor.js` (TipTap setup, node views, slash menu, drag handle), `index.html`, `editor.css`; the built `dist/` is committed |

## The round-trip guarantee

For every valid document `d`, `parse(to_markdown(meta, d)).doc == normalize(d)`, and writing the result again gives the same text. `normalize` describes exactly what Markdown cannot keep:

- adjacent text with the same formatting is merged, and empty paragraphs and captions are dropped
- whitespace at the edges of bold, italic, underline, strike and links moves outside them
- whitespace at the start and end of lines is dropped, as are line breaks at the ends of a paragraph and repeated line breaks
- line breaks in headings become spaces
- link and image addresses are percent-encoded the way the parser does it, and links with `javascript:`, `vbscript:` or non-image `data:` addresses become plain text
- references (`@fig:x`, citations) can't sit inside links
- a list is tight only where it can be written without blank lines

The writer produces readable Markdown first. It parses every top-level block back, and if a block doesn't survive, it rewrites that block in a *safe* form: all punctuation escaped, and all emphasis as `[text]{.bold}` spans. `tests/test_markdown.py` checks the guarantee with Hypothesis-generated documents that are full of Markdown punctuation. 400 run per test run, and separate runs of 6,000 and 20,000 passed.

## PyReport Markdown

CommonMark with GFM tables and strikethrough. Raw HTML is off.

| Syntax | Meaning |
|---|---|
| `---` YAML `---` at the top | Front matter (document properties), read with the safe loader only |
| `# Title {#sec:intro}` | Heading with a label |
| `**b**` `*i*` `~~s~~` `` `c` `` `[u]{.underline}` | Bold, italic, strike, code, underline. `[x]{.bold .italic}` spans work everywhere |
| `$x$`, `$$ ... $$ {#eq:x}` | Inline and display math (`$5 and $10` stays text) |
| `{=expr}`, `{=expr:.1f}` | Inline field: a Python expression with an optional format spec (f-string rules) |
| `[@key, p. 4; @other]`, `@key` | Citations |
| `@fig:x`, `[@fig:x]`, `@fig:x[page]`, `@fig:x[number]` | Cross-references (prefixes `sec fig tbl eq code`) |
| ```` ```python {#code:load show=output caption="..."} ```` | Code block: `show` is one of `code+output output code none` |
| `::: figure {#fig:x}` / `![alt](asset:id){width=80%}` / caption | Figure |
| `::: grid {#fig:x cols=3}` / images / caption | Sub-figure grid (the image alt texts are the sub-captions) |
| `::: sheet {#tbl:x src=workbook:id range="Results!A1:F30" as=table}` | Sheet figure |
| `::: table {#tbl:x}` / GFM table / caption | Captioned table |
| `::: measurement {#tbl:x mode=protocol}` / GFM table / caption | Measurement table |
| `- [ ]` / `- [x]` | Task list |
| `[TOC]`, `::: bibliography`, `::: pagebreak` | Table of contents, bibliography, page break |
| `::: anything {...}` | Any other directive is kept unchanged as a generic block |

Code blocks, sheet figures and measurement tables always get an id. Without a label it's a hidden one (`{#_b7f3a1c2}`), because stored data is kept under it (code outputs, for example).

## Running code

- Code blocks with language `python` get a ▶ button. **Ctrl+Enter** runs the block and **Shift+Enter** runs it and moves on. **F5** runs all blocks, and the Kernel menu has run above/below, interrupt (Ctrl+Shift+C), restart, update fields (F9) and Choose Python.
- Code runs in **your own Python** (a venv, conda or installed Python 3.9+), chosen the first time you run something, for all documents or for one. Nothing has to be installed into it: the kernel code is put on its path when it starts.
- One session per document, Jupyter-style. The last expression of a block is shown. Matplotlib figures a block leaves open are shown and closed, DataFrames become tables, and `display(obj, caption=...)` shows anything. Errors show only your own code's lines.
- Outputs are saved in the `.pyreport` file and shown when the document opens, without running anything. A block whose code changed since it ran says "edited since run" and its output is dimmed.
- **Fields** show a Python value in the text: type `{=gain_db.max():.1f}` (it turns into a field when you type the closing `}`), use **Insert ▸ Field (Ctrl+Shift+F)**, or **Field (Python value)** in the `/` menu; double-click a field to edit it. They are evaluated after each run (and with F9), saved too, and shown grey while some code has changed since it ran.
- A document's code runs only after you trust it, with the same rule as PySheet: the trust covers code blocks and field expressions, and trusted edits are re-trusted when you save. Trust is not a sandbox.
- The console (Kernel ▸ Console) shows what every run prints and runs code typed there in the same session.

## Document structure

- **Numbering:** Python numbers the document and the editor shows the numbers.
  - Captioned figures and tables, labelled equations and labelled code blocks get "Figure 3", "Table 2", "(4)" or "Listing 1".
  - A code block labelled `fig:` counts as a figure.
  - Headings are numbered 1, 1.1, …
  - Captions show their prefix ("Figure 3: …").
- **Labels:** Format ▸ Label (**Ctrl+L**), or double-click a block's label, gives the block at the cursor a label such as `fig:setup`. The prefixes are `sec fig tbl eq code`. Renaming a code block's label moves its stored outputs too.
- **The @ menu:** type **@** to insert a cross-reference ("Figure 3") or a citation from the reference list.
  - Cross-references update as the document changes and show red when the label doesn't exist.
  - Citations are numbered in order of first citation, IEEE-like. The export (M5) formats them with the template's CSL style.
- **Contents and bibliography:** `[TOC]` and `::: bibliography` show the live table of contents and the list of cited references.
- **Problems** (View ▸ Problems) lists:
  - broken cross-references
  - citations missing from the reference list
  - code blocks whose last run failed
  - fields that failed

  Click one to jump to it.
- **Properties** (View ▸ Properties) edits the front matter as a form: title, document number, revision, author, approver, date, the revision history and any other properties.
- **References** (View ▸ References) is the document's reference list: add or edit references, or import a `.bib` file. It's stored in the `.pyreport` file as CSL-JSON, with the imported `.bib` kept for re-import.

## Pictures

- **Pictures:** paste or drop a picture to make a figure with a caption.
- **Annotating:** double-click a picture to annotate it with arrows, lines, boxes, ellipses, freehand pen, text, numbered markers, highlight, blur and crop.
  - Colours, line width, fill, undo/redo; the select tool moves shapes, and Delete removes them.
  - The original picture is never changed: annotations are stored as vectors beside it (`annotations/<picture>.json`) and drawn on what the document shows and exports.
  - **Blur hides a region in what is shown and exported only.** The unblurred original stays inside the `.pyreport` file, so don't share the `.pyreport` itself if the region must stay hidden.
- **Sketches:** Insert ▸ Sketch… (or `/` ▸ Sketch…) draws on a blank canvas with the same tools, plus snap to grid and a canvas size. Double-click a sketch to change it.
- **Picture grids:** Insert ▸ Picture grid… (or `/` ▸ Picture grid…) puts several pictures side by side with sub-captions (a), (b), …
  - Double-click a grid to add, remove or reorder its pictures, edit sub-captions, or change the number of columns.
  - `@fig:pcb.a` refers to one picture of a labelled grid ("Figure 3a"). It works in the editor, the Problems list and the export.

## Data and measurement tables

- **Data files:** drop a CSV/TXT, Excel or Touchstone (`.s1p`…`.s4p`) file on the document, or use Insert ▸ Data file…
  - CSV/TXT opens PySheet's import wizard: encoding, delimiter, decimal comma, thousands separator, header, skipped lines, column types, with a preview. The settings are stored with the file.
  - Then choose to insert code that reads the file (a Touchstone file gets a starter S-parameter plot), a table of its values, or nothing.
  - The file is stored in the `.pyreport`; the kernel sees a private copy.
- **In code:**
  - `data("run3.csv")`: a DataFrame read with the stored settings; Excel works too
  - `touchstone("amp.s2p")`: `.f` in Hz, `.s[point, i, j]` complex, `.z0`, and `.network` for scikit-rf if installed
  - `table("tbl:spec")`: a labelled table as a DataFrame, numbers read from text like "19.6 dB" or "3,0"
  - `asset_path(name)` and `verdict()`
- **Measurement tables** (Insert ▸ Measurement table…): each column has a role: Parameter, Unit, Min, Nominal, Max, Measured, Result or Note.
  - **Result** is computed and never typed: PASS when Min ≤ Measured ≤ Max (either bound may be missing), FAIL otherwise. It shows green or red, and failing measured values are tinted.
  - Measured values can be fields (`{=gain_max:.2f}`), so a table can pass or fail straight from your code's results.
  - The header shows a summary ("3 of 4 pass, 1 fail"), and failed tables are listed in Problems. `{=verdict()}` gives the document's overall PASS/FAIL/INCOMPLETE.
  - Values are kept exactly as typed; numbers are read for the check, with decimal commas and units after them allowed.
- **Protocol mode:** double-click a table's header to set the column roles, record/protocol mode and the sign-off (tested by, date, equipment).
  - In protocol mode only the Measured and Note cells can be filled in, and rows and columns can't be added or removed. **Tab** jumps to the next empty measured cell.
- **From code:** `display(df, style="measurement")` shows a DataFrame with PASS/FAIL from its Min/Max/Measured columns. **Make a measurement table** under any table output freezes its values into a measurement table.
- **In Word:** the Result column is filled with PASS/FAIL on green or red shading, followed by a summary line and the sign-off.

## Sheet figures

- **Insert ▸ Sheet figure…** (or `/sheet`) picks a `.pysheet` or `.xlsx` workbook. A copy is embedded in the `.pyreport`.
  - Choose the sheet and a range (empty: the print area, else everything used) or one of the sheet's charts, and whether the export makes a Word table or a picture. A preview shows the result.
  - An `.xlsx` dropped as a data file can become a sheet figure too.
- **In the editor** the whole sheet is drawn in a frame of fixed height with row and column headers. Drag (or scroll) to pan; the figure's range is outlined and the rest dimmed. Double-click to choose another range.
- **Values only:** PyReport never recalculates. It shows PySheet's cached results and Excel's cached values (number formats, fonts, fills, borders, merges and column widths as in the workbook). A workbook saved without calculating gets a warning under the figure and in the export log.
- **Charts:** a PySheet chart is used from the picture cached in the workbook. Excel charts are drawn by Excel itself in a hidden helper process, in the background, and the pictures are kept in the `.pyreport`. Without Excel the figure shows a placeholder.
- **Edit workbook** (on the figure, or in its dialog) writes the workbook to a work folder and opens it in PySheet or Excel. Each save there is copied back into the report, the figure is redrawn and the report is marked modified. Closing the report while a workbook is open there asks first.
  - PySheet is started from the `pysheet_executable` setting, else `PySheet.exe` next to PyReport, else `python -m pysheet`.
- **In code:** `workbook("tbl:budget")` (a figure's label) or `workbook("budget.xlsx")` / `workbook("budget")` (the file name):
  - `wb["B4"]` (the figure's sheet) or `wb["Results!B4"]`, `wb["'Raw data'!A1"]`: a cached value
  - `wb.range("A1:C5", header=True)`: a DataFrame (a list of rows without Pandas)
  - `wb.table()`: the figure's own range, first row as the header; `wb.sheets`
- **In Word:** a range becomes a native, editable table with the workbook's formatting (merged cells, fills, borders, alignment, column widths) for up to 400 cells. Bigger ranges and `as=image` figures become a 300 dpi picture; charts become pictures.

## Export (DOCX and PDF)

- **Profiles:** File ▸ **Template profiles…** creates a profile from your `.dotx`/`.docx`.
  - It reads the template's content controls, bookmarks, styles and properties, and maps the controls it recognises (Title, DocNo, Revision, Author, Approver, Date, body, a revision table) to the document properties.
  - You can adjust the mapping, styles, numbering formats ("Figure {chapter}-{n}" with per-chapter numbering), what code blocks show by default, the table caption position and an optional CSL style.
  - "Create the sample template" makes a company-style example to try it with.
- **File ▸ Export… (Ctrl+Shift+E)** writes DOCX and/or PDF.
  - You can tick **Run all code from a fresh session first**. The profile you choose is remembered per document.
  - If the export finds problems (an empty required property, a broken reference, a field without a value, a code block that failed), they're shown before anything is written, and you can cancel or export anyway. A log follows every export.
- **The DOCX** is your real template, filled in:
  - content controls and document properties come from the front matter, and the revision table from `revisions`; empty properties leave no placeholder text
  - the report goes in place of the body control
  - it uses your styles; numbering comes from the template's headings
  - captions are `SEQ` fields in `_Ref` bookmarks; cross-references are `REF`/`PAGEREF` fields; the table of contents is a `TOC` field
  - equations are native Word equations; pictures, plots, DataFrame tables and printed output are included
  - the text, headings and tables stay editable
- **Code blocks:** when `show` is not set, a block labelled `code:` (a listing) shows its code and other blocks follow the profile's default (output only). An explicit `show=` always wins.
- **The PDF** is made by Word, in a helper process with a time limit. Word updates every field and the table of contents (twice), saves the DOCX with the updated numbers, and writes the PDF with heading bookmarks.
- **Citations:** in-text citations are IEEE-style numbers. The bibliography uses PyReport's IEEE-like format, or the CSL style the profile names (through citeproc-py). Only a Harvard style ships with citeproc-py, so no style is downloaded.

## The editor and offline use

The document canvas is TipTap 3 (ProseMirror) running in QtWebEngine. Every package bundled into `dist/editor.js` has a permissive licence (MIT); `dist/LICENSES.txt` lists them, and the build fails if any other licence turns up. TipTap's paid cloud services are not used.

Nothing in the editor touches the network:
- the page and its fonts load from `pyreport-app://`, pictures from `pyreport-asset://`, both served by Python from local files and the open document
- a request interceptor blocks every other URL, and the page's Content Security Policy forbids connections
- the web profile is off the record: no cache, cookies or storage on disk
- `tests/test_gui.py::test_offline_everything_else_is_blocked` checks this

Only changing the editor's JavaScript needs Node and the internet, to install packages:

```powershell
cd pyreport\editor_web
npm install
npm run build      # writes dist/ (commit it)
```

In code blocks: CodeMirror 6 with Python highlighting, auto-indent, bracket matching and completions from the running session (Ctrl+Space). Undo and redo apply to the whole document.

Keyboard: the usual editing keys (Ctrl+B/I/U, Ctrl+Z/Y, Tab in lists), `/` for the block menu, `$x$` for inline math, double-click math, fields and references to edit them, drag the ⡇ handle to move a block, **Alt+Enter** (or the + next to the handle) adds a text line below the current block and **Alt+Shift+Enter** one above (also inside code blocks), paste or drop pictures. Ctrl+Shift+M shows the Markdown source.

## Development

```powershell
..\.venv\Scripts\python -m pip install -e ..\shared -e .[dev]
..\.venv\Scripts\python -m pytest -q
```

The suite includes the **user-journey tests** (`tests/test_user_journey.py`), which drive the real window with key presses, clicks, menus and dialogs; they run headless by default and in real windows with `PYREPORT_TEST_SCREEN=1`. See [docs/development.md](docs/development.md) for the opt-in tests, the editor bundle, the CI build and the release checklist.
