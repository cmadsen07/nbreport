# PyReport: specification

**Status:** draft 1, 2026-11-28. Based on the requirements interview. Open questions are listed in §14.

> **Note (nbreport kit):** PySheet has since been removed from this repository. PyReport now reads only `.xlsx` workbooks for sheet figures and has its own CSV import wizard; the parts below that mention PySheet describe the original design.

PyReport is a desktop report editor for engineering work. One document holds formatted text, Python code that runs inside the document, measurement data and tables, pictures and sketches, and spreadsheets shown as figures. It exports to DOCX through the company Word template and to PDF through Word. It is built in Python, works offline, and targets Windows first, like PySheet.

---

## 1. Goals and non-goals

### Goals
1. **One document instead of four tools.** Writing, calculation, measurement records and spreadsheets live in one file that can be re-run.
2. **Feels like a formatted editor.** Text is edited WYSIWYG in blocks, as in Notion. Markdown is the storage format, not something you type.
3. **Reproducible numbers.** Values in the text come from code (inline fields), so the text and the results can't drift apart.
4. **Deliverables that follow the company template.** The DOCX is native and editable, the PDF is made by Word, and the title page fields are filled in automatically.
5. **Maintainable by a Python-only developer.** Everything except one small, vendored editor component is Python.

### Non-goals (for now)
- Several people editing at once, or cloud sync. The main user is one person.
- Talking to instruments live (VISA/SCPI).
- Editing spreadsheets inside PyReport. Workbooks are edited in PySheet or Excel.
- A PDF engine of its own. PDF always comes from Word.
- macOS and Linux. The code should not block them, but Word COM is Windows-only.
- Importing DOCX back into PyReport.

---

## 2. Relationship to PySheet

PyReport is a **separate application** that shares a core package with PySheet.

```
shared/pyshared/     shared package (name to be decided), extracted from PySheet 1.4.0 in M0
  kernel/            framing, protocol base, host (worker host + interrupts, serve(session_factory)),
                     values encoding, plotting capture, completion, csvio, codeexec
  runtime/           environment.py (KernelSpec, interpreter resolution and probing), process.py (WorkerProcess)
  security/          trust store for any document with executable_items()
  persistence/       container.py: atomic verified write, in-place fallback for network shares, allow-listed reader
  app/               paths (AppIdentity, portable / %APPDATA%), logs, settings base, recovery autosave
  gui/               MathText LaTeX rendering
pysheet/             unchanged behaviour, now configures and imports pyshared
pyreport/            the new app
```

- Extraction is milestone M0. It succeeds when PySheet's tests give the same results as before and its portable build still passes the self-test.
- **Stays in PySheet:** the workbook model, the HTML/xlsx exports and the code editor and console widgets. The widgets have PySheet's cell API hard-coded (highlighting, completions, traceback file names). PyReport turned out not to need them (decided in M3): its code blocks use CodeMirror inside the document, and its console is a small widget of its own (`pyreport/gui/kernel_widgets.py`). They can still be shared later if a third tool needs them. In M8, PyReport imports PySheet's headless modules (`pysheet.core`, `pysheet.persistence`) to read and render `.pysheet` workbooks. There is no point copying the workbook model.
- PySheet's workbook session (`kernel/session.py`) stays in PySheet. PyReport gets its own `NotebookSession` (§6), built on the same framing, values and plotting modules.
- PyReport launches `PySheet.exe` (path in settings) to edit embedded `.pysheet` workbooks. It never imports PySheet's GUI.

---

## 3. Technology

