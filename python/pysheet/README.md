# PySheet

PySheet is a spreadsheet that uses Python instead of Excel formulas. It works offline and is built for Windows first. It has an Excel-like grid, and its formulas are multi-line Python where the last expression becomes the cell value. Cells recalculate when the cells they read change. Script cells can edit the workbook, and code only runs in workbooks you have trusted.

![PySheet](docs/screenshot.png)

**Version 1.0.2.** It covers all eight milestones of the specification:

| Milestone | Status | Main modules |
|---|---|---|
| M1 Workbook model and file format | done | `core/`, `persistence/` |
| M2 Spreadsheet GUI | done (see *Not yet implemented*) | `gui/`, `app/` |
| M3 Python runtime | done | `kernel/`, `runtime/` |
| M4 Reactive calculation engine | done | `calculation/` |
| M5 Code editors and scripts | done | `gui/code_editor.py`, `gui/code_views.py`, `gui/console.py`, `kernel/completion.py` |
| M6 Embedded interactivity | done | `kernel/controls.py`, `core/controls.py`, `gui/grid.py`, `gui/undo_view.py` |
| M7 Plots, LaTeX and rich values | done | `kernel/plotting.py`, `core/charts.py`, `gui/charts.py`, `gui/latex.py`, `gui/data_viewer.py` |
| M8 First usable release | done | `kernel/csvio.py`, `gui/import_dialog.py`, `app/recovery.py`, `gui/release_dialogs.py`, `app/selftest.py`, `packaging/` |

## Installing on Windows (portable, no Python needed)

1. Unzip `PySheet-1.0.0-win64-portable.zip` anywhere: a USB stick, a project folder, `C:\Tools`.
2. Run `PySheet\PySheet.exe`. No installer and no administrator rights are needed, and you do not need Python installed.
3. Optional: run **Help ▸ Run self-test**, or from a terminal `PySheet.exe --self-test --report report.txt`. It checks the file format, the bundled Python kernel (with NumPy, Pandas and Matplotlib), scripts, CSV import, LaTeX rendering and the trust store, and prints PASS/FAIL for each.

Because the folder contains `portable.txt`, everything PySheet writes stays inside `PySheet\userdata\`: settings, the trust store, logs and recovery copies. Delete `portable.txt` to use `%APPDATA%\PySheet` instead.

`.pysheet` files are not associated with the app automatically. Use *Open with* ▸ `PySheet.exe`, or drag files onto the window. Dropping a `.csv` file opens the import wizard; dropping a `.py` file imports it as an embedded module.

## Building from source

PySheet lives in a monorepo next to `shared/`, the `pyshared` package it shares with PyReport (kernel host, environments, trust store, safe file containers, app paths). Install that first:

```bash
python -m venv .venv && .venv\Scripts\activate        # in the monorepo root; Linux: source .venv/bin/activate
pip install -e ./shared -e ./pysheet[dev]
cd pysheet
python -m pysheet                                      # start the app
python -m pysheet path\to\book.pysheet                 # open a workbook (or a .csv to import)
pytest                                                 # 218 tests (unit, engine, GUI, end-to-end, randomised GUI sessions); pytest-qt is optional
```

**Portable Windows build:** made by CI (`.github/workflows/build-windows.yml`) with `packaging\build_windows.py --out <folder>` (options: `--skip-tests`, `--no-zip`, `--no-venv`). It builds `<out>\dist\PySheet\` with PyInstaller (`packaging/pysheet.spec`), runs the frozen self-test and zips the folder. The output, PyInstaller's work folder and the build environment must be outside the repository (default: the temporary folder); the script refuses anything else, so no executables end up in the source tree.

- **Extra packages in the bundled Python:** list them in `PYSHEET_EXTRA_PACKAGES`, for example `scipy,scikit-rf`.
- **CI:** `.github/workflows/build-windows.yml` does the same on GitHub's Windows runners. It runs the self-test with the build interpreter removed from `PATH`, so it proves the folder works without a separate Python installation.

## Using it

### Typing into cells

| You type | Result |
|---|---|
| `42`, `-1.5e3`, `True`, `2026-11-12`, `[1, 2]` | a Value cell (int, float, bool, date, Python literal) |
| `'42` | the text `"42"` |
| `=cell("A1") * 2` | a Formula cell |
| `=` followed by several lines (**Alt+Enter** adds a new line) | a multi-line formula; the last expression is the value |
| Cell ▸ Type: Script / LaTeX | a Script cell (runs only when you press Ctrl+Shift+Enter) or a LaTeX cell (its source is stored; rendering arrives in M7) |

### Pointing at cells while typing a formula

While you type a formula, clicking a cell inserts a reference to it, as in Excel:

