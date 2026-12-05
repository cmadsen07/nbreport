# How nbreport works: the parts and how they interact

This guide explains how the pieces of nbreport fit together: what happens when you run a cell, export a report, make a template from Word, or type in VS Code. It shows the data that passes between the pieces, with real examples, and which rules exist twice and must stay in step.

For what each single function does, see [REFERENCE.md](REFERENCE.md): every function, with its signature, a description and where it is called from. That file is generated from the code (`python tools/gen_reference.py`), so it is always complete. This file is written by hand and explains the connections.

Not covered: Excel ranges (`sheet()`, `read_range()`, which you plan to replace with xlwings) and the PyReport desktop application.

## Contents

1. [The big picture](#1-the-big-picture)
2. [The report folder](#2-the-report-folder)
3. [The data that flows between the parts](#3-the-data-that-flows-between-the-parts)
4. [Running a cell](#4-running-a-cell)
5. [Exporting a report](#5-exporting-a-report)
6. [Making a template from a Word document](#6-making-a-template-from-a-word-document)
7. [The VS Code extension](#7-the-vs-code-extension)
8. [The other commands](#8-the-other-commands)
9. [Rules that exist twice](#9-rules-that-exist-twice)
10. [Errors and messages](#10-errors-and-messages)
11. [Where to change things](#11-where-to-change-things)
12. [Tests and documentation](#12-tests-and-documentation)

---

## 1. The big picture

There are four places where code runs:

```
 ┌─ VS Code ────────────────────────────────────────────────────────────────────────────────┐
 │                                                                                          │
 │  report.ipynb                     extension host                   notebook view         │
 │  ┌──────────────┐  cells, edits   ┌──────────────────────┐ numbers ┌──────────────────┐ │
 │  │ raw cell     │ ──────────────► │ extension.js         │ ──────► │ renderer.js      │ │
 │  │ Markdown     │                 │  numbering.js        │ message │  draws Markdown  │ │
 │  │ code + output│                 │  (same rules as the  │ ◄────── │  cells: @fig:x → │ │
 │  └──────┬───────┘                 │   Word export)       │ "ready" │  "Figure 1"      │ │
 │         │ runs in                 └─────────┬────────────┘         └──────────────────┘ │
 │         ▼                                   │ python -m nbreport references --json       │
 │  ① Jupyter kernel (Python)                  ▼                                            │
 │    from nbreport import picture, table, figure_grid, measurement_table, export_report    │
 │    outputs carry nbreport data (MIME types) and captions                                 │
 │                                                                                          │
 │  tasks (Ctrl+Shift+B) ───► ② python -m nbreport export / template / new / …             │
 └──────────────────────────────────────────────────────────────────────────────────────────┘

 ② the command line (Python, a separate process)
    notebook ──convert.py──► PyReport Markdown ──markdown_in──► document JSON ┐
                             + pictures, outputs, references (bundle)         │
    Word template + profile .json ──────────────────────────────────────────► docx_writer ──► report.docx
                                                                                             └─ Word ──► .pdf
```

1. **The Jupyter kernel** runs the code cells. nbreport's functions (`picture`, `table`, `figure_grid` …) show things in the notebook *and* attach structured data to the outputs, which the export reads later. The notebook file stores those outputs.
2. **The command line** (`python -m nbreport …`) reads the saved `.ipynb`. It never runs code: it uses the outputs stored in the file. That's why you **Run All and save** before exporting.
3. **The extension host** (`extension.js`) watches the open notebook and numbers it the same way the export will.
4. **The renderer** (`renderer.js`) draws Markdown cells inside the notebook view and shows those numbers.

**The key design decision:** nbreport has no Word writer of its own. `convert.py` turns the notebook into a PyReport document, and PyReport's existing export (`docx_writer.py`) writes Word. Numbering, captions, references, equations, templates and PDF all come from PyReport. nbreport is the bridge, and the extension makes the notebook show what the export will produce.

### Who calls whom (Python)

```
__main__.main ─┬─ export.export ─┬─ export.find_profile ── profile.list_profiles / wordtemplate.default_profile_name
               │                 ├─ convert.convert ── _Converter.convert ─┬─ markdown_cell / code_cell
               │                 │                                         ├─ references.load ── bibtex_to_csl
               │                 │                                         └─ ReportDocument.from_markdown ── markdown_in.parse
               │                 └─ docx_writer.export_docx ── DocxWriter.build ── structure.structure
               │                                               (+ word_pdf.convert_in_helper for the PDF)
               ├─ wordtemplate.make_profile ── convert_template, suggest_profile, Profile.save, write_check ── export.export
               ├─ references.notebook_references          (also used by the VS Code extension)
               ├─ files.new_report / pack / unpack / extract_attachments / annotate / new_sketch / write_vscode
               ├─ tour.new_tour ── tour_notebook_json, files.write_vscode
               └─ vsix.install ── vsix.build_vsix
```

---

## 2. The report folder

```
my-report/
  report.ipynb              the report: front matter (raw cell), Markdown cells, code cells with outputs
  images/                   pictures: picture("setup") → images/setup.png
    setup.png
    setup.annot.json        annotation layer (arrows, text, blur …) drawn on setup.png
    setup.orig.png          the original picture, kept when it is annotated
  data/                     data files: add_data(), CSV, Excel …
  references.bib            optional: the reference list (or references.yaml / .json, or in the front matter)
  .vscode/
    settings.json           python.defaultInterpreterPath: the Python with nbreport (written by nbreport new)
    tasks.json              Terminal ▸ Run Task: paste, annotate, export … (template.tasks_json)
  report.docx / report.pdf  written by the export
```

Template profiles live elsewhere, in `%APPDATA%\PyReport\templates` (`profile.profiles_dir()`):

```
templates/
  company.json              the profile (section 3.6)
  company/company.docx      the converted template (placeholders → content controls)
  company/company - check.docx   the check document
  default-profile.txt       the name of the default profile
```

---

## 3. The data that flows between the parts

### 3.1 The notebook (`.ipynb`)

A notebook is JSON (nbformat 4). nbreport reads three kinds of cells:

- **The raw cell at the top**, starting with `---`, is the *front matter*: YAML with `title`, `docno`, `revision`, `author`, `approver`, `date`, `revisions`, `references`, `template` and your own keys. `convert.front_matter()` reads it.
- **Markdown cells**: PyReport Markdown (CommonMark plus labels, references, captions, directives).
- **Code cells**: the code, its *option lines* at the top, and the *stored outputs*:

```python
#| label: fig:gain              ← cell_options() reads these lines
#| caption: Measured gain.
#| show: output                 (output | code+output | code | none)
#| export: false                (leave the cell out)
plt.plot(f, g)
```

### 3.2 Outputs with nbreport data (MIME bundles)

Jupyter stores every output as a *MIME bundle*: the same output in several formats, and the viewer picks one. nbreport's objects implement `_repr_mimebundle_` and add their own format next to the HTML that the notebook shows:

| MIME type | Made by | Read by | Holds |
|---|---|---|---|
| `application/vnd.nbreport.table+json` | `table()` (`figures.Table`) | `convert._Converter._table`, `numbering.js` | `{columns, rows}` as text |
| `application/vnd.nbreport.grid+json` | `figure_grid()` (`figures.FigureGrid`) | `convert._Converter._grid`, `numbering.js` | `{cols, images: [{path or data, caption, label}]}` |
| `application/vnd.nbreport.measurement+json` | `measurement_table()` | `convert._Converter._measurement`, `numbering.js` | `{columns, rows, roles, tested_by …}` |
| `application/vnd.nbreport.caption+json` | the caption hooks (`figures.Caption`) | `convert` *drops* it; `numbering.js` ignores it | `{label, caption}`; only for showing in the notebook, the export writes its own caption |
| `application/vnd.nbreport.sheet+json` | `sheet()` | (Excel; out of scope) | |

Ordinary outputs (`image/png`, `text/plain`, a DataFrame's `text/html`) are exported as they are: a picture becomes the figure, a DataFrame becomes a Word table.

### 3.3 PyReport Markdown: the intermediate text

`convert.py` turns the notebook into one PyReport Markdown text (`Converted.markdown`; useful when debugging). For this notebook:

- front matter: `title: Gain test`, `docno: TR-1`, one reference `ds`;
- Markdown cell: `# Results {#sec:res}` / `The gain is in @fig:gain and @tbl:lim, see [@ds].`;
- code cell `#| label: fig:gain` / `#| caption: Measured gain.` / `plt.plot(f, g)` with a PNG output;
- code cell `#| label: tbl:lim` / `#| caption: Limits.` / `table(limits)`

the real output is:

````markdown
---
title: Gain test
docno: TR-1
references:
- id: ds
  title: Data sheet
  company: Acme
---

# Results {#sec:res}

The gain is in @fig:gain and @tbl:lim, see [@ds].

```python {#fig:gain caption="Measured gain."}
plt.plot(f, g)
```

::: table {#tbl:lim}
| Item | Max |
| --- | --- |
| Gain | 20 |

Limits.
:::

# References

::: bibliography
:::
````

What happened:

- The figure cell became a **code block with the label and caption**. Its PNG output went into the bundle's outputs under the id `fig:gain`, and the export shows the output (not the code) because of `show` and the profile's `code_default`.
- `table()`'s output became a **`::: table` directive** with the caption.
- Because the text cites `[@ds]` and has no `::: bibliography`, a **References heading and the bibliography** were added at the end (`convert._with_bibliography`; the heading text comes from the profile's `bibliography_heading`).
- A picture alone in a Markdown paragraph (`![Caption](images/a.png){#fig:a}`) would become a `::: figure` directive, with the picture stored in the bundle as `asset:<id>`.

### 3.4 The document JSON and the bundle

`ReportDocument.from_markdown()` parses that text (`markdown_in.parse`) into **document JSON**: ProseMirror-style nodes, described in `schema.py`. The code block above becomes:

```json
{"type": "codeBlock",
 "attrs": {"id": "fig:gain", "language": "python", "show": null, "caption": "Measured gain.", "extra": {}},
 "content": [{"type": "text", "text": "plt.plot(f, g)"}]}
```

Block types include `paragraph`, `heading`, `codeBlock`, `mathBlock`, `figure`, `gridFigure`, `table`, `measurementTable`, `bibliography`, `toc`, `pageBreak` and `directive` (generic: `::: figures`, `::: tables`, `::: appendices` …). Inline types include `text` (with marks: bold, italic, code, link, highlight …), `image`, `mathInline`, `crossRef`, `citation` and `field`.

The **bundle** (`persistence/bundle.py`, class `Bundle`) holds everything the export needs:

| Part | Holds | Filled by |
|---|---|---|
| `document` | `ReportDocument`: `meta` (front matter) and `doc` (the JSON) | `_Converter._parse` |
| `assets` | pictures by content id (`asset:<id>` in the document) | `_Converter._picture`, `_grid` |
| `annotations` | annotation layers per picture | `_Converter._picture` (from `*.annot.json`) |
| `outputs` | stored outputs per code block id (`fig:gain` → PNG) | `_Converter.code_cell` |
| `library` | the reference list as CSL items | `references.load` |

### 3.5 The numbers: `structure()`

`pyreport.model.structure.structure(doc, library, formats, chapter_numbers)` is the **single source of all numbers**. It walks the document once and returns, among others:

```python
{"numbering": {"sec:res": "Section 1", "fig:gain": "Figure 1", "tbl:lim": "Table 1"},
 "numbers":   {"sec:res": "1", "fig:gain": "1", "tbl:lim": "1"},
 "citations": {"ds": "1"},
 "bibliography": [{"key": "ds", "number": "1", "known": True, "text": "Data sheet, Acme."}],
 "toc": [...], "appendices": {...}, "problems": [...]}
```

`DocxWriter` uses it for captions, references and the reference list. **`numbering.js` re-implements the same rules in JavaScript** for the live view (section 9).

### 3.6 The template profile (`<name>.json`)

A profile says how a Word template is filled. The template command writes one like this (shortened):

```json
{"name": "props",
 "template": "props/props.docx",
 "body": {"content_control_tag": "body"},
 "fields": {
   "title":   {"content_control_tag": "title", "required": true, "document_property": "title"},
   "docno":   {"content_control_tag": "docno", "required": true, "document_property": "Document Number"},
   "project_number": {"document_property": "ProjectNumber"}},
 "revision_table": {"table_caption": "Revisions", "columns": ["rev", "date", "text", "author"]},
 "styles": {"heading": ["Heading 1", "…"], "body": "Body Text", "caption": "Caption", "…": "…"},
 "numbering": {"fig": "Figure {n}", "tbl": "Table {n}", "…": "…"},
 "code_default": "output", "table_caption": "above", "bibliography_heading": "References"}
```

- **`fields`**: each front-matter key goes into a content control (by tag or title) and/or a document property. Custom properties are shown by `DOCPROPERTY` fields.
- **`body`**: where the report text goes (a block content control, or a bookmark).
- **`revision_table`**: the table whose template row is repeated for each entry of `revisions:`.

`profile.Profile` reads and writes it. Edit the `.json` by hand to change styles or caption formats.

### 3.7 Messages between the extension and the renderer

```js
// extension.js → renderer.js, after every (debounced) change
{type: "numbers",
 labels: {"fig:gain": {text: "Figure 1", number: "1", caption: "Measured gain."}, ...},
 citations: {"ds": {number: "1", text: "Data sheet, Acme.", author: "", known: true}},
 bibliography: [{number: "1", key: "ds", text: "...", known: true}],
 referencesKnown: true,
 lists: {toc: [{level, number, text, appendix, label}], fig: [{text, label}], tbl: [...], code: [...]}}

// renderer.js → extension.js
{type: "ready"}                                   // a renderer started: send me the numbers
{type: "applied", refs: [...], captions: [...]}  // what the elements now show (used by tests)
```

---

## 4. Running a cell

### Importing nbreport

`from nbreport import …` runs `nbreport/__init__.py`, which installs the **caption hooks** (`figures.install_captions`): two IPython event handlers that run before and after every cell.

### A cell with a caption

```python
#| label: fig:gain
#| caption: Measured gain.
plt.plot(f, g)
```

1. `figures._pre_run_cell` reads the option lines (`convert.cell_options`, the same parser the export uses). For a table label (`tbl:`), it shows the caption now, above the output.
2. The cell runs; matplotlib's inline backend shows the plot.
3. `figures._post_run_cell` shows the caption under the output: a `Caption` object, whose HTML starts with `<nbr-cap label="fig:gain">`. The renderer replaces that element with "Figure 1: " (the live number). Without the extension, the fallback "Figure (fig:gain): " shows.
4. The caption output also carries `CAPTION_MIME`, so `convert.py` can recognise it and drop it. The export writes its own caption.

### `picture("setup")`

`inputs.picture`:
1. Finds `images/setup.png`.
2. If the file doesn't exist, it takes the clipboard picture (`clipboard_png`, through Qt) and saves it there. `replace=True` takes a new one.
3. Returns a `Picture` object; its `_repr_mimebundle_` shows the PNG.

The PNG output is what the export uses (section 5). `annotate("setup")` opens PyReport's annotation window (`files.annotate` → `pyreport.gui.annotate_dialog`). It saves the drawing as `setup.annot.json`, keeps the original as `setup.orig.png`, and writes the annotated result into `setup.png`.

### `table(df)`, `figure_grid(...)`, `measurement_table(df)`

Each returns an object whose MIME bundle has HTML (shown) and nbreport JSON (exported); see section 3.2. `figure_grid` turns matplotlib figures into PNG (`_png_of_figure`) and closes them so they aren't shown twice.

---

## 5. Exporting a report

`python -m nbreport export report.ipynb [--pdf] [--profile NAME]`, or the task *Export report (Word)*, or `export_report()` in a cell.

```
__main__.main
 └─ export.export(nb_path, out_base, profile, pdf)
     1. convert.front_matter(read_notebook(nb))         read template: from the raw cell
     2. export.find_profile(--profile or template:)    which profile (see below)
     3. convert.convert(nb, bibliography_heading)      notebook → bundle
     4. docx_writer.export_docx(bundle, profile, tmp)  bundle → .docx (in a temp folder)
     5. word_pdf.convert_in_helper(tmp, .pdf)          only with --pdf: Word in a helper process
     6. copy report.docx next to the notebook; return (written files, log lines)
```

**Choosing the profile** (`find_profile`), in this order:
1. `--profile` (a name or a `.json` path);
2. `template:` in the front matter;
3. the only profile, if there is one;
4. the default profile (`default-profile.txt`);
5. with no profiles at all, PyReport's sample template.

With several profiles and none chosen, the export fails and lists them.

### Step 3: `convert()` in detail

`_Converter.convert`:

1. `_collect_aliases`: sub-figure labels of grids (`fig:gain` given as the third grid picture) are mapped to their grid position (`fig:board.c`), because PyReport numbers grid pictures that way.
2. For each cell:
   - **raw** (the first one starting with `---`): kept as the front matter.
   - **markdown** (`markdown_cell`):
     - aliases are rewritten;
     - "Table: …" captions next to pipe tables are kept with the table;
     - a picture alone in a paragraph becomes `::: figure` and the file is stored in the bundle (`_picture`, with its annotation layer);
     - pictures in text become inline pictures;
     - fenced code and code spans are left alone.
   - **code** (`code_cell`):
     - skipped with `#| export: false` or the tag `remove-cell`;
     - nbreport outputs become directives (`_table`, `_grid`, `_measurement`);
     - otherwise the cell becomes a fenced code block with `{#label show=… caption=…}`, and its outputs (`_outputs`: pictures, text, tables, errors; not captions) go into `bundle.outputs`;
     - a cell with no outputs is left out (setup code) unless `#| show: code`.
3. `references.load(front matter, folder)`: the reference list comes from `references:` (entries or file names) or from `references.yaml/.yml/.json/.bib` next to the notebook. It is converted to CSL items (`to_csl`, `bibtex_to_csl`) and stored in `bundle.library`.
4. `_parse`: everything is joined into PyReport Markdown and parsed (`ReportDocument.from_markdown`).
5. If there are citations but no `::: bibliography`, one is added at the end with the heading (before the appendices if there are any), and the text is parsed again.

### Step 4: `DocxWriter.build()` in detail

`DocxWriter.__init__` opens a copy of the template (a `.dotx` is read as `.docx`) and runs `structure()` with the profile's caption formats. `build()` then does this, in order:

1. **`fill_fields`**: each profile field gets its front-matter value, in a content control (`_set_control_text`) and/or a document property (`_set_property`, custom properties in `docProps/custom.xml`). An empty required field is an error; an empty optional one is a warning, and its place is cleared. A field named like a list (`toc`, from old profiles) becomes the contents.
2. **`fill_revision_table`**: the template row is copied once per `revisions:` entry.
3. **`blocks`**: each document block is turned into WordprocessingML (`block`):
   - headings use the template's heading styles and numbering, or "Appendix A" after `::: appendices`;
   - captions use `caption_para`: "Figure " plus a `SEQ` field, bookmarked so references can point to it;
   - references are written as placeholders first;
   - figures and pictures use `picture_runs` (annotations drawn on, width scaled);
   - equations use `math_block` (Word equations through MML2OMML);
   - code and outputs use `code_block` / `outputs`;
   - tables use `table`, grids use `grid`;
   - the reference list uses `bibliography`;
   - contents and lists use `list_block`, as placeholders.
4. **`_resolve_refs`**: each reference placeholder becomes a `REF` field to the bookmark (now that all bookmarks exist), with the cached text "Figure 1".
5. **`_resolve_lists`**: contents and list placeholders become `TOC` fields, filled with entries (headings, and the captions recorded in step 3).
6. **`_insert_body`**: the body goes where the profile says (the body content control, a bookmark, or the end).
7. **`_refresh_fields`**: fields already in the template get current values: `DOCPROPERTY` fields show the new property values, and `TOC` fields in the template body get entries.
8. **`_update_fields_on_open`**: Word offers to update fields when the file is opened (page numbers in the contents).

The log (`ExportLog`) collects info, warnings and errors. The document is written even when there are errors (section 10).

---

## 6. Making a template from a Word document

`python -m nbreport template "Company report.docx" --name company [--default] [--keep-content] [--no-check]`

```
wordtemplate.make_profile(src, name, keep_content, default, check)
 1. convert_template(src, <profiles>/company/company.docx)   the Word document → converted template + Report
     a. _body_place      {{body}} paragraph → block content control "body"; or, without it, from the first
                         Heading 1 to the end is removed (example text) and the control goes there
     b. _list_fields     {{toc}} / {{list_of_figures}} / {{list_of_tables}} (any spelling) → TOC fields,
                         each in a paragraph of its own (_isolate keeps text next to it)
     c. _properties      custom properties and DOCPROPERTY field names → front-matter keys (_property_key)
     d. _revision_table  the table row with {{rev}} {{date}} {{text}} … → revision table spec
     e. placeholders     every other {{name}} → an inline content control (_wrap_placeholder); the name is
                         mapped to a known field where it means one (_field_name: {{Prepared_by}} → author)
 2. profile.suggest_profile(converted)   styles found in the template, content controls matched to fields
 3. add fields: placeholders (title, docno required), document properties, the file's title/author
 4. Profile.save(<profiles>/company.json); set_default if --default
 5. write_check(prof)    a check document: a notebook using every element, exported with the new profile
 6. summary(...)         the lines the command prints
```

Your original document is never changed. Placeholders split across several runs (Word does this when you format part of a word) are handled by `_segments` / `_split`, which split runs at the right characters.

---

## 7. The VS Code extension

Three JavaScript files, in `python/nbreport/vscode-extension/` (shipped as `.js.txt` in the mail-safe kit; `setup_nbreport.py` restores them):

| File | Runs in | Does |
|---|---|---|
| `numbering.js` | (a library, no VS Code inside) | the numbering rules: `computeNumbers(cells, numbering)`; also `findRefs`, `findCitationSpans` for warnings |
| `extension.js` | the extension host (Node.js) | watches notebooks, numbers them, sends the numbers, warnings, `@` completion, status bar |
| `renderer.js` | the notebook view (a browser) | extends VS Code's Markdown renderer: `@fig:x`, captions, citations, lists, directives |

### What happens when you type

1. VS Code fires `onDidChangeNotebookDocument`. `later()` waits 250 ms for more typing, then calls `update(notebook)`.
2. `update`:
   - `cellsOf` turns the cells into plain data: kind, source, tags, and outputs with nbreport's MIME data parsed;
   - `computeNumbers(cells, numbering)` returns the labels, citations and lists (`numbering`: the profile's caption words and chapter numbering, read with the reference list);
   - the citations are matched with the reference list (`refLists`, below);
   - `messaging.postMessage({type: "numbers", …})` is sent to every editor showing the notebook;
   - diagnostics are set for references to labels that don't exist and for citations not in the list;
   - the status bar is refreshed.
3. The renderer receives the message and calls `update()` on every live element. Cells are **not** re-rendered for this: `<nbr-ref>`, `<nbr-cap>`, `<nbr-cite>`, `<nbr-bib>` and `<nbr-list>` are custom elements that change their own text.

### How a Markdown cell is drawn

VS Code renders Markdown cells with markdown-it. `renderer.js` adds rules to it (`extendMarkdownIt`):

| Rule | Turns | Into |
|---|---|---|
| `ref` (inline) | `@fig:x`, `@eq:x[number]` | `<nbr-ref label form>` |
| `cite`, `citeGroup` (inline) | `@key`, `[@a; @b, p. 4]` | `<nbr-cite items>` |
| `highlight` (inline) | `==text==` | `<mark>` |
| `nbr_directive` (block) | `::: toc` / `figures` / `tables` / `bibliography` / `appendices` / `pagebreak` … `:::` | `<nbr-list>`, `<nbr-bib>`, dividers |
| `nbr_toc` (core) | `[TOC]` | `<nbr-list kind="toc">` |
| `nbr_attributes` (core) | `{#fig:x width=70%}` after a picture, `{#sec:x}` after a heading | a numbered figure, a small label |
| `nbr_table_captions` (core) | `Table: Caption {#tbl:x}` next to a table | `<nbr-cap>` + caption |

In an untrusted folder, VS Code strips custom elements, and the raw `@fig:x` text stays.

### The reference list

`numbering.js` can't read YAML or BibTeX, so `extension.js` asks Python: `loadReferences` runs `python -m nbreport references --json --front-stdin report.ipynb`. It sends the current front matter on stdin (it may be unsaved) and gets back `references.notebook_references()` as JSON. This runs again when the front matter changes or when a reference file changes (a file watcher). The Python used is the setting `nbreport.python`, else `python.defaultInterpreterPath` (written by `nbreport new`), else `python`.

---

## 8. The other commands

| Command | Function | What it does |
|---|---|---|
| `new FOLDER [--title] [--template]` | `files.new_report` | folder, `report.ipynb` (`template.notebook_json`), `images/`, `data/example.xlsx`, `.vscode` files |
| `tour [FOLDER] [--template]` | `tour.new_tour` | the feature tour notebook plus the pictures, data and `references.bib` it uses |
| `testsuite [FOLDER] [--export-all [--no-run]]` | `testsuite.new_testsuite` / `export_all`, `run_notebook` | the manual test suite from the cases in `testsuite_cases.py`; `--export-all` runs every test notebook in a new kernel of this Python (nbclient, `allow_errors`: the deliberate error cells don't stop it; not the broken reports in `12-errors`), saves it, exports it and writes `export-log.txt`; `--no-run` exports them as saved |
| `references NB [--json] [--front-stdin]` | `references.notebook_references` | the reference list as text or JSON (used by the extension) |
| `paste FOLDER NAME` | `inputs.clipboard_png` | the clipboard picture as `images/NAME.png` |
| `add-data FOLDER` | `inputs.choose_files`, `add_data` | pick files and copy them into `data/` |
| `annotate PICTURE` / `sketch PICTURE` | `files.annotate` / `files.new_sketch` | the annotation window; the original is kept |
| `extract NB` | `files.extract_attachments` | pictures pasted *into* Markdown cells (attachments) become files in `images/` |
| `pack FOLDER` / `unpack FILE` | `files.pack` / `files.unpack` | the report folder as one `.nbz` (zip) file and back |
| `vscode FOLDER` | `files.write_vscode` | rewrite `.vscode/tasks.json` and `settings.json` with this Python |
| `install-extension` | `vsix.install` | build the `.vsix` from the extension folder and install it with `code --install-extension --force` |
| `restore-js FOLDER` | `files.restore_js` | rename `*.js.txt` back to `*.js` (the mail-safe kit) |

---

## 9. Rules that exist twice

Some rules are implemented in both Python (the export) and JavaScript (the live view). **When you change one, change the other**, or the notebook shows different numbers from Word. The automated tests check several of these pairs.

| Rule | Python (export) | JavaScript (VS Code) |
|---|---|---|
| What a label is (`fig:x` …) | `model.attrs.is_label`, `valid_id` | `numbering.js isLabel` |
| Numbering of headings, appendices, figures, tables, equations, listings | `model.structure.structure` | `numbering.js computeNumbers` |
| Caption words ("Figure {n}") | `structure.DEFAULT_FORMATS` (+ profile `numbering`) | `numbering.js FORMATS`, replaced by the profile's words from `references --json` (`numbering`) |
| Which code cells are figures/tables | `convert._Converter.code_cell`, `_outputs` | `numbering.js specialOutputs`, `hasPlainOutput` |
| `Table: caption` next to a table | `convert._table_captions`, `markdown_in` | `numbering.js markdownBlocks`, `renderer.js nbr_table_captions` |
| Citations: syntax and numbering by first use | `markdown_in.rule_citation_group`, `rule_bare_ref`; `structure` | `numbering.js findCitations`; `renderer.js cite`, `citeGroup` |
| `::: directive` fences | markdown-it container plugin (`markdown_in.make_parser`) | `renderer.js directiveBlock`; `numbering.js` directive regex |
| Automatic "References" heading | `convert._with_bibliography` | `numbering.js` (adds the entry and counts the chapter) |
| Cell option lines `#|` | `convert.cell_options` | `numbering.js` option parsing |
| Placeholder names meaning lists (`toc` …) | `export.profile.LIST_FIELDS` | (not in JS) |

A profile's own caption formats (e.g. "Fig. {n}") and chapter numbers ("Figure 2.1") apply in the live view too: `references --json` returns them as `numbering` (`export.numbering_of`, the profile the export would use), and `extension.js` passes them to `computeNumbers(cells, numbering)`. Until Python has answered, or when the profile can't be found, the live view uses the default words.

---

## 10. Errors and messages

- **User errors are exceptions with a message meant for the user**: `NotebookError`, `FilesError`, `InputError`, `GridError`, `ReferenceError`, `TemplateError`, `ExportFailed`, `ProfileError`. The command line prints `nbreport: <message>` and exits with 1. Set `NBREPORT_DEBUG=1` to see the traceback.
- **Problems in a report's content don't stop the export.** They go into the export log with a level, the document is still written, and the problem shows in it (e.g. the literal `@fig:x` for a missing label):

| Level | Examples |
|---|---|
| `error` | reference to a missing label, citation not in the reference list, required field empty, missing picture, a code cell that ended with an error |
| `warning` | optional field empty, missing style, picture not found while converting (`warning: …` from `convert`), reference list problems, an unclosed `::: toc` |
| `info` | a style was created, an old `toc` field was turned into the contents |

  The command line prints every log line and exits with 0 when a document was written.
- **In VS Code**, the same problems show as yellow squiggles (diagnostics, source "nbreport") and as red text in the rendered cell.

---

## 11. Where to change things

| You want to … | Change |
|---|---|
| Change a caption word or format ("Fig. 1") | the profile `.json` → `numbering` (Word). For the live view: `numbering.js FORMATS` |
| Change which Word style is used | the profile `.json` → `styles` |
| Add a front-matter field to the template | put `{{name}}` in the Word document and re-run `template`; or add it to `fields` in the profile |
| Add a new kind of Markdown block (a directive) | `markdown_in.KNOWN_DIRECTIVES` / `_Converter.known_directive` (parse), `schema.BLOCKS` (node), `docx_writer.DocxWriter.block` (Word), `markdown_out._Blocks.block` (writing back). For the live view: `renderer.js directiveHtml`. If it holds nothing, add it to `EMPTY_DIRECTIVES` |
| Add a new numbered kind (e.g. "Photo 1") | `structure.DEFAULT_FORMATS` and the counting in `structure()`, `attrs` label prefixes, `numbering.js` (`PREFIXES`, `FORMATS`, counting) |
| Add a new notebook function with export data | a class with `_repr_mimebundle_` and a new MIME type (like `figures.Table`), read it in `convert._Converter._outputs`/`code_cell`, and teach `numbering.js specialOutputs` about it |
| Add a command | `__main__.main` (parser and dispatch), the function in its module, and a VS Code task in `template.tasks_json` if useful |
| Change what the template command recognises | `wordtemplate.py`: `PLACEHOLDER`, `BODY_KEYS`, `REV_COLUMNS`, `profile.KNOWN_FIELDS`, `profile.LIST_FIELDS` |
| Change the starter notebook / the tour | `template.notebook_json` / `tour.tour_notebook_json` |

After changing code:
1. Run the automated tests (section 12).
2. Run `python tools/gen_reference.py` (and `--check`, to find functions without a description).
3. For larger changes, run the relevant parts of the manual test suite.

---

## 12. Tests and documentation

| What | Where | How |
|---|---|---|
| Automated Python tests | `python/nbreport/tests` | `python -m pytest -q` in `python/nbreport` |
| Automated JavaScript tests (numbering rules) | `python/nbreport/vscode-extension/test/numbering.test.js` | `node test/numbering.test.js` (after `restore-js`) |
| Manual test suite | generated by `python -m nbreport testsuite [folder]` from `nbreport/testsuite_cases.py` | see `MANUAL-TESTS.md` in the generated folder; add a case by adding a `C(...)` to its area |
| Function reference | `docs/REFERENCE.md` | `python tools/gen_reference.py` |
| This guide | `docs/ARCHITECTURE.md` | by hand |
| User guides | `README.md`, `SETUP.md`, `WORD-TEMPLATES.md`, `python/nbreport/README.md` | by hand |
