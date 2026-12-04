# Code and fields

Code blocks are Python that runs inside the report, like cells in a Jupyter notebook. Their outputs (text, tables, plots) are part of the report, and **fields** put single values into the text.

## Code blocks

- Add one with `/code`, **Insert ▸ Code block**, or by typing ```` ``` ```` at the start of a line.
- The editor is a real code editor: syntax colours, auto-indent, bracket matching, and **completion** from the running session (names, attributes, keys) as you type.
- Every block has a ▶ button, an execution count `[3]` and its outputs below.

### Running

| Do | To |
|---|---|
| **Ctrl+Enter** or ▶ | Run this block |
| **Shift+Enter** | Run this block and move to the next one |
| **F5** (Kernel ▸ Run all) | Run every block from the top |
| Kernel ▸ Run above / Run below | Run the blocks before / from the cursor |
| **F9** (Kernel ▸ Update fields) | Recompute all fields |
| **Ctrl+Shift+C** (Kernel ▸ Interrupt) | Stop the running code (like Ctrl+C in Python) |
| Kernel ▸ Restart | Start a fresh session: all variables are forgotten |

All blocks of a document share one Python session, so a variable set in one block is known in the next, in the order you run them.

### Outputs

- The value of the **last expression** is shown (end it with `;` to hide it).
- **Printed text** (stdout and stderr) appears in order.
- **Matplotlib figures** the block leaves open are shown as pictures and closed. Use `matplotlib.use("Agg")` or simply `import matplotlib.pyplot as plt` and draw.
- **DataFrames** become tables; in Word they are real tables.
- `display(obj, caption=None, style=None)` shows anything at any point: values, DataFrames, figures, LaTeX. `display(df, style="measurement")` shows a table with PASS/FAIL (see [measurement tables](measurements.md#from-code)).
- **Errors** show the error and only the lines of your own code.
- Outputs are saved in the `.pyreport` file and shown when the document opens, without running anything.
- A block whose code changed after it ran shows "edited since run" and its output is dimmed until it runs again.

### What the export shows

Per block, the `show` setting decides what goes into Word: `code+output`, `output`, `code` or `none`. Set it in the source view (```` ```python {#code:x show=output} ````). Without a setting, a block labelled `code:` (a listing) shows its code, and other blocks follow the template profile's default (usually output only).

A code block with a caption and a `fig:` label makes its output a numbered figure: ```` ```python {#fig:gain caption="Measured gain."} ````.

## Fields

A field shows the value of a Python expression inside the text, for example "The maximum gain is **19.6** dB."

- **Ctrl+Shift+F** (Insert ▸ Field), or *Field (Python value)* in the `/` menu: type the expression and Enter.
- Or type it: `{=gain.max():.1f}` turns into a field when you type the closing `}`.
- The part after the first `:` is a format, as in f-strings: `.1f`, `.3e`, `,.0f`, `%`.
- Double-click a field to change it.
- Fields are computed after every run and with **F9**. Their last values are saved with the document and shown without running anything.
- A grey field may be out of date (code it uses changed since); a red one failed (hover to see the error).
- In Word, fields become plain text with their last value. The export warns about fields without a value.

## Your Python

- Code runs in **your own Python**, not in PyReport's. Choose it with **Kernel ▸ Choose Python…** (asked automatically the first time), for all documents or for the open document only.
- Nothing has to be installed into that Python for PyReport: the kernel code is put on its path when the session starts. Install the packages your code needs there (`pip install numpy pandas matplotlib`).
- If a package is missing, Python's own `ModuleNotFoundError` names it; install it into the Python you chose.
- The status bar shows the session's state; **Kernel ▸ Restart** starts it again.

## Trust

Code in a report can do anything a program can do on your computer. So:

- Opening a report **never runs code**. Saved outputs and field values are shown as they were.
- Before a report's code runs for the first time, PyReport shows what it contains (number of code blocks and fields) and asks whether to trust it.
- The trust is remembered for exactly that content: code blocks and field expressions. If someone else changes the code, you are asked again. Your own edits are re-trusted when you save.
- Trust is not a sandbox: trusted code runs with your permissions.
- Data-only parts (measurement tables, sheet figures, pictures) never need trust.

## The console

**Kernel ▸ Console** opens the console dock. It shows everything code prints, and has a prompt that runs Python in the same session as the document's blocks, which is useful for trying something out or inspecting a variable.

## Functions for code in documents

These are available in every code block and field without importing anything (also as `import report`):

| Function | Gives |
|---|---|
| `data("run3.csv", **options)` | An embedded data file as a DataFrame (a list of rows without Pandas). CSV/TXT use the settings chosen in the import wizard; options override them. Excel files go through `pandas.read_excel`; Touchstone files give a `Touchstone` object |
| `touchstone("amp.s2p")` | S-parameters: `.f` (Hz), `.s[point, i, j]` (complex), `.z0`, `.nports`, and `.network` (a scikit-rf `Network`, if scikit-rf is installed) |
| `table("tbl:spec", numbers=True)` | A labelled table of the document as a DataFrame; numbers are read from text like "19.6 dB" or "3,0". Measurement tables carry their column roles in `df.attrs["roles"]` |
| `workbook("tbl:budget")` / `workbook("budget.xlsx")` | The cached values of a workbook shown as a sheet figure: `wb["B4"]`, `wb["Results!B4"]`, `wb.range("A1:C5", header=True)`, `wb.table()`, `wb.sheets` (see [Sheet figures](sheets.md#reading-values-from-code)) |
| `asset_path("run3.csv")` | The path of a private copy of an embedded data file, for any library that wants a file name |
| `verdict()` | The document's overall measurement result: `"PASS"`, `"FAIL"`, `"INCOMPLETE"` or `""` |
| `display(obj, caption=None, style=None)` | Shows an output (see above) |