- Click a cell to insert `cell("B1")`; drag over a range to insert `cells("B1:C5")`. The range is outlined in orange.
- A cell on another sheet gives `cell("Data!B1")`: switch sheet tabs while editing in the formula bar.
- Clicking again straight away replaces the reference you just inserted.
- This works in the in-cell editor and the formula bar when the text starts with `=`, and in the cell editor panel.
- A click inserts a reference only where one can go: right after `=`, an operator, an opening bracket or a comma. Anywhere else, a click ends the edit and keeps what you typed, as before.

### Rows, columns, moving and filling

- **Insert / delete rows and columns:** right-click a row or column header, use the cell menu or the Edit menu. Ctrl++ and Ctrl+- insert or delete as many rows as are selected (columns when whole columns are selected).
- **References follow the data:** inserting, deleting or moving rewrites `cell("A1")`, `cells("A1:B5")`, `sheet["A1"]`, `on_change("A1")` and control links (`link="B2"`) in every formula, script and sheet definition, on every sheet. A reference to deleted cells becomes `"#REF!"` and the formula reports an error. References built at run time (f-strings, variables) cannot be rewritten.
- **Move cells:** drag the selection by its outline, or Cut (Ctrl+X) and Paste: nothing changes until you paste, Escape cancels. Formulas that point at the moved cells are updated. Ctrl+drag copies instead.
- **Fill handle:** drag the small square at the bottom-right of the selection to copy the cells down or across (contents and formats).
- **Ctrl+Enter** enters what you typed into every selected cell (in the cell and in the formula bar).
- **Copying formulas** (paste, fill handle, Ctrl+drag, Ctrl+Enter) can shift relative references the way a spreadsheet does: `cell("A1")` copied one row down becomes `cell("A2")`. Mark a part with `$` to keep it fixed: `cell("$A$1")`, `cell("A$1")`, `cell("$A1")`; `$` is accepted everywhere a reference is. Preferences → *Adjust cell references when copying formulas* chooses Ask (default), Always or Never.
- **Reset size:** header menu → *Reset height / Reset width*, or Format → *Reset row height / Reset column width*.
- While you edit a formula, every cell it references is outlined in the grid in its own colour, and the reference is shown in the same colour in the editor.

### Conditional formatting

Format → *Conditional formatting…* (also in the cell menu) formats cells when a Python condition is true. The formatting follows the values automatically, including formula results after recalculation.

- **Presets** write the condition for you: greater/less than, between, equal to, text contains, is an error, is blank. A value can be a number, text, or a cell such as `$D$1`, which becomes `cell("$D$1")`.
- **Custom conditions** are Python with the names `value`, `row`, `col`, `address` and `error`, plus everything a formula can use (`cell()`, your definitions, imported modules). Examples:
  - `value > cell("$D$1")`: above a limit kept in a cell
  - `row % 2 == 0`: banded rows
  - `isinstance(value, str) and value.startswith("FAIL")`
  - `abs(value - cell("$B$1")) > 0.5`
- **Computed formatting:** return a dict instead of True/False, e.g. a colour scale:
  ```python
  t = (value - 13) / 2.5
  shade = int(255 - 120 * max(0, min(1, t)))
  {"background": "#%02x%02xff" % (shade, shade)}
  ```
- **Formatting:** fill colour, text colour, bold, italic, underline and number format.
- **Priority:** rules are applied top-down, and for each property the first matching rule wins. *Stop if true* stops later rules for those cells.
- **Blank and error cells** are skipped, unless a rule has *Apply to blank cells* ticked or tests `error`.
- **Failures:** a failing rule shows ⚠ in the dialog, with the first failing cell and the message. The other rules still apply.
- **Restrictions:** rules may not change the workbook. They are Python, so they run only in a trusted workbook, and only after Run.
- **Structural edits:** rule ranges and the references in their code follow inserted, deleted and moved cells. A rule whose cells are all deleted is removed. Changes are undoable.
- **Exports:** Excel and HTML use the formatting as currently shown. The rules themselves are saved in the `.pysheet` file only.

### Text boxes

Insert → *Text box* puts a floating note over the sheet, anchored to the current cell; drag it to move and drag its corner to resize. Double-click it (or press Enter while it is selected) to edit the source. Ctrl+Enter, Escape or clicking elsewhere shows the result.

- **Markdown:** `# headings`, `**bold**`, `*italic*`, lists, links, `code`, code blocks and tables.
- **LaTeX:** `$...$` inline and `$$...$$` as a display formula, rendered with Matplotlib MathText (the same as LaTeX cells). `$` signs in prices such as "costs $5 and $10" and in code stay text. A formula that does not render is shown as code, with "LaTeX error" in the corner.
- **Pictures:** paste with Ctrl+V while editing (screenshots, images copied from other programs, or picture files). They are stored inside the workbook, shrunk to fit the box, and appear in the source as `![picture](img:…)`. Deleting that line removes the picture.
- Right-click the box for background (white, note yellow, light blue, light green, transparent), border, comment, *Open in cell editor* and delete.
- The text box's Markdown is the value of its cell, so `cell("D2")` returns the text.