| Area | Choice | Why |
|---|---|---|
| Application shell | **PySide6** | Same as PySheet: menus, docks, dialogs, settings, kernel management, all in Python |
| Document canvas | **QtWebEngine** page that hosts **TipTap** (ProseMirror) | A mature block/WYSIWYG editor. Writing one in Qt widgets would be a large project of its own |
| Python ↔ editor | **QWebChannel** with a small, versioned message API (§5.4) | Keeps the JS thin and generic |
| Math in the editor | KaTeX (vendored) | Fast, offline |
| Markdown parsing | `markdown-it-py` + `mdit-py-plugins` (front matter, dollarmath, attrs, container, footnote) | Pure Python |
| DOCX writing | `python-docx` + `lxml` for content controls, fields and OMML | Opens the real template, so headers, footers, title page and styles are kept |
| Equations in DOCX | LaTeX → MathML (`latex2mathml`) → OMML (Office's `MML2OMML.XSL`) | Native Word equations; falls back to a MathText image |
| Citations | `citeproc-py` + CSL styles (IEEE by default); `bibtexparser` for `.bib` | Pure Python |
| PDF and field update | Word COM through `pywin32`, run in a helper process | Exactly the Word look; updates TOC and fields |
| xlsx reading | `openpyxl` | Cached values, formats, merged cells |
| Picture work | Pillow + Qt (`QGraphicsScene`) | Annotation and sketch editors are Python/Qt dialogs, not JS |
| Tests | pytest, pytest-qt | As in PySheet |
| Packaging | PyInstaller, portable folder | As in PySheet (QtWebEngine adds about 150 MB) |

### The JavaScript boundary
- All JS lives in `pyreport/editor_web/`. It is a small npm project whose **built bundle `dist/editor.js` is committed**. Node is needed only to change the editor, never to build or run the app.
- The JS does three things: set up TipTap with the node types in §5.2, render node views from **HTML that Python supplies**, and forward events over the bridge.
- Python does everything else: parsing, serialising, numbering, rendering outputs, export, files.
- Target size of the glue code is about 1,500 lines of JS. Each feature milestone should mostly add Python.

---

## 4. File format: `.pyreport`

A ZIP container. It reuses the shared persistence helpers: write a temp file, validate it, swap it in atomically, fall back to writing in place on network shares, and save in the background from a snapshot.

```
manifest.json                format id "pyreport", format version, app version, document id, timestamps
document.md                  the document in PyReport Markdown (§5.1): the single source of truth
assets/index.json            asset id → {kind, original name, mime, size, sha256, metadata}
assets/<id>.<ext>            pictures, data files (csv, txt, sNp, xlsx), sketches (.json + rendered .png)
annotations/<asset-id>.json  vector annotation layers for pictures (non-destructive)
workbooks/index.json         workbook id → {name, ext, size, sha256}
workbooks/<id>.pysheet|.xlsx embedded workbooks for sheet figures
workbooks/<id>.render/       cached figure renders (HTML for the editor, PNG/table JSON for export)
outputs/<block-id>/          last outputs of code blocks: outputs.json + <n>.bin blobs (":" in ids is written "+")
cache/fields.json            last values of inline fields, with freshness
refs/library.json            in-document reference list (CSL-JSON)
refs/*.bib                   imported BibTeX (kept for re-import)
settings/document.json       Python interpreter override, template profile, export options
```

Rules (same as PySheet):
- **Loading never executes code or unpickles.** Member names are allow-listed, sizes are bounded, JSON is schema-checked.
- Unknown members are kept on save, so a newer version doesn't lose data written by an older one.
- `outputs/`, `cache/` and `*.render/` can always be rebuilt. If one of them is missing or corrupt, the document still opens.
- Recovery autosave runs every N minutes into the app's recovery folder.

---

## 5. Document model and editor

### 5.1 PyReport Markdown

Pandoc-compatible wherever possible, so the file stays readable and Pandoc could read most of it.

````markdown
---
title: Link budget verification
docno: TR-2026-0142
revision: B
author: ...
approver: ...
date: 2026-11-28
revisions:
  - {rev: A, date: 2026-10-02, text: First issue}
  - {rev: B, date: 2026-11-28, text: Added measurements}
template: company-report
---

# Introduction {#sec:intro}

Text with **bold**, *italic*, `code`, a citation [@iec61000-4-2], a cross-reference
to @fig:gain and @tbl:meas, inline math $f_c$, and a field {=gain_db:.1f} dB.

```python {#code:load show=output}
import numpy as np
gain_db = 20 * np.log10(abs(s21)).max()
```

```python {#fig:gain show=output caption="Measured gain versus frequency."}
plot_gain(s)
```

::: figure {#fig:setup}
![](asset:3f2a9c){width=80%}
Test setup on the bench.
:::

::: grid {#fig:pcb cols=2}
![Top side](asset:aa01)
![Bottom side](asset:aa02)
Board photos.
:::

::: sheet {#tbl:budget src=workbook:7c1d range="Results!A1:F30" as=table}
Link budget.
:::

::: measurement {#tbl:meas mode=protocol}
| Parameter | Unit | Min | Nom | Max | Measured |
|---|---|---|---|---|---|
| Gain | dB | 18 | 20 | 22 | 19.6 |
:::

$$ P_r = P_t + G_t + G_r - L_{fs} $$ {#eq:friis}

[TOC]

::: bibliography
:::
````

- **Block IDs and labels.** A block that can be referenced (heading, code, figure, table, equation, sheet, measurement) carries `{#prefix:name}`. The prefixes `sec`, `fig`, `tbl`, `eq`, `code` drive numbering. Blocks that own data stored outside the text (code blocks, sheet figures, measurement tables) always get an id, a hidden one (`{#_b7f3a1c2}`) if they have no label, so outputs stay attached to the right block when blocks move. Renaming a label must move its outputs too (the editor bridge does that in M2/M3).
- **Inline fields.** `{=expr}` or `{=expr:format}` is evaluated in the document's Python session. Fields are executable content and count toward trust.
- **Assets** are referenced as `asset:<id>` and workbooks as `workbook:<id>`, never by file path. Ids are content hashes, so the same picture is stored once.
- **Canonical form (M1).** The model is ProseMirror JSON, and Markdown is converted to and from it in Python. `parse(to_markdown(d)) == normalize(d)` for every valid document, where `normalize` lists what Markdown can't keep (e.g. whitespace at the edges of bold text). Property tests check this. Emphasis that CommonMark's delimiter rules can't express is written as `[text]{.bold}`, links are nested inside emphasis (never the other way round), and underline is always `[text]{.underline}`. The full dialect is in `pyreport/README.md`.

### 5.2 Block types (editor nodes)

| Node | Edited how | Notes |
|---|---|---|
| Paragraph, heading 1–6, lists, task list, quote, horizontal rule | WYSIWYG | Headings can carry a `sec:` label |
| Simple table | WYSIWYG grid | Optional caption and `tbl:` label |
| Inline math / display equation | Click to edit LaTeX source, KaTeX preview | `eq:` label, numbered |
| Citation, cross-reference | Inline chips. Typing `@` gives an autocomplete of labels and citation keys | Rendered as "Figure 3" or "[4]" using live numbering |
| Inline field | Chip showing the last value. Grey means stale, red means error | Hover shows the expression |
| Code block | Code editor (CodeMirror 6 in the node view) with run button, execution count and outputs below | `show=code+output|output|none` per block. Caption and `fig:` label make its output a figure |
| Figure | Picture, caption, width | Double-click opens the annotation editor (Qt) |
| Grid figure | 2–4 columns of pictures with sub-captions (a), (b)… | |
| Sketch | Like a figure, but the source is a vector sketch | Double-click opens the sketch editor (Qt) |
| Sheet figure | Scrollable HTML render of the workbook in a frame of fixed height. The print range is outlined | "Edit" opens PySheet/Excel (§9) |
| Measurement table | Typed grid (§8) | Pass/fail colouring |
| TOC, bibliography, page break | Placeholders | Rendered in full on export |

Inserting blocks: type `/` for a menu, use the Insert menu, or paste (pictures, CSV text, files). Blocks can be dragged by their handles.

### 5.3 State, undo and outputs
- The editor holds the live ProseMirror document. **Undo/redo is ProseMirror history**, covering text and block attributes.
- Python keeps a mirror of the document JSON, updated by debounced `doc_changed` messages. Python owns saving, export, numbering and the asset store.
- **Code outputs, field values and sheet renders are not part of the document.** They live in Python stores keyed by block id and are pushed into node views, so they never enter undo history and never mark text as edited.
- Markdown ↔ ProseMirror JSON conversion is done **in Python** (`pyreport/model/convert.py`). The JS never sees Markdown.
- A **Source view** (Qt plain-text editor) shows `document.md` and can edit it. Applying the edit re-parses and reloads the editor (one undo step).

### 5.4 Bridge API (version 1)

JS → Python: `ready`, `doc_changed(json)`, `run_block(id)`, `run_all`, `run_above(id)`, `interrupt`, `open_editor(id)` (picture, sketch, sheet, measurement-table dialogs), `insert_request(kind)`, `paste(mime, data)`, `request_render(id)`, `complete(code, cursor)`, `select(id)`.

Python → JS: `load(json)`, `apply_replace(json)` (after a Source-view edit), `set_output(id, html, meta)`, `set_field(id, text, state)`, `set_render(id, html)`, `set_numbering(map label → "Figure 3")`, `set_status(id, state)`, `completion(items)`, `insert(node json)`.

Everything Python sends as HTML is generated by Python and sanitised. The web page cannot reach the network: requests are intercepted, and assets load through a local `pyreport-asset://` scheme.

### 5.5 App window
- Centre: the document. Left dock: outline (headings, figures, tables) and a list of labels. Right dock: document properties (front matter form, template profile, interpreter), references, assets.
- Bottom dock: kernel console (stdout of all runs, a REPL into the session), with the same console widget as PySheet.
- Status bar: kernel state, trust state, save state, word count.
- Find and replace; spell check through QtWebEngine with offline dictionaries (languages to be decided).

---

## 6. Code execution

- **One Python session per document**, in a worker process. It uses the shared `WorkerProcess` and framing, with `NotebookSession` as the session class.
- **Interpreter:** the user's own environment (venv, conda or system Python ≥ 3.11). The interpreter is resolved from the document setting, then the global setting. On first use a dialog lists discovered interpreters (`discover_interpreters`) and probes the chosen one. The kernel code is put on the path at launch, as in PySheet, so **nothing has to be installed into the environment**. Package hints come from `missing_package_hint`.
- **Manual, Jupyter-style:** Run block (Ctrl+Enter), Run and advance (Shift+Enter), Run all, Run above, Run below, Interrupt, Restart. Each block shows an execution count. A block edited after its run is marked stale, and so are inline fields that may depend on it (best effort: name analysis, as in PySheet's `_uses_name`).
- **Outputs:** stdout/stderr, the last expression's value, `display(obj, …)`, Matplotlib figures (PNG for the editor, plus SVG/EMF or high-dpi PNG for export), DataFrames (rendered as a table and also exportable as a native Word table), LaTeX/`Math` objects, and errors with tracebacks trimmed to user code.
- **Inline fields** are evaluated after each run of a block that may change their names, and with *Update fields* (F9). Values are cached in `cache/fields.json` and shown even without a running kernel.
- **The `report` API inside the kernel:**
  - `asset_path(name_or_id)`: a temporary file path for an embedded data file
  - `data(name)`: a DataFrame from a CSV/TXT asset using its stored import settings (reuses `csvio`)
  - `touchstone(name)`: a `skrf.Network` if scikit-rf is installed, otherwise frequency and S-parameter arrays
  - `workbook(label)["Sheet!B4"]` / `.range("A1:F30")`: cached values of an embedded workbook (no recalculation)
  - `table(label)`: a measurement or simple table as a DataFrame (units in column metadata)
  - `display(obj, caption=None)`
- **Trust:** the fingerprint covers code blocks and field expressions. Opening an untrusted document shows cached outputs and field values but runs nothing until the user trusts it. This is the same store and prompt as PySheet, and it is not a sandbox.
- **Export run:** the export dialog has *Run all from a fresh session first* (off by default). It is recommended for issued revisions, and the export log records whether it was used.

---

## 7. Document structure

- **Numbering:** Python computes numbering from the document order and pushes it to the editor, so captions and references always show the right numbers while you edit. Formats come from the template profile, e.g. `Figure {chapter}-{n}` or `Figure {n}`.
- **Cross-references:** `@fig:x` / `[@fig:x]`, with variants `@fig:x[page]` and `@fig:x[number]` (number only). A broken reference shows red in the editor and is listed in a *Problems* panel. Export refuses to run with broken references unless the user confirms.
- **TOC:** a `[TOC]` block becomes a Word TOC field.
- **Citations:** `[@key]`, `[@key, p. 4]`, `[@a; @b]`. The library is a per-document CSL-JSON list, edited in the References dock (fields for standard, datasheet, web, article). A `.bib` file can be imported or re-synced into it. The CSL style is set by the template profile.
- **Document properties:** the front matter is edited as a form in the Properties dock. The template profile declares which fields exist (§10.2) and which are required for export.

---

## 8. Measurement tables

A `measurement` block is a typed table.

- **Column roles:** `label`, `unit`, `min`, `nom`, `max`, `measured`, `result` (computed), `note`, plus free columns. The column roles are set in the block's settings and stored in the Markdown header row attributes.
- **Values** carry units and a display precision per column or cell. Numbers are stored exactly as typed; formatting is applied at display.
- **Verdict:** `result` is PASS when min ≤ measured ≤ max (each bound optional), FAIL otherwise, and empty when nothing has been measured. It shows green or red. The block has a summary line ("12 / 12 pass"), and a document-level `{=verdict()}` field gives the overall result.
- **Measured values can come from code:** a cell can contain `{=expr}`, which is a field.
- **Protocol mode** (`mode=protocol`): the structure is locked. Only `measured`, `note` and sign-off fields can be edited, and Tab moves between empty result cells. Sign-off fields (tested by, date, equipment IDs) live in the block footer.
- **Code-generated tables:** `display(df, style="measurement", limits=…)` renders a DataFrame in the same style. *Convert to measurement table* freezes it into a block.
- **Data import:** drop or paste a CSV/TXT file and the PySheet import wizard opens (reused). The result is stored as an asset. The app then offers to insert either a code block (`df = data("run3.csv")`) or a simple table. Touchstone files are stored as assets and get a starter plotting code block. xlsx data files are stored as assets for `data()` or inserted as sheet figures.

---

## 9. Sheet figures

- **Insert:** pick a `.pysheet` or `.xlsx`. A copy is embedded in `workbooks/`. Then choose the sheet and print range, shown as table or picture (`as=table|image`), plus caption and label.
- **In the editor:** a frame of fixed height with the whole sheet rendered as HTML. You can scroll and pan, and the figure's range is outlined (the rest is dimmed). Both kinds are read into one model (`pyreport/sheets.py`) and rendered by the same code: `.pysheet` through PySheet's headless modules (its cached results, styles and number formats, the helpers its HTML export uses), xlsx through `openpyxl` (values, number formats, fonts, fills, borders, merges, widths). *As built (M8):* instead of lazy tiles, the editor draws at most the first 500 rows and 60 columns, with a note when a sheet is cut; the frame's DOM is kept per figure, so edits elsewhere don't redraw it.
- **Charts as figures:** a PySheet chart is used from its cached image in the workbook. An Excel chart is exported to an image through Excel COM when Excel is installed (`export/excel_charts.py`, a helper process run in the background; the pictures are kept as renders named after the workbook's content, so an edited workbook gets fresh ones); otherwise a placeholder with a warning is shown. A figure names its chart with `chart=`: the chart's cell for PySheet (`chart=D1`), its position on the sheet for Excel (`chart=1`).
- **Edit out:** *Edit* extracts the workbook to a work folder, then opens it in PySheet.exe or Excel and watches it with `QFileSystemWatcher`. Each save there is copied back into the document, the render is refreshed and the document is marked modified. Closing the report while a workbook is being edited asks first.
- **Values only:** PyReport never recalculates workbooks. It uses PySheet's cached results and Excel's cached values. A warning appears if the workbook was saved without calculating (PySheet freshness flags; `openpyxl` cells without cached values).
- **Export:** `as=table` becomes a native Word table with formatting, which is the default for ranges up to about 400 cells. `as=image` becomes a high-dpi picture.

---

## 10. Export

### 10.1 DOCX
1. Open the template (`.dotx` or `.docx`) named by the document's template profile. The template's styles, numbering, headers, footers, sections and title page stay as they are.
2. **Fill content controls:** for each mapping in the profile (§10.2), set the content control (matched by tag, or by title), the document property or the custom property. Repeating controls are supported for the revision history table, or a table with a known tag is filled row by row.
3. **Insert the body** at the content control or bookmark the profile names (default: tag `body`). Without one, the body goes at the end.
4. **Map blocks to Word:**
   - Headings use the template's heading styles, with their linked multilevel numbering if present. Labelled sections get `_Ref` bookmarks.
   - Paragraphs and lists use the profile's paragraph and list styles.
   - Simple and measurement tables become native tables with the profile's table style. PASS/FAIL cells get the profile's colours.
   - Figures and code outputs become pictures (PNG at 300 dpi, or EMF for Matplotlib when available).
   - Captions use the *Caption* style with a `SEQ` field (and `STYLEREF` for chapter numbering) and a bookmark.
   - Cross-references become `REF` fields to the bookmarks. Citations become text from citeproc, and the bibliography a styled list.
   - Equations become OMML; numbered display equations go in the profile's equation layout (tab stops or a table).
   - Code blocks with `show=code…` use a *Code* style, which is created if the template lacks it.
   - Inline fields become plain text with the cached value.
   - `[TOC]` becomes a TOC field.
5. Set `w:updateFields` so Word refreshes fields on open, then save atomically.
6. **Export log:** warnings such as stale fields, stale outputs, broken references, missing styles and an Excel chart that could not be rendered. It is shown at the end and stored in the bundle with the timestamp.

### 10.2 Template profiles
A template profile is a small JSON file next to the template, managed in *Preferences → Templates*:

```json
{
  "name": "company-report",
  "template": "C:/Templates/Company Report.dotx",
  "body": {"content_control_tag": "body"},
  "fields": {
    "title":    {"content_control_tag": "Title", "required": true},
    "docno":    {"content_control_tag": "DocNo", "required": true},
    "revision": {"document_property": "Revision"},
    "author":   {"content_control_tag": "Author"}
  },
  "revision_table": {"table_tag": "RevHistory", "columns": ["rev", "date", "text"]},
  "styles": {"heading": ["Heading 1", "Heading 2", "Heading 3"], "body": "Body Text",
             "caption": "Caption", "code": "Code", "table": "Company Table"},
  "numbering": {"figure": "Figure {chapter}-{n}", "table": "Table {chapter}-{n}", "equation": "({n})"},
  "csl": "ieee.csl",
  "code_default": "output"
}
```

A *Template inspector* lists the template's content controls (tag and title), bookmarks, styles and custom properties, so the profile can be filled in without opening the XML.

### 10.3 PDF
- Export DOCX as in §10.1. Then a helper process drives Word through COM (`pywin32`): open the file hidden, update all fields twice, update the TOC, save, `ExportAsFixedFormat` to PDF with bookmarks from headings, then close.
- Runs in the background with a timeout. If Word is missing or fails, the DOCX is kept and the error is reported.
- Option: *Also keep the DOCX* (on by default).

---

## 11. Pictures, annotation and sketches

- **Paste** (screenshots, image files, images from other programs) or drop. The original goes into `assets/` unchanged. Width is set in % of the text width; caption and label are optional.
- **Annotation editor** (Qt dialog): arrows, rectangles, ellipses, text callouts, numbered markers, highlight, crop, and blur for redaction. Annotations are stored as vectors in `annotations/<id>.json`, never burned into the original. The composited PNG is made on demand for the editor and for export.
- **Grid figure:** 2–4 columns with sub-captions (a), (b)…, referenceable as `@fig:pcb` and `@fig:pcb.a`.
- **Sketch editor** (Qt dialog, same canvas code as annotation; a sketch is stored as a blank picture of kind `sketch` with an annotation layer, so storage and rendering are shared): freehand pen with smoothing, line, arrow, rectangle, ellipse, text, a snap grid, a few colours and stroke widths, undo. The result is stored as vectors plus a rendered PNG and inserted as a sketch block.

---

## 12. Security and robustness
- Code runs only in trusted documents (§6). Trust covers code blocks and field expressions. Measurement tables and sheet figures hold data only.
- Embedded workbooks keep PySheet's own trust model when opened in PySheet.
- Opening a file never runs code, and the web page has no network access (§5.4).
- The Word and Excel COM helpers run out of process with timeouts, so a hung Office never freezes the editor.
- Background saving, recovery autosave and the network-share fallback come from the shared core.
- Logs go to the app's log folder, as in PySheet.

---

## 13. Milestones

Each milestone ends with passing tests and a short demo document in `examples/`.

| # | Milestone | Done when |
|---|---|---|
| **M0** ✓ | Extract the shared core from PySheet | `pyshared` package exists; PySheet imports it; PySheet's tests give the same results as before (215 pass; 2 GUI tests fail on PySide6 6.11 before and after) and the frozen self-test passes |
| **M1** ✓ | Document model and file format (no GUI) | PyReport Markdown parser and serializer, Markdown ↔ ProseMirror JSON in Python, `.pyreport` read/write with allow-list. Round-trip property tests pass |
| **M2** ✓ | App shell and editor | PySide6 window, QtWebEngine + TipTap bundle, text blocks, headings, lists, simple tables, math, pasted pictures with caption, slash menu, drag handles, undo, save/open, background save, recovery, Source view, outline dock |
| **M3** ✓ | Code blocks and kernel | `NotebookSession` in the user's interpreter, interpreter dialog, run/run all/interrupt/restart, outputs (text, plots, DataFrames, errors), inline fields, stale markers, trust prompt, console dock, completion |
| **M4** ✓ | Document structure | Labels, live numbering, cross-references with autocomplete, Problems panel, TOC block, front matter form, references dock with CSL-JSON and `.bib` import, citations |
| **M5** ✓ | DOCX and PDF export | Template profiles and inspector, content controls and revision table, style mapping, SEQ/REF/TOC fields, OMML equations, citeproc bibliography, Word COM PDF, export log. **→ Release 0.1 (MVP)** |
| M6 ✓ | Pictures and sketches | Annotation editor, grid figures, sketch editor, export compositing |
| M7 ✓ | Data import and measurement tables | Import wizard reuse, `data()` / `touchstone()`, measurement block, protocol mode, verdicts, `display(df, style="measurement")` |
| M8 ✓ | Sheet figures | Embedding, HTML render with panning, print range, edit out with file watching, charts (PySheet cached and Excel COM), `workbook()` API, Word table/image export |
| M9 ✓ | Release polish | Self-test (`--self-test`), portable PyInstaller build, CI, README, release checklist. **→ Release 1.0** *As built:* the portable build runs in CI only and never writes into the repository (both build scripts refuse such an output folder); Word and Excel run through a small console helper (`pyreport-helper.exe`) in the portable build; a user-journey test suite drives the real window with key presses, clicks, menus and dialogs, headless in CI and on screen with `PYREPORT_TEST_SCREEN=1`; the user guide lives in `pyreport/docs/` and is shown by Help ▸ User guide. |

M0 and M1 have no GUI, so they can be built and tested fully before any editor work starts.

---

## 14. Open questions
1. **Name** of the shared package (`pyshared` is a placeholder) and of the app.
2. **Word template:** share a copy with anything sensitive removed, so the first template profile can be built and tested in M5.
3. **Spell-check languages:** English only, or Danish as well?
4. **Bundled fallback interpreter:** you chose your own environment. Should the app still keep PySheet's built-in interpreter as a fallback when none is configured (which makes the portable build larger), or require an environment?
5. **Code font, page width and look of the editor:** follow the Word template (fonts, margins), or a clean editor look of its own?
6. **Equation numbering** layout in Word: right-aligned tab stop, or a 3-column borderless table (the company template may decide this).
7. **Office versions** on your machines (Word/Excel 2016+, Microsoft 365?). This affects the COM calls and `MML2OMML.XSL` lookup.
