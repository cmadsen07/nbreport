# nbreport (proof of concept)

Measurement reports as **Jupyter notebooks in VS Code**, exported to your **company Word template** (and PDF through Word). It reuses PyReport's Word export, Markdown dialect, annotation editor, measurement tables and sheet figures; VS Code and Jupyter do the editing and run the code.

## A report is a folder

```
amplifier-test/
    report.ipynb        the report: text, code, outputs
    images/             pictures (pasted, annotated, sketches)
    data/               CSV, Touchstone, Excel and PySheet files
    .vscode/            tasks (annotate, export, pack) and settings
```

Everything in the notebook refers to files **relative to it** (`data/sweep.csv`, `images/setup.png`), and VS Code runs the code in the notebook's folder. Move or copy the **folder** and nothing breaks. To send or archive a report as **one file**, pack it:

```powershell
python -m nbreport pack amplifier-test          # -> amplifier-test.nbz (a zip of the folder)
python -m nbreport unpack amplifier-test.nbz    # restores the folder next to it
```

(Moving only the `.ipynb` out of its folder does break the paths: keep the folder together, or pack it.)

## Setup

In the Python VS Code uses for the notebook (a virtual environment, or simply your normal Python: `python setup_nbreport.py --global` in the kit does that):

```powershell
python -m pip install -e shared -e pysheet -e pyreport -e nbreport
```

`nbreport` installs `ipykernel`, which VS Code needs to run notebooks. Template profiles are PyReport's (create them in PyReport with *File ▸ Template profiles…*, or pass a profile `.json`); without any, the export uses PyReport's sample template.

**Live reference numbers in the notebook** (optional, recommended): the small VS Code extension in [`vscode-extension/`](vscode-extension/README.md) shows `@fig:setup` as **Figure 1** in Markdown cells, puts numbered captions under pictures, completes labels after `@` and warns about labels that do not exist. Install it once:

```powershell
python -m nbreport install-extension
```

then reload VS Code (Command Palette ▸ *Developer: Reload Window*). It is plain JavaScript (about 550 lines in three files, comments included), uses the same numbering rules as the export, and is installed from a local `.vsix` (nothing is downloaded).

## Writing a report

```powershell
python -m nbreport new amplifier-test           # folder, starter notebook, VS Code tasks and settings
code amplifier-test
```