### Comments

Right-click a cell, chart, picture or text box → *Add comment…* (or Insert → *Comment…*, Shift+F2). Cells with a comment get a red corner, and charts and text boxes a small note badge. Rest the pointer on them to read the comment, the author and the time. Comments move with their cells when rows or columns are inserted or deleted. The Excel export lists them on the *PySheet code* sheet, and the HTML export shows them on hover.

### Zoom

Ctrl + mouse wheel zooms the grid from 50 % to 300 %: text, row heights, column widths, pictures, charts and text boxes. View → Zoom has *Zoom in* (Ctrl+Alt+=), *Zoom out* (Ctrl+Alt+-) and *Actual size* (Ctrl+0). Clicking the percentage in the status bar also resets it. Zoom only changes the display. Row heights and column widths are stored at 100 %, also when you resize them while zoomed.

### Exporting

File → Export writes files that open without PySheet. Formulas contribute their last calculated values, so recalculate first.

- **Excel workbook (.xlsx):** values, number formats, fonts, colours, borders, alignment, column widths, row heights and merged cells. An extra sheet, *PySheet code*, lists every formula, script, LaTeX cell and definition. Written without extra packages.
- **CSV:** the current sheet. You choose the separator (`;`, `,` or Tab), the decimal mark and whether numbers are written as displayed. UTF-8 with a byte-order mark, so Excel reads accents correctly.
- **Standalone HTML page:** one self-contained file with all sheets, formatting, pictures, charts and rendered LaTeX embedded (no network needed). Resting the pointer on a calculated cell shows its code.

### Saving in the background

Ctrl+S takes an instant snapshot of the workbook; compressing, writing and verifying the file happen in the background, so you can keep working (the title bar shows "(saving…)"). Edits made during a save keep the workbook marked as unsaved; pressing Ctrl+S again meanwhile saves them right after. Closing, opening another file or New waits for a running save.

### Saving on network drives

Saving writes a temporary file next to the workbook, checks it, then swaps it in. Some network shares let you modify files but not delete or replace them, which made re-saving fail with "access denied". PySheet then writes the checked content into the existing file and verifies it. For the rest of the session it goes straight to that method for that file. If even that fails partway, the message tells you where a complete copy was left.

### Cell editor, charts and pictures

- Right-click a cell → *Open in cell editor* edits it in the cell editor panel; for a chart the same item is in the chart's menu.
- Insert → *Empty chart* creates a chart with starter Matplotlib code and opens it in the cell editor.
- Pasted pictures float over the sheet. Turn off *Pasted pictures float over the sheet* in Preferences to put them in the cell instead.
- The formula bar grows to show multi-line code only while you edit in it. Preferences → *Formula bar grows for multi-line code* also offers *Always* (the old behaviour) and *Never*. Its tooltip says how many lines are hidden.

### Calculation

- **Run (F5)** runs the embedded modules, then the global code, then each sheet's code, then recalculates everything.
- Nothing runs when a workbook opens. Formulas show their cached results until you press Run.
- In a workbook with no Python code of its own (no global, sheet or module code), entering a formula starts calculation by itself; you don't need to press Run first.
- A formula that has not been calculated yet shows its code in grey instead of an empty cell. A formula whose result is `None` shows a grey `None`.
- Once Run has been pressed, editing a cell recalculates only the formulas that read it.
- Editing code does not run it. Press ▶ Run in the *Python code* panel. Only formulas that use names the code changed are recalculated.
- **F9** calculates now (useful when automatic recalculation is switched off). **Ctrl+Alt+F9** recalculates everything.
- **Cancel** interrupts running code. If the code ignores the interrupt (for example, it is stuck inside a native library), you are offered a restart of the Python session.

### Code editing

**Python code panel** (View ▸ Python code). You choose the block to edit in the panel's drop-down: global definitions, a sheet's code, or an embedded module.

- **Running.** ▶ Run (or **Ctrl+Enter**) saves the block to the workbook as one undoable step and runs it.
  - If you leave the editor without running, your edits are still saved to the workbook, but they do not run. Until you run them, the panel shows **● not run**.
- **Separate windows.** ⧉ opens the same block in a separate floating window. Both windows edit the same text.
  - ↗ detaches the panel or puts it back.
- **Embedded modules.**
  - **+ Module** creates a new embedded module.
  - **Import .py…** (also in the File menu) copies an external `.py` file into the workbook as an embedded module.

**Cell editor** (**Ctrl+Shift+E**) is a full editor for the current cell's formula, script, LaTeX or value.

- **Apply** (**Ctrl+Enter**) writes the text to the cell. **Apply & Run** does the same for a Script cell and then runs it.
- With **Follow selection** on, the editor loads whichever cell you select. If you have edits you haven't applied, it stays on the original cell until you apply or revert them.

**Editor features**

| Feature | How |
|---|---|
| Syntax highlighting, line numbers | — |
| Auto-indent | Enter |
| Indent / dedent | Tab / Shift+Tab |
| Toggle comment | Ctrl+/ |
| Folding | Click a gutter arrow; Ctrl+Shift+[ / ] folds or unfolds the current block; Ctrl+K Ctrl+0 / Ctrl+K Ctrl+J folds or unfolds everything |
| Function navigation | Drop-down at the top right of the panel |
| Go to line | Ctrl+G |
| Find / replace | Ctrl+F / Ctrl+H; match case, whole word, regular expressions (`\1` back-references), F3 / Shift+F3 for next / previous |

**Autocomplete**

- Completions appear while you type (after `.`, or after three letters of a name), or on demand with **Ctrl+Space**.
- After Run has been pressed, completions come from the running Python session, so your own objects and imported libraries are included. They are answered even while a long calculation is running.
- Completion looks up attributes without running any of your code (properties are not evaluated).
- Before Run, completions come from the code you are editing, the workbook API, keywords and builtins.

**Console** (bottom panel; **Ctrl+Shift+P** focuses the input) is an interactive Python prompt that runs in the current sheet's namespace.

- **Enter** runs the input once it is complete. For multi-line statements, finish with an empty line, as in the Python REPL.
- **Shift+Enter** adds a line; **↑ / ↓** recall earlier inputs.
- The value of the last expression is printed and stored in `_`.
- Variables you create stay in the session, and formulas can read them.
- Console input may write to the workbook, like a script. Its changes are undoable, and if the input fails they are rolled back.
- The **History** tab lists every run: definitions, calculation batches, scripts and console input, with duration and status.

**Jumping to errors.** Double-click a traceback line in the console or the details panel to open the code at that line. This works for global, sheet and module code (in the code panel) and for formulas and scripts (in the cell editor).

**External modules**

- Python ▸ Module search paths… adds folders to `import`. Paths are relative to the workbook's folder.
- Modules imported from those folders are loaded from disk again on every full Run, so edits you make in an external IDE take effect.
- This is how to reuse a script library across workbooks.

### Controls (buttons, checkboxes, dropdowns, sliders)

**Insert ▸ Button / Checkbox / Dropdown / Slider…** puts a control in the current cell. Right-click ▸ *Control properties…* (**Ctrl+Alt+P**) edits it.

| Control | Operate with | Value |
|---|---|---|
| Button | click, or Space/Enter when the cell is selected | none |
| Checkbox | click or Space | `True` / `False` |
| Dropdown | click or Space | the chosen option, from a fixed list or from a range such as `Lists!A1:A10` |
| Slider | drag (the value is committed when you release), **+** / **−** step, PgUp / PgDn ×10 | snapped to min / max / step |

**Where the value is stored.** By default it is in the control's own cell. Set *Value cell* to store it in another cell, for example `B3` or `Inputs!C2`.

- Formulas read the value with `cell(...)`, so changing a control triggers the normal recalculation.
- Every value change is an undoable step.

**Clearing a cell** with Delete keeps its control. Insert ▸ *Remove control* removes it.

**Callbacks.** Each control can have either one of these, or nothing:

- a **function name** (`import_data`, `rfutils.run_sweep`) from the global, sheet or module code. It is called as `f(event)` if it takes an argument, otherwise as `f()`;
- **inline code**, which runs like a script body with `event` defined.

**Event fields:**

| Field | Contents |
|---|---|
| `event.kind` | `button`, `checkbox`, `dropdown` or `slider` |
| `event.cell` | cell proxy of the control |
| `event.sheet` | its sheet |
| `event.value` | the new value |
| `event.old_value` | the previous value |
| `event.control` | the control's settings |

**How callbacks run**

- Callbacks have script permissions: their workbook edits are undoable and are rolled back if the callback raises.
- Callbacks of checkboxes, dropdowns and sliders run **after the recalculation the value change caused**, so they see up-to-date formula results.
- Callbacks need an initialised session. Clicking a button before Run offers to run the code first.
- Changing a control's value always works; when Python isn't initialised, its callback is skipped and the console says so.

**Creating controls from scripts:**

```python
sheet.add_button("D2", text="Import data", callback="import_data")
sheet.add_checkbox("D3", label="Verbose", value=True)
sheet.add_dropdown("D4", options=["LNA", "Mixer"], callback=on_part)   # a function or its name
sheet.add_slider("D5", min=0, max=1, step=0.05, link="B5", code="print(event.value)")
sheet.remove_control("D2"); sheet["D3"].control                       # read the settings back
```