**Open the report folder itself** in VS Code (not a folder above it): VS Code reads the report's tasks and settings only from the folder that is open. `nbreport new` writes the Python it was run with into the report's `.vscode/settings.json` (`python.defaultInterpreterPath`), so VS Code offers that Python for the notebook (**Select Kernel ▸ Python Environments**) and the tasks use it, even when it lives somewhere else (like the repository's `.venv`).

To learn the features, make the **feature tour**: `python -m nbreport tour [folder]` creates a report that uses every feature and explains each one next to it. It runs as it is.

To test everything by hand, make the **manual test suite**: `python -m nbreport testsuite [folder]` writes a test report per area (pictures, tables, equations, references …), small broken reports, Word templates for the template command, `MANUAL-TESTS.md` (every case with what to do and what to expect) and `results.xlsx` to record the results.

Open `report.ipynb` and select that kernel. The starter notebook shows every feature: a picture from the clipboard, a picture grid with sub-figures, `table()`, a captioned Markdown table, a named range and an Excel table from `data/example.xlsx` (created with the report, replace it with your own data), a measurement table, captions and `==highlights==`. Paste a screenshot for the `picture("setup")` cell first, then **Run All**.

After unpacking a report on another computer (`unpack` does this itself) or to update an older report: `python -m nbreport vscode <report folder>` rewrites the tasks and points the settings at the Python that runs the command, keeping your own settings.

**Document properties** go in the **raw cell at the top** (YAML): `title`, `docno`, `revision`, `author`, `approver`, `date`, `revisions`, any other key your template has a `{{placeholder}}` for, `references:` (below), and `template:` (the profile name) if you have several profiles. `python -m nbreport new <folder> --template NAME` writes the `template:` line. To make a template from a Word document, see `WORD-TEMPLATES.md` in the kit.

**Text** is written in Markdown cells with PyReport's syntax:

| Write | Gives |
|---|---|
| `# Results {#sec:results}` | A heading with a label |
| `![The test setup.](images/setup.png){#fig:setup width=70%}` (alone in its paragraph) | A numbered figure; the alt text is the caption |
| `@fig:setup`, `@tbl:results`, `@sec:results` | Cross-references ("Figure 1", real Word fields) |
| `$$ P = U I $$ {#eq:power}` | A numbered equation (a Word equation in the export) |
| `==important==` | Highlighted text (yellow highlight in Word) |
| `Table: Limits. {#tbl:limits}` in its own paragraph right before or after a pipe table | A numbered table with that caption |
| `[@lna200-ds]`, `[@ds; @std, p. 4]`, `@iec61000` | Citations: [1], [2, p. 4] … from the reference list |
| `::: bibliography` and `:::` on the next line | The reference list |
| `::: appendices` and `:::` on the next line | The appendices start: the level-1 headings after it are Appendix A, B … |
| `::: toc`, `::: figures`, `::: tables` (each with `:::` on the next line) | The contents, the list of figures, the list of tables |
| `::: pagebreak` and `:::` | A page break in Word |

A Markdown table with a caption:

```markdown
Table: Supply conditions. {#tbl:supply}

| Condition | Value |
|---|---|
| Voltage | 5.0 V |
```

(keep the empty line between the caption and the table).

**Code cells** export their outputs: plots, tables (DataFrames become Word tables), printed text, LaTeX. Option lines at the top of a cell number and caption them:

```python
#| label: fig:gain
#| caption: Measured gain versus frequency.
#| show: output          # output (default) | code+output | code | none
sweep = pd.read_csv("data/sweep.csv", sep=";", decimal=",")
sweep.plot(x="freq_ghz", y="gain_db")
```

`#| export: false` leaves a cell out (imports and setup cells without output are left out anyway).

**Captions in the notebook**: once `nbreport` is imported, the `#| caption:` of a cell is also shown in the notebook, under the output for figures and above it for tables (`#| label: tbl:...`), like in Word. With the VS Code extension it reads "Figure 2: Measured gain …" with the live number; without it "Figure (fig:gain): …". The caption shown in the notebook is not exported twice: the Word export writes its own. `#| captions: false` hides it for one cell.

**Pictures and plots in a grid**: one numbered figure with (a), (b), (c) … under each picture:

```python
#| label: fig:board
#| caption: The board, top and bottom, and its measured gain.
fig, ax = plt.subplots(figsize=(4, 3))
ax.plot(f, gain)
figure_grid(("top", "Top side"),                  # images/top.png (a picture saved with picture("top"))
            ("images/bottom.jpg", "Bottom side"), # any picture file of the report
            (fig, "Gain", "fig:gain"),            # a matplotlib figure, with its own label
            cols=3)
```

- Each item is a picture name (`"top"` → `images/top.png`), a file path, a `picture(...)`, a matplotlib figure (or axes), PNG/JPEG bytes or a PIL image; give it as `(item, "sub-caption")` or `(item, "sub-caption", "fig:label")`. Or pass `captions=[...]` and `labels=[...]`.
- `cols` sets the pictures per row (1–6; default up to 3).
- The **whole figure** is numbered and captioned with the cell's `#| label:` / `#| caption:` lines: `@fig:board` → "Figure 3".
- **One picture** is `@fig:board.a`, `@fig:board.b` … → "Figure 3a", or its own label: `@fig:gain` → "Figure 3c". Own labels need the `#| label:` of the whole grid.
- Matplotlib figures given to the grid are not shown a second time below it.

**Tables**: `table()` shows a DataFrame, a list of rows (the first row is the header) or a dict of columns, and exports it as a real Word table in your template's table style:

```python
#| label: tbl:limits
#| caption: Limits from the datasheet.
table(limits)                                  # a DataFrame
table(limits, fmt={"Max": "{:.1f}"})           # how numbers are written: a format, a function, or per column
table([["Condition", "Value"], ["Supply", "5 V"], ["Temperature", "23 °C"]])
```

The index of a DataFrame is shown when it means something (not just 0, 1, 2 …), or with `index=True`. A plain DataFrame as a cell's last line still works too (it becomes a Word table as well); `table()` adds number formatting, lists and dicts, and a cleaner look in the notebook.

**Measurement tables**:

```python
from nbreport import measurement_table
measurement_table(results, tested_by="A. Engineer", equipment="SG-12, SA-7")
```

shows PASS/FAIL in the notebook (from the Min/Max/Measured columns, names guessed: min/lower/LSL, max/upper/USL, measured/value/actual …) and becomes a measurement table in Word: green/red Result column, summary line and sign-off. Give the cell `#| label: tbl:...` and a caption.

**Excel and PySheet**:

```python
from nbreport import sheet
sheet("data/lab.xlsx", "Results!A1:C5")         # a range: a formatted Word table (or as_="image")
sheet("data/lab.xlsx", "Results", chart=1)      # a chart: drawn by Excel at export
```

Values are the ones saved in the workbook (nothing is recalculated). Edit the workbook in Excel as usual, save, re-run the cell.

**Named ranges and Excel tables** work wherever a range does, in `sheet()` and `read_range()`:

```python
sheet("data/lab.xlsx", "Limits")                # a named range (Formulas ▸ Name Manager) or an Excel table
sheet("data/lab.xlsx", "Results!LocalName")     # a name that belongs to one sheet
limits = read_range("data/lab.xlsx", "Limits")  # into a DataFrame: the first row gives the column titles
raw = read_range("data/lab.xlsx", "Raw data!A1:B30", header=False)
```

`read_range(path, range, header=True, index_col=None)` reads a named range, an Excel table or an address (`.xlsx`, `.xlsm`, `.pysheet`) into a pandas DataFrame, with the values saved in the workbook. Show it with `table(...)`, or use `sheet(...)` to show it formatted as in Excel. A sheet with the same name as a named range wins; an unknown name gives an error that lists the names in the workbook.

## References to other documents

Data sheets, standards, specifications and reports you refer to go in a **reference list**. Cite them with `[@key]` and they become [1], [2] … in the order they are first cited, both in the notebook (with the VS Code extension) and in Word. The list itself is printed where `::: bibliography` stands.

Put the list in the front matter:

```yaml
references:
- id: lna200-ds
  title: LNA-200 low-noise amplifier data sheet
  company: Acme Corp.
  revision: C
  year: 2024
  url: https://example.com/lna200.pdf
- id: iec61000-4-2
  title: "Electromagnetic compatibility (EMC) - Part 4-2: Electrostatic discharge immunity test"
  organization: IEC
  number: IEC 61000-4-2
  edition: 2
  year: 2008
```

Alternatively, put the same list in a `references.yaml` file next to the notebook, or use a BibTeX file `references.bib` (exported from Zotero, JabRef, Mendeley …). You can also name files yourself: `references: [../common/standards.yaml, project.bib]`. Use this to share one list of standards between reports.

Fields: `id` (required: letters, digits, `- _ : .`), `title`, `author` (`"Smith, J."` or a list), `organization` / `company` / `publisher`, `number` (document or standard number), `revision`, `edition`, `year` or `date`, `url`, `note`, `type` (`datasheet`, `standard`, `report`, `manual`, `article`, `book`, `web`). Other CSL-JSON fields are passed on as they are. Entries are written in IEEE style, e.g. *LNA-200 low-noise amplifier data sheet, rev. C, Acme Corp., 2024. https://…*. A profile with a `csl` style file uses that style instead.

Where the list goes:

```markdown
# References

::: bibliography
:::
```

Without a heading in front, the export adds the profile's heading ("References"). If the report cites something and has no `::: bibliography`, the list is added at the end, before the appendices. In VS Code, `@` offers the reference ids. Unknown ids are underlined in the cell and listed by the export. `python -m nbreport references report.ipynb` prints the list.

A **link** to a file (`[the data sheet](data/datasheet.pdf)`) stays a link in Word. It is relative to the report, so keep the file in the report folder.

## Contents, list of figures, list of tables

```markdown
::: toc
:::

::: figures
:::

::: tables
:::
```

The notebook shows these lists live (with the VS Code extension). In Word they are real TOC fields, already filled with the entries and updated with page numbers when Word opens the document (it asks to update fields; the PDF export updates them itself). Each gets a title that is not numbered and not in the contents ("Contents", "List of figures", "List of tables", in the template's *TOC Heading* style). Options: `::: toc {levels=2}` (heading levels, default 3), `{title="Innhold"}` for another title, `{title=""}` for none. `::: listings` lists the numbered code listings. `[TOC]` still works for the contents.

If the Word template already has a table of contents or a list of figures (for example on its front pages), it is filled the same way. With the template command you can put them there with `{{toc}}`, `{{list_of_figures}}`, `{{list_of_tables}}` (`WORD-TEMPLATES.md`).

## Appendices

```markdown
::: appendices
:::

# Raw measurement data {#sec:raw}

## Sweep {#sec:raw-sweep}
```

Everything after `::: appendices` is an appendix. Level-1 headings are *Appendix A*, *Appendix B* …, with sub-headings A.1, A.2. `@sec:raw` shows "Appendix A", `@sec:raw-sweep` "Appendix A.1", and `@sec:raw[number]` just "A". Figures and tables keep counting (with chapter numbers in the profile they become "Figure A.1"). In Word, the appendix headings use the template's heading numbering with letters. If the template's headings are not numbered, "Appendix A: " is written in front of the title. The text "Appendix {n}" can be changed in the profile's `numbering` as `"appendix": "Annex {n}"`.

## Adding pictures and data (you never put files into folders yourself)

From a code cell in the notebook:

```python
#| label: fig:setup
#| caption: The test setup.
picture("setup")              # 1st run: saves the picture on the clipboard as images/setup.png
```

- **Take a screenshot (Win+Shift+S) or copy a photo, then run the cell.** The picture is saved as `images/setup.png` and shown. Later runs show the saved picture (with its annotations), whatever is on the clipboard by then. With the `#|` lines it is a numbered figure in Word.
- `picture("bench", source=r"C:\Users\me\Pictures\bench.jpg")` copies a picture file in instead; `picture("setup", replace=True)` takes the clipboard again; `width=400` sets the width in pixels.
- `annotate("setup")` opens the annotation editor on that picture, from the notebook (the window comes up on top; the cell finishes when you close it), and shows the result.
- `add_data()` opens a file picker: the chosen files are **copied into `data/`** and their relative paths are printed (`data/run3.csv`), ready for `pd.read_csv("data/run3.csv")`. `add_data(r"C:\Users\me\Downloads\run3.csv")` does the same without the picker. A file already there with the same content is left alone; different content needs `replace=True`. If the original is gone later (another computer), the copy in `data/` is used.

The same from the Command Palette (**Tasks: Run Task**), without a cell: **Paste picture from clipboard** (asks for a name) and **Add data files** (a file picker). You can also drag files from Windows Explorer onto the `data/` folder in VS Code's Explorer.

## Pictures in Markdown cells

- **Paste** a screenshot into a Markdown cell. The template's `.vscode/settings.json` asks VS Code to save pasted pictures as files in `images/` (`ipynb.pasteImagesAsAttachments.enabled: false` and `markdown.copyFiles.destination`). **Not verified yet**: if your VS Code still stores them inside the notebook (`attachment:image.png`), they export fine anyway, and the task **Pasted pictures to files** (`python -m nbreport extract report.ipynb`, with the notebook saved) moves them into `images/` and fixes the links.
- **Annotate**: open the picture in VS Code and run the task **Annotate picture** (or `python -m nbreport annotate images/setup.png`). PyReport's annotation editor opens: arrows, boxes, ellipses, pen, text, numbered markers, highlight, blur, crop. `setup.png` then shows the annotations; the original is kept as `setup.orig.png` and the shapes in `setup.annot.json`, so you can change them later. Clearing all shapes restores the original.
- **Sketch**: the task **New sketch** (or `python -m nbreport sketch images/block.png`) draws on a blank canvas; annotate it later to change it.

## Exporting

From the notebook: **save it (Ctrl+S)**, then run a cell with

```python
#| export: false
export_report()              # export_report(pdf=True) also makes the PDF through Word
```

It shows the export log and a link to `report.docx` next to the notebook. (The export reads the saved notebook, so save first; the starter notebook has this cell at the end, commented out, so *Run All* doesn't export an older save.)

From VS Code: the default build task (**Ctrl+Shift+B**) is **Export report (Word)**; **Tasks: Run Task ▸ Export report (Word and PDF)** also makes the PDF. The terminal panel shows what happened. On the command line:

```powershell
python -m nbreport export report.ipynb [--pdf] [--profile NAME|profile.json] [--out path\name]
```

The export uses the outputs saved in the notebook: run all cells and save first. It writes `report.docx` (and `report.pdf`) next to the notebook and prints the export log (empty properties, broken references, cells that failed, Excel charts without a picture …).

What ends up in Word is the same as PyReport's export: your template with its content controls and revision table filled, numbered captions with `SEQ` fields, `REF` cross-references, Word equations, native tables, measurement tables with PASS/FAIL shading, sheet figures as formatted tables or pictures.

## VS Code tasks (in each report's `.vscode/tasks.json`)

| Task | Does |
|---|---|
| Paste picture from clipboard | Asks for a name, saves `images/<name>.png` |
| Add data files | A file picker; copies the files into `data/` |
| Annotate picture | Annotates the picture open in the editor |
| New sketch | Asks for a name, draws `images/<name>.png` |
| Export report (Word) | The default build task (Ctrl+Shift+B) |
| Export report (Word and PDF) | Also the PDF, through Word |
| Pasted pictures to files | Moves pictures stored inside the notebook to `images/` |
| Pack report into one file | Zips the folder into `<folder>.nbz` |

Tasks run with the Python named in the report's `.vscode/settings.json` (`python.defaultInterpreterPath`), and their output always appears in the terminal panel. For a keyboard shortcut, bind `workbench.action.tasks.runTask` with the task name in your own `keybindings.json`.

## What this proof of concept leaves out

- Inline fields (`{=expr}`) are not evaluated: put values into text with code cells, or as Markdown from Python (`display(Markdown(...))` is shown as plain text in the export).
- The protocol (fill-in) mode of measurement tables and live PASS/FAIL while typing: re-run the cell.

## Tests

```powershell
cd nbreport
..\.venv\Scripts\python -m pytest -q
```

They include running the starter notebook in a real Jupyter kernel and exporting it.