### Change events

Register handlers in the global or sheet code. They run when *you* change cells: typing, pasting, clearing, or operating a control.

```python
@on_change("Inputs!B2:B20")
def validate(event):
    for cell, old, new in event.changes:      # one event per edit; a paste gives several changes
        if isinstance(new, (int, float)) and new < 0:
            cell.sheet["C1"] = "negative input in " + cell.address
```

- **What does not trigger handlers:** edits by scripts, callbacks, handlers or the console, undo/redo, and formula recalculation. This prevents endless loops.
- **Failures:** if a handler raises, its own workbook edits are rolled back. Your edit stays.
- **Re-running code:** a full Run clears the registrations and the code registers them again, so they never pile up.
- **Sheet references:** in global code, give a sheet name (`"Sheet1!A1:A10"`). In a sheet's code, a reference without a sheet name means that sheet.

### Undo history of scripts and callbacks

- Each workbook change made by a script, button, callback, change handler or console input is its own undo step. Its label names the run, for example `Button 'Run sweep' B7: E5`.
- **Edit ▸ Undo last script/callback run** (**Ctrl+Alt+Z**) undoes the whole run in one go; **Ctrl+Alt+Y** redoes it.
- **View ▸ Undo history** lists every change, with each run shaded as a group. Click an entry to undo or redo up to that point.
- The console's **History** tab shows when each run happened and whether it succeeded.

### Pictures

- **Insert ▸ Picture in cell…** puts a PNG, JPG, BMP, GIF or SVG file into the current cell. The picture is scaled to fit the cell, and the row and column grow to show it. Resize the row or column to change its size.
- **Insert ▸ Picture over the sheet…** floats the picture over the grid. Drag it to move it and drag its corner to resize it; it keeps its proportions.
- Right-click a picture cell ▸ *Float picture over the sheet*, or a floating picture ▸ *Put picture in the cell*, to switch between the two.
- **Insert ▸ Picture behind the cells…** puts the picture *under* the grid, with its top-left corner at the current cell. Every cell on top of it keeps working: click, select, type, format and enter formulas as usual. Empty cells and cells without a fill colour are transparent, so the picture shows through; a fill colour covers it. Use it to read values off a measured plot, annotate a board layout or schematic, or fill in a form.
  - Right-click any cell over the picture ▸ *Picture behind the cells* to change it: **Move or resize** shows a frame you drag to move, drag at the corner to resize (it keeps its proportions; hold Shift to stretch). The arrow keys nudge it 1 pixel at a time, 10 with Shift. Press Enter or Esc, or click a cell, when done. The same menu has **Opacity** (100, 75, 50 or 25 %), **Original size**, **Bring in front of the cells**, copy, save and delete.
  - A floating picture ▸ *Send behind the cells* (or a picture cell ▸ *Send picture behind the cells*) moves an existing picture there and frees its cell.
  - The picture moves with its top-left cell when rows or columns are inserted or deleted, and doesn't stretch when they are resized. All changes are undoable. The HTML export lists these pictures after the sheet; the Excel export leaves them out.
- **Ctrl+V** pastes a picture from the clipboard into the current cell.
- Pictures are stored inside the workbook file. **Delete** removes a picture.

### Importing CSV and text files

**File ▸ Import CSV / text…** (**Ctrl+Shift+I**), or drop a file on the window.

- **Detection:** the wizard detects the encoding (UTF-8, Windows-1252, Latin-1, or UTF-16 if the file starts with a byte-order mark), the delimiter (`,` `;` tab `|` space), a decimal comma, and a header row. You can override each of them.
- **More options:** a thousands separator, skipping the instrument header lines at the top, a date format, and a type per column (auto, text, number, date, skip).
- **Preview:** shows the converted values before anything is written.
- **Destination:** a new sheet named after the file, or the current sheet starting at a cell.
- **Undo:** one undo step removes the whole import, including the new sheet.

From code: `read_table("data/meas.csv", decimal=",")` returns typed rows without changing the workbook, and works in formulas. `workbook.import_csv(path, sheet="Meas")` and `sheet.import_csv(path, at="C3")` write the data, in scripts and callbacks. Relative paths are relative to the workbook's folder.

Very large tables (millions of cells) are better kept as a DataFrame: `pandas.read_csv` in a formula, viewed with *View value in window*.

### Trust prompt

Opening a workbook whose code is not trusted on this computer shows what would run before anything runs:

- how many lines of global, sheet and module code, formulas, scripts and control callbacks;
- which modules the code imports;
- the code itself.

**Keep Python disabled** is the default: cached results stay visible and a banner offers to trust later. **Python ▸ Trusted workbooks…** lists and revokes trusted fingerprints. To show only the banner, without the prompt, turn the prompt off in **Edit ▸ Preferences**.

### Autosave and recovery

- While a workbook has unsaved changes, a recovery copy is written every 2 minutes (configurable, or off) to the user data folder.
- Saving, and closing normally, delete the copy.
- If PySheet or Windows stops unexpectedly, the next start lists the recovery copies to restore or delete.
- A restored workbook keeps its original file name and counts as unsaved.
- If PySheet hits an unexpected internal error, it saves a recovery copy straight away and shows the error details.
- Saving keeps the previous file as `.pysheet.bak` (optional). Saves are atomic, and on Windows they retry briefly when a virus scanner or sync client holds the file.
- A log is kept in `userdata/logs/pysheet.log` (**Help ▸ Open log folder**).

### Charts

A chart is a **formula cell whose result is a figure**. Its data bindings are the cells the code reads, so charts update through the same dependency tracking as every other formula.

**Insert ▸ Chart from selection** (**Alt+F1**)

- Writes editable Matplotlib code for the selected columns. The first column becomes x, and series names are taken from a header row.
- Chart types: line, scatter, bar, log-x, log-y.
- The code goes into a free cell to the right of the data. Change it later with **Edit code…** (cell editor).

```python
from matplotlib.figure import Figure
fig = Figure(layout="constrained")
ax = fig.subplots()
x = cells("A2:A22")
ax.plot(x, cells("B2:B22"), label='S21 (dB)')
ax.set_xlabel('f (GHz)')
fig
```

**Which results are drawn**

- Any formula that returns a Matplotlib `Figure` or `Axes` is drawn.
- So is any object with `_repr_png_` or `_repr_svg_` (the Jupyter convention many libraries follow), and any PIL image.
- Without chart options, such a cell shows a thumbnail. The details panel shows the full image.
- With chart options, the picture floats over the sheet, anchored at a cell.

**Charts on the sheet**

- Drag a chart to move it; drag its corner handle to resize it.
- Moving or resizing is an undo step and does not re-run your code: the session redraws the existing figure at the new size.
- Double-click a chart, or right-click ▸ *Open in window*, to open it in its own window.

**Right-click menu on a chart:** refresh, edit code, refresh mode, show on the sheet or only in the **Charts panel**, title, copy image, save PNG/SVG, delete.

**Refresh**

- *Automatic* (the default) redraws a chart when its data changes.
- *Manual* marks the chart "stale" instead; redraw it with **Refresh** (**Ctrl+Alt+R**).
- Every chart is drawn on Run.

**Chart window**

- The chart is redrawn at the window's size.
- Hovering shows the data x/y under the cursor and a tooltip for the nearest data point. Dates on the x axis are formatted as dates.
- Dragging a rectangle zooms to it: PySheet asks the session to redraw with those axis limits, without re-running your code. *Reset zoom* goes back.
- You can copy the image or save it as PNG.

**Interactivity limits.** Read-outs, tooltips and zoom work for ordinary 2-D Matplotlib axes. Polar and 3-D axes, and the generic `_repr_png_` / `_repr_svg_` objects, are shown as static images. Callbacks when you select a plot point are not implemented; the spec did not select them.

**Saving and creating charts in code**

- The rendered image is saved in the file as the cell's cached result, so a reopened workbook shows its charts before any code runs.
- Images are rendered at twice the size for sharp display on high-resolution screens.
- Scripts can create charts too: `sheet.add_chart("H1", code, anchor="J2", width=600, height=380, refresh="manual")`.

pyplot works as well (`fig, ax = plt.subplots()`): PySheet closes the pyplot figures it has drawn, so they don't pile up across recalculations.

### LaTeX cells

LaTeX cells are drawn with **Matplotlib MathText** inside the application: no TeX installation and no network access needed.

- **Input without `$`** is drawn as one formula, for example `G_T = \frac{|S_{21}|^2 (1-|\Gamma_S|^2)}{\dots}`.
- **Input with `$`** is drawn as text with inline math, for example `Gain $G_0$ at $f_c$`.
- **Font and alignment.** The cell's font size, colour and alignment apply.
- **Row height.** Entering a formula grows the row to fit it, as part of the same undo step.
- **Errors.** A parse error shows the source text in the cell and the error in its tooltip.
- **What MathText covers.** A large subset of TeX math (fractions, roots, sub/superscripts, Greek letters, `\mathrm`, accents, operators), but not LaTeX packages or text-mode environments.

### Previews of arrays and DataFrames

**Cell details panel**

- NumPy arrays, Pandas DataFrames/Series and nested lists appear as a scrollable table, with shape, dtypes, column names and index.
- Images and LaTeX appear as pictures.
- **Open in window** (**Ctrl+Alt+V**) shows the whole value. Large frames load lazily as you scroll.

**Format ▸ Object display**

- *Expanded* shows the multi-line view of a complex value inside the cell; enlarge the row to see more.
- *Compact* (the default) is one line, such as `DataFrame 21×2`.

### Formula and script API

```python
cell("A1"), cell("Sheet2!B3")             # value; the dependency is recorded
cells("B2:B101")                          # 1-D list for one row or column, otherwise a list of rows
workbook["Measurements"]["B2"]            # cell proxy; a proxy in the final expression is unwrapped to its value
sheet["A1"].value, sheet["A1"].style.bold
spill(array_or_list_or_df, header=False)  # fill neighbouring cells; #SPILL! if they are occupied
progress(0.4, "fitting…")                 # progress shown in the status bar
```

Only Script cells (and button callbacks, from M6) may write to the workbook:

```python
sheet["A1"] = 100
sheet["B2:B101"] = values
sheet["C1"].formula = 'cell("A1") * 2'
sheet["A1"].style.update(bold=True, background="#fff2cc")
workbook.add_sheet("Results")
```

- A formula that tries to write raises `WorkbookWriteError`.
- If a script fails, all of its workbook changes are rolled back. Changes it made to files or Python objects are not undone.
- When a script succeeds, each cell it changed becomes its own undo step, tagged with the script's execution id.

Embedded modules (*Python code* ▸ **+ Module**) can be imported by name. Inside a module, get the API with `from pysheet_api import cell, cells`.

### Parallel formulas

Formulas run one at a time by default. You can mark a formula with **Cell ▸ Parallel-safe formula** (shown as ∥) so it runs in a pool of worker processes. A parallel formula:

- must not depend on shared mutable state;
- must return a value that can be transferred (built-in types, NumPy, Pandas);
- runs in a worker that has its own copy of the definitions. That copy is executed again in the worker, so definitions should have no side effects.

### Python environment

**Python ▸ Environment…** (or click the Python label at the bottom right of the window) lists the Python installations found on this computer: the py launcher's versions, Python on `PATH`, the global Python behind a virtual environment, and conda environments. Double-click one to use it for all workbooks. You can also browse to any Python 3.9 or newer, and set an override for one workbook.

- **Nothing to install in the external environment.** PySheet passes its kernel to the interpreter on startup.
- **Test button.** It reports the Python version and which of NumPy, Pandas, Matplotlib, SciPy and SymPy are installed.
- **Bundled Python.** If you choose nothing, the application's own Python is used. It provides the libraries PySheet ships (NumPy and Pandas), but you cannot install packages into it.
- **Missing packages.** A missing import is reported in the cell and the console, with a `pip install` hint for the selected interpreter.

### Trust

- A new workbook is trusted.
- An opened workbook is trusted only if its executable content (all code, formula and script sources) matches a fingerprint stored on this computer.
- Untrusted workbooks show their cached values and a banner, and no code runs. If code is changed outside PySheet, the workbook must be trusted again.
- Trust is not a sandbox: trusted code runs with your user permissions.

## Architecture

```text
GUI (PySide6)  ──commands──▶  Workbook model  ◀──results──  Engine (graph, scheduler, generations)
   gui/                         core/                         calculation/
                                  │                               │ framed pipe protocol (JSON + binary blobs)
                          persistence/ (.pysheet ZIP)             ▼
                                                     Authoritative session process  (+ optional pool)
                                                     kernel/  – any Python ≥ 3.9
```

- **Model.** `core/` holds sparse cells and interned styles. All edits go through undoable commands (`core/commands.py`), and the model emits events. It has no Qt dependency and works headlessly (`app/controller.py`).
- **Kernel.** `kernel/` is standard library only (NumPy and Pandas are optional) and compatible with Python 3.9+, so it runs inside external interpreters.
  - The session keeps a mirror of the workbook, the persistent namespaces, and the live Python objects behind formula results.
  - Results that cannot be transferred are shown as their `repr`; the live object stays usable by other formulas.
- **IPC.** The worker's original stdin/stdout are duplicated for the protocol.
  - fd 0 and fd 1 are redirected, so `print` and output from C code reach the console instead of corrupting the channel.
  - No pickle is used. Values use the same allow-listed serializer as the file format (`kernel/values.py`).
- **Dependency tracking.** Dependencies are recorded at runtime through `cell()`, `cells()` and the proxies. They are replaced after every evaluation, so conditional reads work.
  - Global names are tracked through the formula's code object, which is how definition changes invalidate the right formulas.
  - Each formula carries a generation number, and every input edit is logged with a sequence number. A result is discarded if it is from an old generation, or if any input it read changed after it was dispatched (even when its dependencies were not yet known).
  - Cycles are detected while evaluating. You get `#CYCLE!` with the path shown in the details panel.
- **File format.** `.pysheet` is a ZIP containing a manifest, JSON metadata, `.py` sources, `.npy` payloads and the result cache.
  - Loading accepts only allow-listed member names and checks sizes and compression ratios.
  - Loading never unpickles anything and never runs code.
  - Saving writes a temporary file, validates it by reading it back, then atomically replaces the original. The previous version is kept as `.bak`.

## Decisions taken in this release

| Spec item | Decision |
|---|---|
| OPEN 1 – parallelism | Formulas run one at a time in the main session by default. Parallel execution is opt-in per cell. |
| OPEN 2 – a script fails | Its workbook changes are rolled back, in both the session and the model. |
| OPEN 3 – reopening a workbook | Cached results are shown; nothing runs until you press Run. |
| OPEN 4 – runtime | The app is frozen; workbook code runs in a user-selected external environment, with the app's own Python as a fallback (see note). |
| `sheet["A1"]` | Returns a cell proxy (`.value`, `.formula`, `.style`, …). Arithmetic works on its value, and a proxy in a formula's final expression is unwrapped. |
| `cells()` shape | 1-D list for a single row or column, otherwise a list of rows. `sheet["A1:C3"].grid()` always returns rows. |
| First Run in a session | Initialises everything (all code blocks, then a full recalculation). Later Runs re-run only the chosen block. |
| Script cells before Run | Not allowed. The app offers to run Run first. |
| Controls | Stored as cell metadata. Callback names and code count as executable content, so changing them makes an opened workbook untrusted again. |
| Scripts triggering change events | No. Only your own edits fire `on_change`, which prevents loops. |
| Callbacks of value controls | Run after recalculation has finished, and see the new formula results. |
| What a chart is | A formula cell, with presentation options stored in the cell (anchor, size, refresh mode, placement). Data bindings come from dependency tracking. |
| Matplotlib interactivity | Figures are drawn in the Python session. The app gets the image plus axes and data metadata, so read-outs and tooltips work locally, and zooming redraws in the session. |
| LaTeX renderer | MathText inside the application, which therefore depends on Matplotlib. Bundled KaTeX or MathJax was not needed. |
| Bundled Python | NumPy, Pandas and Matplotlib only, which is the "minimal" fallback. SciPy and others need an external environment or `PYSHEET_EXTRA_PACKAGES` at build time. |
| Version history | `.bak` of the previous save plus recovery copies. Full version snapshots are in the deferred list. |

**Note on OPEN 4 (fallback runtime):** the app needs NumPy and Pandas itself, to load and save array and DataFrame values without losing data. The bundled fallback therefore includes them. It is still the "minimal" fallback in the sense that you cannot install anything into it.

## Not yet implemented (deferred phases, spec §6.2 and §6.3)

- **Advanced phases (§6.3):** PDF export and report templates, offline HTML export with browser-side Python, the standalone simplified-app export wizard, Linux packaging. The code is platform-neutral and the tests run on Linux.

- **Rows and columns:** hide, group, outline and freeze panes are deferred. The fill handle copies; it does not continue number series (1, 2, 3, ...).
- **Deferred items in spec §6.2:** Excel import, JSON import, linked files with refresh, version snapshots, named ranges, structured tables, conditional formatting, a graphical chart editor (charts are edited as code for now), more plot adapters, floating pictures that are not charts.
- **Controls:** there is no text-input control; an ordinary Value cell with an `on_change` handler does the same job. Control appearance (colours, sizes) cannot be edited, and control properties cannot be computed by Python, as the spec says.

## Project layout

```text
pysheet/
  kernel/        addressing, values (serializer), framing, protocol, codeexec, api, session, completion, controls,
                 plotting (adapters), csvio, worker_main
  core/          cell, styles, worksheet, workbook, commands (undo), events, parsing, formatting, controls, charts,
                 csv_import
  persistence/   workbook_file (.pysheet), migrations
  calculation/   graph (dynamic dependencies), engine (scheduler / coordinator)
  runtime/       process (worker subprocess), environment (interpreter selection, probing)
  security/      trust (fingerprints, trust store)
  app/           main, controller, settings, paths, recovery, selftest, logs
  gui/           main_window, import_dialog, release_dialogs, grid (view/delegate/editor), spreadsheet_model, docks (formula bar, details),
                 code_editor (editor, find bar, folding, completion), code_views (code docks, cell editor),
                 code_analysis (Qt-free folding/outline/traceback parsing), console (REPL, history), undo_view,
                 charts (overlays, chart window, charts panel), latex, images, data_viewer,
                 dialogs (incl. control properties), shortcuts
packaging/       PyInstaller spec, launchers, icon, build_windows.py
.github/         Windows CI build + frozen self-test
tests/           pytest suite
```
