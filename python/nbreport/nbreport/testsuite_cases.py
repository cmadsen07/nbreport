"""The test cases of the manual test suite (``python -m nbreport testsuite``), as data.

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
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Tuple

Cell = Tuple[str, str, Dict]


def md(text: str) -> Cell:
    """A Markdown cell for a test case."""
    return ("markdown", text, {})


def py(text: str, *tags: str) -> Cell:
    """A code cell for a test case, with optional cell tags (``remove-cell``)."""
    return ("code", text, {"tags": list(tags)} if tags else {})


@dataclass
class Case:
    """One test: an id (``TBL-03``), a short title, what should happen, the cells that test it, its kind and, for
    tests outside a notebook, the steps."""
    id: str
    title: str
    expected: str
    cells: List[Cell] = field(default_factory=list)
    kind: str = "check"
    how: str = ""


@dataclass
class Area:
    """A part of nbreport: the id prefix, the folder its notebook goes in ("" for no notebook), a title, a text for
    the checklist, the extra front-matter lines, the files the folder needs and the cases."""
    code: str
    folder: str
    title: str
    intro: str
    cases: List[Case]
    front: str = ""
    files: Tuple[str, ...] = ()
    setup: bool = True
    heading: bool = True


def C(id: str, title: str, expected: str, *cells: Cell, kind: str = "check", how: str = "") -> Case:
    """Shorthand for a :class:`Case`."""
    return Case(id, title, expected, list(cells), kind, how)


# ----------------------------------------------------------------------------------------------- front matter

FRONT_MATTER = Area("FM", "01-front-matter", "Front matter and template fields", """\
The raw cell at the top of the notebook fills the Word template. These tests use the default profile; the
templates area (TPL) tests other templates.""", front="""\
subtitle: Fields, revisions and characters
project: Måling af støj – ÆØÅ æøå µ±°
customer: Not in any template
revisions:
- {rev: A, date: 2026-10-01, text: First issue, author: Tester}
- {rev: B, date: 2026-11-01, text: "Limits changed: µV → mV", author: Tester}
- {rev: C, date: 2026-12-04, text: Test run, author: Tester}
""", cases=[
    C("FM-01", "Title, number, revision, author, approver, date",
      "Word: the title page, header or footer (wherever the template has them) show the title `Test FM: front "
      "matter`, document number `TEST-FM`, revision `C`, author `Tester`, approver `Checker` and date `2026-12-04`. "
      "Nothing shows a placeholder such as `{{title}}`.",
      md("Look at the first page and the header and footer of the Word document.")),
    C("FM-02", "Revision table",
      "Word: the revision table has three rows A, B, C in this order with their dates, texts and authors. The text "
      "of B shows the `µ` and the arrow correctly.",
      md("The front matter has three entries under `revisions:`.")),
    C("FM-03", "Document properties",
      "Word: *File ▸ Info ▸ Properties* shows the title and author of the report (if the profile maps them; the "
      "default profile maps the title).",
      md("Open *File ▸ Info* in Word.")),
    C("FM-04", "A front-matter key no template uses",
      "The key `customer:` is not in the template. The export prints no error for it; it is simply not used.",
      md("The front matter has `customer: Not in any template`.")),
    C("FM-05", "Danish and special characters in the front matter",
      "The key `project:` holds `Måling af støj – ÆØÅ æøå µ±°`. If the template shows the project, it shows "
      "exactly these characters. The export gives no encoding error.",
      md("Danish text in the body: Æblegrød på én måde, 25 °C ± 0,5 µV.")),
])

# ----------------------------------------------------------------------------------------------------- Markdown

MARKDOWN = Area("MD", "02-markdown", "Markdown text", """\
Headings, formatting, lists and the other plain Markdown that Markdown cells can hold.""", heading=False, cases=[
    C("MD-01", "Headings on four levels",
      "Word: the headings use the template's heading styles *Heading 1* to *Heading 4*, numbered as the template "
      "numbers them (the default profile: `1`, `1.1`, `1.1.1`, `1.1.1.1`). VS Code: shown as headings.",
      md("# Level one {#sec:one}\n\nText under level one.\n\n## Level two\n\nText.\n\n### Level three\n\nText.\n\n"
         "#### Level four\n\nText.")),
    C("MD-02", "Inline formatting",
      "Word and VS Code: bold, italic, bold italic, code (monospace), strike-through, underline, highlighted "
      "(yellow) and a working link, each on its word only.",
      md("# Formatting {#sec:formatting}\n\n**Bold**, *italic*, ***bold italic***, `code`, ~~strike~~, "
         "[underline]{.underline}, ==highlighted==, [bold by span]{.bold}, and a [link](https://example.com).\n\n"
         "Mixed: ==highlight with **bold** inside== and **bold with `code` inside**.")),
    C("MD-03", "Bullet, numbered, nested and task lists",
      "Word: bullets, numbers 1 2 3, a nested level indented under item 2, a numbered list starting at 5 "
      "(5, 6) and a task list (with check boxes or as a plain list; write down which).",
      md("- Apple\n- Banana\n  - Nested one\n  - Nested two\n- Cherry\n\n1. First\n2. Second\n   1. Second a\n"
         "   2. Second b\n3. Third\n\n5. Five\n6. Six\n\n- [ ] Open task\n- [x] Done task")),
    C("MD-04", "Block quote and horizontal rule",
      "Word: the quote uses the template's quote style. The horizontal rule: write down what Word shows (a line, "
      "nothing, or an error).",
      md("> A block quote with **bold** text.\n>\n> Its second paragraph.\n\n---\n\nText after the rule."),
      kind="probe"),
    C("MD-05", "Line breaks",
      "Word: `Line one` and `line two` are on separate lines in the same paragraph (a hard break from two "
      "trailing spaces and from a backslash).",
      md("Line one  \nline two (two spaces before the break)\n\nLine one\\\nline two (backslash)")),
    C("MD-06", "Characters that mean something elsewhere",
      "Word and VS Code: all characters shown as typed: `< > & \" '`, `5 $ and 10 $`, `$5 and $10`, an e-mail "
      "address, `\\@notaref`, a percent sign and Danish letters. No reference, citation or equation is made.",
      md("Less < greater > ampersand & quotes \" ' — price $5 and $10 — mail test@example.com — "
         "escaped \\@fig:x — 100 % — æøå ÆØÅ.")),
    C("MD-07", "Emoji and symbols",
      "Write down whether Word shows the emoji and symbols (font dependent): ✓ ✗ → ≤ ≥ Ω 😀.",
      md("Symbols: ✓ ✗ → ≤ ≥ Ω µ and an emoji 😀."), kind="probe"),
    C("MD-08", "HTML in Markdown",
      "Write down what VS Code and Word do with HTML tags (`<b>`, `<br>`, `<sub>`): shown as text, applied, or "
      "dropped.",
      md("HTML: <b>bold tag</b>, a<br>break, H<sub>2</sub>O and x<sup>2</sup>."), kind="probe"),
    C("MD-09", "Footnotes",
      "Write down whether a Word footnote is made (Markdown `[^1]`), or what is shown instead.",
      md("A sentence with a footnote.[^1]\n\n[^1]: The footnote text."), kind="probe"),
    C("MD-10", "Unnumbered heading",
      "Write down whether `{.unnumbered}` (Pandoc and Quarto syntax) gives a heading without a number in Word and "
      "keeps the numbering of the next heading.",
      md("# Summary {.unnumbered}\n\nAn unnumbered summary.\n\n# After the summary\n\nShould be numbered."),
      kind="probe"),
    C("MD-11", "Subscript and superscript in Markdown",
      "Write down whether `H~2~O` and `x^2^` (Pandoc syntax) give subscript and superscript.",
      md("H~2~O and x^2^."), kind="probe"),
    C("MD-12", "A heading reference by label",
      "VS Code: `@sec:one` shows `Section 1`. Word: `Section 1`, a cross-reference to the first heading.",
      md("See @sec:one for level one and @sec:formatting for formatting.")),
])

# ----------------------------------------------------------------------------------------------------- pictures

PICTURES = Area("PIC", "03-pictures", "Pictures", """\
Pictures from `images/`, from other files, in Markdown and pasted into cells. The folder has `images/wide.png`,
`images/tall.png`, `images/small.png` and `source/photo.jpg`.""", files=("pictures", "attachment"), cases=[
    C("PIC-01", "picture() with a label and caption",
      "VS Code: the picture with `Figure 1: A wide picture.` under it. Word: the picture, with the caption "
      "`Figure 1: A wide picture.` in the caption style under it.",
      py("#| label: fig:wide\n#| caption: A wide picture.\npicture(\"wide\")")),
    C("PIC-02", "picture() with a width",
      "The picture is 200 pixels wide in the notebook and correspondingly small in Word (not page wide).",
      py("#| label: fig:tall\n#| caption: A tall picture, 200 pixels wide.\npicture(\"tall\", width=200)")),
    C("PIC-03", "picture() from another file",
      "The first run copies `source/photo.jpg` to `images/photo.png` (check the file exists). Later runs show "
      "that file. Word: `Figure 3`.",
      py("#| label: fig:photo\n#| caption: Copied from source/photo.jpg.\n"
         "picture(\"photo\", source=\"source/photo.jpg\")")),
    C("PIC-04", "A Markdown picture with a label",
      "VS Code: the picture with a `Figure 4: …` caption. Word: a numbered figure `Figure 4: A Markdown "
      "picture.`.",
      md("![A Markdown picture.](images/small.png){#fig:mdpic}")),
    C("PIC-05", "A Markdown picture with a width",
      "Word: the picture is half the text width.",
      md("![Half the width.](images/wide.png){#fig:half width=50%}")),
    C("PIC-06", "A picture inside a sentence",
      "Word: a small picture inside the line of text, not numbered and with no caption.",
      md("An inline picture ![](images/small.png) inside a sentence.")),
    C("PIC-07", "A caption without a label",
      "VS Code and Word: the picture with `A caption but no label.` under it, not numbered (nothing can refer "
      "to it). The figure numbers after it are not affected.",
      py("#| caption: A caption but no label.\npicture(\"small\")")),
    C("PIC-08", "A picture with no label and no caption",
      "Word: the picture, with no caption and no number. The figure numbers after it are not affected.",
      py("picture(\"small\")")),
    C("PIC-09", "picture() of a name that does not exist (clipboard empty)",
      "With nothing on the clipboard: the cell shows a clear message saying there is no picture and how to take "
      "one. No long traceback that hides the message.",
      py("#| export: false\npicture(\"does-not-exist\")"), kind="error"),
    C("PIC-10", "A Markdown picture whose file is missing",
      "VS Code: a broken picture. Export: a warning that names `images/missing.png`; the rest of the report is "
      "exported.",
      md("![Missing.](images/missing.png){#fig:missing}"), kind="error"),
    C("PIC-11", "A picture pasted into a Markdown cell",
      "The cell below holds a pasted picture (an attachment). Word: a numbered figure `Pasted picture.`. Then run "
      "`python -m nbreport extract report.ipynb` (see CLI-12): the picture moves to `images/` and the cell links "
      "to the file.",
      ("markdown", "![Pasted picture.](attachment:pasted.png){#fig:pasted}", {"attachment": "pasted.png"})),
    C("PIC-12", "Annotate a picture",
      "Run `annotate(\"wide\")` in a new cell (or the task *Annotate picture*). Draw an arrow and a text and save. "
      "Run PIC-01's cell again: the drawing shows in the notebook and in Word. `images/wide.orig.png` holds the "
      "original. Running `annotate(\"wide\")` again opens the drawing so it can be changed.",
      md("Annotate `wide` by hand (the window can't open in an automatic run).")),
    C("PIC-13", "Take a new picture",
      "Copy any picture (Win+Shift+S) and run a cell `picture(\"wide\", replace=True)`. The new picture replaces "
      "`images/wide.png` and its old annotations are dropped.",
      md("Replace a picture from the clipboard by hand.")),
    C("PIC-14", "References to the pictures",
      "VS Code and Word: `Figure 1`, `Figure 2`, `Figure 3`, `Figure 4`, `Figure 5` and the pasted picture's "
      "number. No reference is left as `@fig:…` text except `@fig:missing` (an error, PIC-10).",
      md("Pictures: @fig:wide, @fig:tall, @fig:photo, @fig:mdpic, @fig:half, @fig:pasted and @fig:missing.")),
    C("PIC-15", "An inline picture with a width",
      "Word: the picture inside the sentence is 1 cm wide; `{width=1cm}` is not printed. (Widths may be a "
      "percentage or cm, mm, in, pt, px.)",
      md("A small inline picture ![](images/small.png){width=1cm} inside a sentence.")),
])

# -------------------------------------------------------------------------------------------- plots and grids

PLOTS = Area("FIG", "04-plots", "Plots and picture grids", """\
matplotlib plots and `figure_grid()`.""", files=("pictures",), cases=[
    C("FIG-01", "A plot with a label and caption",
      "VS Code: the plot and `Figure 1: A sine.` under it. Word: the plot as a figure with that caption.",
      py("#| label: fig:sine\n#| caption: A sine.\nx = np.linspace(0, 10, 200)\nplt.plot(x, np.sin(x))\n"
         "plt.xlabel(\"Time / s\")\nplt.ylabel(\"Signal / V\")")),
    C("FIG-02", "A plot with no label",
      "Word: the plot without caption or number; the next figure is `Figure 2`.",
      py("plt.plot(x, np.cos(x))")),
    C("FIG-03", "Two plots in one cell with one label",
      "Write down what Word shows: both plots in one figure, only one, or two figures.",
      py("#| label: fig:two\n#| caption: Two plots from one cell.\nplt.plot(x, x)\nplt.show()\n"
         "plt.plot(x, -x)\nplt.show()"), kind="probe"),
    C("FIG-04", "A picture grid",
      "VS Code: three pictures side by side with (a), (b), (c) under them and the figure caption. Word: one "
      "figure with sub-captions `(a) Wide`, `(b) Tall`, `(c) Sine` and the caption `Figure 3: A grid.` (or the "
      "number that follows FIG-03).",
      py("#| label: fig:grid\n#| caption: A grid.\nfig, ax = plt.subplots()\nax.plot(x, np.sin(x))\n"
         "figure_grid((\"wide\", \"Wide\"), (\"tall\", \"Tall\"), (fig, \"Sine\", \"fig:gridsine\"), cols=3)")),
    C("FIG-05", "References to the parts of a grid",
      "VS Code and Word: `@fig:grid` gives `Figure n`, `@fig:grid.b` gives `Figure nb` and `@fig:gridsine` "
      "gives `Figure nc` (with the grid's number n).",
      md("The grid is @fig:grid; its second picture is @fig:grid.b and the sine is @fig:gridsine.")),
    C("FIG-06", "A grid of four in two columns",
      "Two rows of two pictures, sub-captions (a) to (d).",
      py("#| label: fig:grid4\n#| caption: Four pictures in two columns.\n"
         "figure_grid(\"wide\", \"tall\", \"small\", \"wide\", cols=2, captions=[\"One\", \"Two\", \"Three\", "
         "\"Four\"])")),
    C("FIG-07", "A grid with too many columns",
      "The cell shows a clear message that `cols` must be 1 to 6.",
      py("#| export: false\nfigure_grid(\"wide\", \"tall\", cols=7)"), kind="error"),
    C("FIG-08", "A plot shown with its code",
      "Word: the code of the cell in the code style, then the plot and caption.",
      py("#| label: fig:withcode\n#| caption: Shown with its code.\n#| show: code+output\nplt.plot(x, x ** 2)")),
    C("FIG-09", "A large high-resolution plot",
      "Word: scaled to the text width, sharp when zoomed in.",
      py("#| label: fig:big\n#| caption: A large plot.\nplt.figure(figsize=(14, 6), dpi=200)\n"
         "plt.plot(x, np.sin(3 * x))")),
    C("FIG-10", "A plot in a sub-plot layout",
      "Word: one figure with both sub-plots (one picture).",
      py("#| label: fig:subplots\n#| caption: Two sub-plots in one figure.\nfig, (a, b) = plt.subplots(1, 2, "
         "figsize=(8, 3))\na.plot(x, np.sin(x))\nb.plot(x, np.cos(x))")),
])

# ------------------------------------------------------------------------------------------------------- tables

TABLES = Area("TBL", "05-tables", "Tables", """\
`table()`, DataFrames shown directly, and Markdown tables.""", files=("csv",), cases=[
    C("TBL-01", "table() of a DataFrame with a label and caption",
      "VS Code: the table with `Table 1: Limits.` above it. Word: a table in the template's table style with the "
      "caption `Table 1: Limits.` above it (the profile's `table_caption`).",
      py("#| label: tbl:limits\n#| caption: Limits.\nlimits = pd.DataFrame({\"Parameter\": [\"Gain\", \"Noise "
         "figure\", \"Current\"], \"Unit\": [\"dB\", \"dB\", \"mA\"], \"Max\": [20, 1.5, 45]})\ntable(limits)")),
    C("TBL-02", "table() of a list of rows",
      "The first row is the header. Word: `Table 2` with 3 columns and 2 rows of data.",
      py("#| label: tbl:rows\n#| caption: From a list of rows.\n"
         "table([[\"Name\", \"Value\", \"Unit\"], [\"Voltage\", 5.0, \"V\"], [\"Current\", 0.0321, \"A\"]])")),
    C("TBL-03", "table() of a dict with a number format",
      "Every number has two decimals: `1.00`, `2.50`, `3.14`.",
      py("#| label: tbl:fmt\n#| caption: Two decimals.\ntable({\"x\": [1, 2.5, 3.14159]}, fmt=\"{:.2f}\")")),
    C("TBL-04", "Formats per column, new titles and the index",
      "The index (`a`, `b`) is the first column; columns are titled `Frequency / MHz` and `Gain / dB`; "
      "frequency has no decimals, gain one.",
      py("#| label: tbl:cols\n#| caption: Formats per column.\ndf = pd.DataFrame({\"f\": [100.0, 200.0], \"g\": "
         "[18.25, 17.94]}, index=[\"a\", \"b\"])\ntable(df, index=True, fmt={\"f\": \"{:.0f}\", \"g\": \"{:.1f}\"}, "
         "columns=[\"Frequency / MHz\", \"Gain / dB\"])")),
    C("TBL-05", "A DataFrame shown directly",
      "A DataFrame as the cell's result (without `table()`): Word shows it as a numbered table `Table 5`, "
      "without the 0, 1, 2 index column (as `table()`).",
      py("#| label: tbl:plain\n#| caption: A DataFrame shown directly.\npd.read_csv(\"data/values.csv\")")),
    C("TBL-06", "A Markdown table with a caption",
      "VS Code: the table with `Table 6: A Markdown table.` Word: a numbered table with that caption.",
      md("| Item | Min | Max |\n|------|----:|----:|\n| Gain | 15 | 20 |\n| Noise | | 1.5 |\n\n"
         "Table: A Markdown table. {#tbl:md}")),
    C("TBL-07", "A Markdown table without a caption",
      "Word: a table without caption or number; the next table number is not used up.",
      md("| A | B |\n|---|---|\n| 1 | 2 |")),
    C("TBL-08", "Column alignment in a Markdown table",
      "Write down whether Word aligns the columns left, centre and right as the `:` marks say.",
      md("| Left | Centre | Right |\n|:-----|:------:|------:|\n| a | b | c |\n| long text | x | 1.5 |"),
      kind="probe"),
    C("TBL-09", "A wide table",
      "Write down how Word fits twelve columns: smaller text, wrapped headings, or beyond the margin.",
      py("#| label: tbl:wide\n#| caption: Twelve columns.\n"
         "table(pd.DataFrame([[round(i * j * 0.37, 2) for j in range(12)] for i in range(4)], "
         "columns=[\"Column %d\" % j for j in range(12)]))"), kind="probe"),
    C("TBL-10", "A long table",
      "Write down whether the table breaks across pages and whether the header row is repeated on each page.",
      py("#| label: tbl:long\n#| caption: Sixty rows.\n"
         "table(pd.DataFrame({\"n\": range(1, 61), \"square\": [n * n for n in range(1, 61)]}))"), kind="probe"),
    C("TBL-11", "Special characters and empty values in cells",
      "Cells show `a | b`, `<tag>`, `&`, `æøå`; the empty value (NaN) is an empty cell, not `nan`.",
      py("#| label: tbl:special\n#| caption: Special characters.\ntable(pd.DataFrame({\"Text\": [\"a | b\", "
         "\"<tag>\", \"& æøå\"], \"Value\": [1.0, float(\"nan\"), 3.0]}))")),
    C("TBL-12", "An empty DataFrame",
      "Write down what happens: an error, an empty table, or nothing.",
      py("#| label: tbl:empty\n#| caption: Empty.\ntable(pd.DataFrame({\"A\": []}))"), kind="probe"),
    C("TBL-13", "Merged cells or multi-level column titles",
      "Write down what a DataFrame with two-level column titles gives in Word.",
      py("#| label: tbl:multi\n#| caption: Two-level titles.\ncols = pd.MultiIndex.from_tuples([(\"Gain\", "
         "\"min\"), (\"Gain\", \"max\"), (\"Noise\", \"max\")])\ntable(pd.DataFrame([[15, 20, 1.5]], columns=cols))"),
      kind="probe"),
    C("TBL-14", "References to the tables",
      "VS Code and Word: each reference shows `Table n` with the right n.",
      md("Tables: @tbl:limits, @tbl:rows, @tbl:fmt, @tbl:cols, @tbl:plain, @tbl:md and @tbl:special.")),
])

# ------------------------------------------------------------------------------------------ measurement tables

MEASUREMENTS = Area("MEAS", "06-measurements", "Measurement tables", """\
`measurement_table()`: limits, measured values and the PASS/FAIL verdict.""", cases=[
    C("MEAS-01", "Roles guessed from the column names",
      "VS Code: a Result column with PASS for gain and current and FAIL for noise figure (1.8 > 1.5). Word: a "
      "measurement table with the verdicts (coloured if the template does) and caption `Table 1`. The export "
      "prints `warning: tbl:meas: 2 of 3 pass, 1 fail`.",
      py("#| label: tbl:meas\n#| caption: Gain and noise.\nm = pd.DataFrame({\"Parameter\": [\"Gain\", \"Noise "
         "figure\", \"Current\"], \"Unit\": [\"dB\", \"dB\", \"mA\"], \"Min\": [15, None, None], \"Max\": [20, 1.5, 45], "
         "\"Measured\": [18.2, 1.8, 41]})\nmeasurement_table(m)")),
    C("MEAS-02", "Sign-off fields",
      "The table shows `Tested by: Tester`, the date and the equipment (in the notebook and in Word).",
      py("#| label: tbl:signed\n#| caption: With sign-off.\n"
         "measurement_table(m, tested_by=\"Tester\", date=\"2026-12-04\", equipment=\"SA-7, SG-12\")")),
    C("MEAS-03", "Other column names: lower/upper, LSL/USL, actual",
      "The roles are recognised: limits from `LSL`/`USL`, the value from `actual`. Verdicts PASS, PASS.",
      py("#| label: tbl:names\n#| caption: Other names.\nmeasurement_table(pd.DataFrame({\"Parameter\": [\"A\", "
         "\"B\"], \"LSL\": [1, 2], \"USL\": [5, 6], \"actual\": [3, 4]}))")),
    C("MEAS-04", "Roles given explicitly",
      "With `roles=` the columns `What`, `Low`, `High`, `Got` are used as parameter, min, max and measured.",
      py("#| label: tbl:roles\n#| caption: Explicit roles.\nmeasurement_table(pd.DataFrame({\"What\": [\"A\"], "
         "\"Low\": [1], \"High\": [2], \"Got\": [1.5]}), roles=[\"parameter\", \"min\", \"max\", \"measured\"])")),
    C("MEAS-05", "A missing measured value and a value exactly at the limit",
      "Write down the verdict for a missing value (empty, `-`, FAIL?) and for 20.0 with max 20 (should be PASS).",
      py("#| label: tbl:edge\n#| caption: Edge cases.\nmeasurement_table(pd.DataFrame({\"Parameter\": [\"At limit\", "
         "\"Missing\"], \"Max\": [20, 20], \"Measured\": [20.0, None]}))"), kind="probe"),
    C("MEAS-06", "A Result column that is already there",
      "The given Result column is used as it is (no extra column is added).",
      py("#| label: tbl:given\n#| caption: Given results.\nmeasurement_table(pd.DataFrame({\"Parameter\": "
         "[\"Visual\"], \"Measured\": [\"OK\"], \"Result\": [\"PASS\"]}))")),
    C("MEAS-07", "Reference to a measurement table",
      "`Table 1` in VS Code and in Word.",
      md("The verdicts are in @tbl:meas.")),
])

# ---------------------------------------------------------------------------------------------------- equations

EQUATIONS = Area("EQ", "07-equations", "Equations", """\
LaTeX equations in Markdown and from code.""", cases=[
    C("EQ-01", "Inline equation",
      "VS Code: a typeset formula inside the line. Word: a Word equation (click it: the equation editor opens).",
      md("The energy is $E = mc^2$ and the ratio is $\\frac{a}{b}$.")),
    C("EQ-02", "Numbered display equation and references",
      "Word: the equation centred with `(1)` at the right (as the template formats it). `@eq:friis` gives "
      "`(1)` and `@eq:friis[number]` gives `1`, in VS Code and in Word.",
      md("$$F = F_1 + \\frac{F_2 - 1}{G_1} + \\frac{F_3 - 1}{G_1 G_2}$$ {#eq:friis}\n\n"
         "Friis' formula is @eq:friis; its number is @eq:friis[number].")),
    C("EQ-03", "Display equation on several lines",
      "Word: one equation, the same as on one line.",
      md("$$\nP_{out} = P_{in} + G\n- L_{cable}\n$$ {#eq:multi}")),
    C("EQ-04", "Fractions, roots, sums, matrices, Greek letters and text",
      "Word shows every part correctly: fraction, root, sum with limits, a 2×2 matrix, Greek letters, `\\text{}`.",
      md("$$\\sqrt{\\frac{\\sum_{i=1}^{N} (x_i - \\mu)^2}{N}} \\quad \\begin{pmatrix} a & b \\\\ c & d \\end{pmatrix}"
         " \\quad \\alpha\\beta\\Omega \\quad \\text{if } x > 0$$ {#eq:parts}")),
    C("EQ-05", "Display equation without a label",
      "Word: centred, without a number; the next numbered equation is not affected.",
      md("$$a^2 + b^2 = c^2$$")),
    C("EQ-06", "Dollar amounts are not equations",
      "`$5 and $10` stays text in VS Code and Word.",
      md("It costs $5 and $10.")),
    C("EQ-07", "An equation from code",
      "Word: the output becomes a Word equation (not a picture or plain text).",
      py("from IPython.display import Math\nMath(r\"\\int_0^\\infty e^{-x}\\,dx = 1\")")),
    C("EQ-08", "aligned equations",
      "Write down whether `\\begin{aligned}` is shown aligned in Word.",
      md("$$\\begin{aligned} a &= b + c \\\\ d &= e - f \\end{aligned}$$ {#eq:aligned}"), kind="probe"),
    C("EQ-09", "Invalid LaTeX",
      "The export gives a warning (or keeps the LaTeX as text); the rest of the report is exported.",
      md("$$\\frac{1}{$$ {#eq:broken}"), kind="error"),
    C("EQ-10", "Equations in a heading, a table and a caption",
      "Word: the formula shows inside the heading, the table cell and the figure caption.",
      md("## The value $x^2$\n\n| Name | Formula |\n|---|---|\n| square | $x^2$ |\n\nTable: The formula $x^2$. "
         "{#tbl:formula}")),
])

# --------------------------------------------------------------------------------------------------- code cells

CODE = Area("CODE", "08-code", "Code cells and their outputs", """\
What the export does with code, printed text, results and errors. The default profile shows outputs and not code
(`code_default: output`).""", cases=[
    C("CODE-01", "Default: only the output",
      "Word: `default shows output` as text, without the code.",
      py("print(\"default shows output\")")),
    C("CODE-02", "show: code+output",
      "Word: the code in the code style, then the output.",
      py("#| show: code+output\nprint(\"code and output\")")),
    C("CODE-03", "show: code",
      "Word: only the code, no output.",
      py("#| show: code\nprint(\"only code\")")),
    C("CODE-04", "show: none",
      "Word: nothing from this cell.",
      py("#| show: none\nprint(\"SHOULD NOT BE IN WORD (show none)\")")),
    C("CODE-05", "export: false",
      "Word: nothing from this cell.",
      py("#| export: false\nprint(\"SHOULD NOT BE IN WORD (export false)\")")),
    C("CODE-06", "The cell tag remove-cell",
      "Word: nothing from this cell.",
      py("print(\"SHOULD NOT BE IN WORD (remove-cell)\")", "remove-cell")),
    C("CODE-07", "A numbered listing",
      "Word: the code with the caption `Listing 1: A small function.` `@code:func` gives `Listing 1`.",
      py("#| label: code:func\n#| caption: A small function.\n#| show: code\ndef gain(p_in, p_out):\n"
         "    return p_out - p_in"),
      md("The function is in @code:func.")),
    C("CODE-08", "Several printed lines and stderr",
      "Word: the printed lines in order as one block; the stderr text too (or write down if it is left out).",
      py("import sys\nfor i in range(3):\n    print(\"line\", i)\nprint(\"to stderr\", file=sys.stderr)")),
    C("CODE-09", "A cell that ends with an error",
      "Word: the error (`ZeroDivisionError`) shown where the cell is. Export: an error line saying a code cell "
      "ended with an error. The document is still written.",
      py("1 / 0"), kind="error"),
    C("CODE-10", "A cell with no output",
      "Word: nothing (setup code is left out).",
      py("unused = 42")),
    C("CODE-11", "A plain result",
      "Word: `42` as output text.",
      py("6 * 7")),
    C("CODE-12", "An unknown option",
      "Write down whether `#| colour: red` gives a warning or is ignored silently.",
      py("#| colour: red\nprint(\"unknown option\")"), kind="probe"),
    C("CODE-13", "An invalid show value",
      "Write down what `#| show: everything` does (a warning, or the default).",
      py("#| show: everything\nprint(\"invalid show\")"), kind="probe"),
    C("CODE-14", "A very long output line and many lines",
      "Write down how Word shows a 300-character line (wrapped or cut) and 200 lines (all, or shortened).",
      py("print(\"x\" * 300)\nprint(\"\\n\".join(str(i) for i in range(200)))"), kind="probe"),
    C("CODE-15", "Rich output: HTML that is not a DataFrame",
      "Word: the text `HTML output` as a normal paragraph, with `HTML` in bold; not "
      "`<IPython.core.display.HTML object>` and not the HTML source. (An HTML table becomes a Word table.)",
      py("from IPython.display import HTML\nHTML(\"<p><b>HTML</b> output</p>\")")),
    C("CODE-16", "Options with quotes and colons",
      "The caption is `Ratio: 1:2 \"quoted\"` exactly.",
      py("#| label: fig:quoted\n#| caption: Ratio: 1:2 \"quoted\"\nplt.plot([1, 2])")),
])

# ------------------------------------------------------------------------------------------ cross-references

REFERENCES = Area("REF", "09-cross-references", "Cross-references", """\
`@label` references to sections, figures, tables, equations and listings, and the reference forms.""",
                  front="references:\n- id: ds\n  title: A data sheet\n  company: Acme\n", cases=[
    C("REF-01", "Every kind of label",
      "VS Code: `Section 1`, `Section 1.1`, `Figure 1`, `Table 1`, `(1)` (equations), `Listing 1`. Word: the same text, "
      "as cross-reference fields (Ctrl+click jumps to the target; select all and F9 keeps the text).",
      md("## A sub-section {#sec:sub}\n\n$$y = ax + b$$ {#eq:line}"),
      py("#| label: fig:ref\n#| caption: Referenced figure.\nplt.plot([1, 3, 2])"),
      py("#| label: tbl:ref\n#| caption: Referenced table.\ntable([[\"a\", \"b\"], [1, 2]])"),
      py("#| label: code:ref\n#| caption: Referenced code.\n#| show: code\nx = 1"),
      md("References: @sec:start, @sec:sub, @fig:ref, @tbl:ref, @eq:line, @code:ref.")),
    C("REF-02", "Number-only and page forms",
      "`@fig:ref[number]` gives `1`. `@fig:ref[page]` gives the page number in Word (VS Code shows a placeholder "
      "or the label; write down which).",
      md("Number only: @fig:ref[number]. Page: @fig:ref[page].")),
    C("REF-03", "A reference before its target",
      "`@fig:later` shows the number of the figure further down (`Figure 2`).",
      md("Forward reference: @fig:later."),
      py("#| label: fig:later\n#| caption: Defined after the reference.\nplt.plot([3, 1, 2])")),
    C("REF-04", "A label that does not exist",
      "VS Code: a warning squiggle on `@fig:nothere` and red text in the rendered cell. Export: an error line "
      "naming `fig:nothere`; Word shows the literal `@fig:nothere`.",
      md("Missing: @fig:nothere."), kind="error"),
    C("REF-05", "The same label twice",
      "Write down what happens when two figures have `fig:twice`: a warning, which figure the reference points "
      "to, and whether VS Code and Word agree.",
      py("#| label: fig:twice\n#| caption: First with this label.\nplt.plot([1, 2])"),
      py("#| label: fig:twice\n#| caption: Second with this label.\nplt.plot([2, 1])"),
      md("Duplicate: @fig:twice."), kind="probe"),
    C("REF-06", "References in captions, tables, lists and headings",
      "Every reference below shows its number in VS Code and Word.",
      md("- In a list: @fig:ref\n- Again: @tbl:ref\n\n| Where | Ref |\n|---|---|\n| table | @eq:line |\n\n"
         "## Heading about @fig:ref"),
      py("#| label: fig:capref\n#| caption: A caption that refers to @fig:ref.\nplt.plot([0, 1])")),
    C("REF-07", "Labels with hyphens, underscores and digits",
      "`@fig:gain-2_a` works like any other label.",
      py("#| label: fig:gain-2_a\n#| caption: Unusual label.\nplt.plot([1, 1])"),
      md("Unusual: @fig:gain-2_a.")),
    C("REF-08", "An unknown prefix",
      "`@foo:bar` is not a label kind, so it is read as a citation of the key `foo:bar`: a warning that the "
      "reference is not in the reference list.",
      md("Unknown prefix: @foo:bar."), kind="error"),
    C("REF-09", "Reference text with punctuation",
      "`(@fig:ref)`, `@fig:ref.` and `@fig:ref,` keep the brackets and punctuation outside the reference.",
      md("In brackets (@fig:ref), at the end @fig:ref. With a comma @fig:ref, then text.")),
    C("REF-10", "The automatic reference list",
      "This notebook cites `[@ds]` but has no `::: bibliography`. Word: a heading `References` at the end with "
      "`[1] A data sheet, Acme.` (style may differ). VS Code: the citation shows `[1]`.",
      md("A citation [@ds].")),
])

# --------------------------------------------------------------------------------------------------- citations

CITATIONS = Area("CIT", "10-citations", "Citations and the reference list", """\
References from the front matter, a BibTeX file and a YAML file; citation forms and the list.""",
                 files=("bib", "yaml"), front="""\
references:
- references.bib
- extra.yaml
- id: lna-ds
  title: LNA-200 data sheet
  company: Acme Corp.
  revision: C
  year: 2024
  url: https://example.com/lna200.pdf
- id: uncited
  title: A document nobody cites
  year: 2020
""", cases=[
    C("CIT-01", "A citation and numbering by first use",
      "VS Code and Word: `[1]` for `lna-ds` (cited first), `[2]` for `friis1944`.",
      md("The data sheet [@lna-ds] and Friis [@friis1944].")),
    C("CIT-02", "A group of citations",
      "`[1, 2]` (or `[1], [2]`; write down which). The same numbers as CIT-01.",
      md("Both [@lna-ds; @friis1944].")),
    C("CIT-03", "A citation with a locator",
      "`[2, p. 420]`.",
      md("Page: [@friis1944, p. 420].")),
    C("CIT-04", "An in-text citation",
      "Bare `@friis1944` in text: write down what VS Code and Word show (author and number, or just the number) "
      "and that they agree.",
      md("As @friis1944 showed.")),
    C("CIT-05", "Entries from each source",
      "`[3]` for the YAML entry `report-yaml` and `[4]` for the BibTeX book `pozar`: both files are read.",
      md("YAML [@report-yaml] and BibTeX [@pozar].")),
    C("CIT-06", "An unknown key",
      "VS Code: a squiggle and red text on `[@nokey]`. Export: an error line naming `nokey`; Word shows a marker "
      "for it (write down what).",
      md("Unknown [@nokey]."), kind="error"),
    C("CIT-07", "The reference list where you put it",
      "Word: the list under the heading `References` here, before the appendix; not again at the end. The entries "
      "are in citation order 1 to 4; each type (data sheet, article, book, report) is formatted sensibly; the URL "
      "is shown.",
      md("# References {#sec:refs}\n\n::: bibliography\n:::")),
    C("CIT-08", "An entry that is never cited",
      "Write down whether `uncited` appears in the list (normally not).",
      md("The front matter has an entry `uncited` that no text cites."), kind="probe"),
    C("CIT-09", "LaTeX accents and dashes in BibTeX",
      "The `pozar` entry shows the author with correct letters (`Pozár` from `Poz{\\'a}r`) and pages with an en "
      "dash. No braces or backslashes in the list.",
      md("Look at entry [4] in the list.")),
    C("CIT-10", "Citations after the reference list",
      "A citation in the appendix uses the same numbers: `[1]`.",
      md("::: appendices\n:::\n\n# Appendix text {#sec:app}\n\nCited again [@lna-ds].")),
])

# ------------------------------------------------------------------------------- contents, lists, appendices

STRUCTURE = Area("LIST", "11-lists-and-appendices", "Contents, lists, page breaks and appendices", """\
`::: toc`, `::: figures`, `::: tables`, page breaks and appendices.""", heading=False, files=("pictures",),
                 cases=[
    C("LIST-01", "Contents",
      "VS Code: a live contents list of the headings, with numbers. Word: a table of contents; after Word asks to "
      "update fields (answer Yes), it has page numbers. Entries: `1 Introduction`, `1.1 Details`, `2 Results`, "
      "`Appendix A …`.",
      md("::: toc\n:::")),
    C("LIST-02", "List of figures",
      "VS Code and Word: a list with `Figure 1: The first figure.` and `Figure 2: …`.",
      md("::: figures\n:::")),
    C("LIST-03", "List of tables",
      "VS Code and Word: a list with `Table 1: The first table.`.",
      md("::: tables\n:::")),
    C("LIST-04", "Page break",
      "VS Code: a dashed line. Word: the next heading starts on a new page.",
      md("::: pagebreak\n:::")),
    C("LIST-05", "Headings, figures and tables for the lists",
      "These are the entries the lists above show.",
      md("# Introduction {#sec:intro}\n\nText.\n\n## Details\n\nText."),
      py("#| label: fig:first\n#| caption: The first figure.\npicture(\"small\")"),
      md("# Results {#sec:results}"),
      py("#| label: tbl:first\n#| caption: The first table.\ntable([[\"A\", \"B\"], [1, 2]])"),
      py("#| label: fig:second\n#| caption: The second figure.\npicture(\"wide\")")),
    C("LIST-06", "Appendices",
      "Word: after `::: appendices`, the first-level headings are `Appendix A Raw data` and `Appendix B "
      "Calculations`; the second level is `A.1`. VS Code: the same in the contents list.",
      md("::: appendices\n:::\n\n# Raw data {#sec:raw}\n\n## Files {#sec:files}\n\nText.\n\n"
         "# Calculations {#sec:calc}\n\nText.")),
    C("LIST-07", "Figures and tables in an appendix",
      "Write down how they are numbered (`Figure 3` continuing, or `Figure A.1`) and that VS Code and Word agree.",
      py("#| label: fig:appfig\n#| caption: A figure in the appendix.\npicture(\"tall\", width=150)"),
      kind="probe"),
    C("LIST-08", "References to appendices",
      "`@sec:raw` gives `Appendix A`, `@sec:files` gives `Appendix A.1` (or `Section A.1`; write down which) in "
      "VS Code and Word.",
      md("See @sec:raw, @sec:files and @sec:calc; the figure is @fig:appfig.")),
    C("LIST-09", "[TOC] as a contents marker",
      "Write down whether `[TOC]` gives contents in VS Code and in Word.",
      md("[TOC]"), kind="probe"),
    C("LIST-10", "List of listings",
      "Write down whether `::: listings` gives a list of the code listings in Word.",
      md("::: listings\n:::"),
      py("#| label: code:one\n#| caption: A listing.\n#| show: code\nx = 1"), kind="probe"),
    C("LIST-11", "Contents options",
      "`::: toc {levels=1 title=\"Indhold\"}`: contents of the first level only, under the heading `Indhold`. "
      "`::: figures {title=\"\"}`: a list of figures with no heading.",
      md("::: toc {levels=1 title=\"Indhold\"}\n:::\n\n::: figures {title=\"\"}\n:::")),
])

# ------------------------------------------------------------------------------------------------- error cases

ERRORS = Area("ERR", "12-errors", "Broken reports and mistakes", """\
Each case is a separate report folder in `12-errors/`, because each breaks the whole report. Export each with
`python -m nbreport export <folder>/report.ipynb` and compare the messages with the expected ones. Good messages
say what is wrong, where, and what to do.""", setup=False, cases=[
    C("ERR-01", "No front matter", "Export works. The fields of the template are empty, with an error for each "
      "required field (title, docno) and a warning for each optional one. The document is written.",
      kind="error", how="Export `12-errors/ERR-01/report.ipynb`."),
    C("ERR-02", "Broken YAML in the front matter", "A clear message saying the front matter is not valid YAML, "
      "with the line. No traceback (unless `NBREPORT_DEBUG=1`).",
      kind="error", how="Export `12-errors/ERR-02/report.ipynb`."),
    C("ERR-03", "Empty required title", "An error line saying the required field `title` is empty; the document "
      "is still written; the command exits with 0.", kind="error", how="Export `12-errors/ERR-03/report.ipynb`."),
    C("ERR-04", "A notebook that was never run", "Write down what the export does with code cells that have no "
      "outputs (figures and tables missing): a warning per cell, one warning, or nothing. References to their "
      "labels give errors.", kind="probe", how="Export `12-errors/ERR-04/report.ipynb` without running it."),
    C("ERR-05", "An empty notebook", "Write down what happens: an empty document, a message, or an error.",
      kind="probe", how="Export `12-errors/ERR-05/report.ipynb` (no cells)."),
    C("ERR-06", "An unclosed ::: toc", "A warning that `::: toc` should be closed with `:::`; all the text after "
      "it is still in Word.", kind="error", how="Export `12-errors/ERR-06/report.ipynb`."),
    C("ERR-07", "A template that does not exist", "The export fails with `nbreport: ...` naming `no-such-profile` "
      "and listing the profiles there are. Exit code 1 (`echo %ERRORLEVEL%` in cmd, `$LASTEXITCODE` in "
      "PowerShell).", kind="error", how="Export `12-errors/ERR-07/report.ipynb` (front matter `template: "
      "no-such-profile`)."),
    C("ERR-08", "The Word file is open", "Open `report.docx` from an earlier export in Word, then export again. "
      "A clear message that the file is in use (not a traceback).", kind="error",
      how="Export any report twice with the document open in Word in between."),
    C("ERR-09", "A notebook name with spaces and Danish letters", "Export works; the document is called "
      "`Måling 1.docx`.", how="Export `\"12-errors/ERR-09/Måling 1.ipynb\"`."),
    C("ERR-10", "Not a notebook", "A clear message that the file is not a notebook.", kind="error",
      how="Export `12-errors/ERR-10/report.ipynb` (it holds plain text)."),
    C("ERR-11", "Exported from another folder", "Pictures and data are found although the current folder is "
      "different (paths are relative to the notebook).", how="`cd` to the test-suite folder and export "
      "`03-pictures/report.ipynb` from there."),
    C("ERR-12", "A label in a Markdown cell that is not valid", "Write down what `{#fig:with space}` and "
      "`{#Fig:upper}` do: a warning, ignored, or a figure without a number.", kind="probe",
      how="Export `12-errors/ERR-12/report.ipynb`."),
])

# --------------------------------------------------------------------------------------------- Word templates

TEMPLATES = Area("TPL", "", "Word templates", """\
The Word documents in `templates/` test the template command. For each: run the command, read its summary, then
export `templates/check/report.ipynb` with the new profile and look at the result. The command never changes the
Word document you give it. Profiles are saved in `%APPDATA%\\PyReport\\templates`; delete the test profiles
(`t01.json` and the `t01` folder …) when done.""", setup=False, cases=[
    C("TPL-01", "Basic placeholders", "The summary lists the fields title, docno, revision, author, date, the body "
      "and the revision table. A check document opens or is written. Exported check report: every field filled, "
      "the report text where `{{body}}` was, three revision rows.",
      how="`python -m nbreport template templates/T01-basic.docx --name t01`, then `python -m nbreport export "
      "templates/check/report.ipynb --profile t01`."),
    C("TPL-02", "Placeholders split by formatting, spaces and case, in header, footer and table cells",
      "All are recognised: `{{ti` + `tle}}` with half in bold, `{{ DocNo }}`, `{{Revision}}`, the header "
      "`{{docno}}`, the footer `{{date}}` and `{{project}}` in a table cell. No `{{` is left in the exported "
      "check report.",
      how="`python -m nbreport template templates/T02-split.docx --name t02`; export the check report with "
      "`--profile t02`."),
    C("TPL-03", "Custom document properties and DOCPROPERTY fields",
      "The summary maps `ProjectNumber` → `project_number`, `Document Number` → `docno`, `Classification` → "
      "`classification`. Exported check report: *File ▸ Info ▸ Properties ▸ Advanced ▸ Custom* has the values "
      "from the front matter, and the footer shows the classification.",
      how="`python -m nbreport template templates/T03-properties.docx --name t03`; export with `--profile t03`."),
    C("TPL-04", "Contents and lists as placeholders",
      "The summary lists the contents, list of figures and list of tables. `Contents` stays as text before the "
      "contents. Exported: a contents list and both lists, filled; page break kept.",
      how="`python -m nbreport template templates/T04-lists.docx --name t04`; export with `--profile t04`."),
    C("TPL-05", "No {{body}}: example text is removed",
      "The summary says the example text from the first Heading 1 was removed (paragraph count). Exported: the "
      "report starts where the example text was; nothing of the example text remains.",
      how="`python -m nbreport template templates/T05-nobody.docx --name t05`; export with `--profile t05`."),
    C("TPL-06", "No {{body}} and no heading",
      "Write down where the report text goes (at the end, presumably) and what the summary says.", kind="probe",
      how="`python -m nbreport template templates/T06-plain.docx --name t06`; export with `--profile t06`."),
    C("TPL-07", "A contents field already in the template",
      "The exported check report's own contents list is filled with the headings.",
      how="`python -m nbreport template templates/T07-toc-field.docx --name t07`; export with `--profile t07`."),
    C("TPL-08", "A placeholder that is not a known field",
      "`{{customer}}` and `{{Prepared_by}}` become fields `customer` and `author`. Exported check report: "
      "the customer is filled from the front matter. Delete `customer:` from the front matter and export again: "
      "a warning that the field is empty, and the place is cleared.",
      how="`python -m nbreport template templates/T08-unknown.docx --name t08`; export with `--profile t08`."),
    C("TPL-09", "Numbered headings", "Exported check report: headings numbered with the template's multilevel "
      "list (1, 1.1, 1.1.1), the appendix headings `Appendix A`.",
      how="In Word, open `T01-basic.docx`, give Heading 1–3 a multilevel list (*Home ▸ Multilevel list*), save as "
      "`T09-numbered.docx`, then run the template command with `--name t09` and export with `--profile t09`."),
    C("TPL-10", "A .dotx template", "The template command accepts it; the export works the same as for T01.",
      how="In Word, save `T01-basic.docx` as *Word Template (.dotx)* and run the template command on it with "
      "`--name t10`."),
    C("TPL-11", "Default profile and --list", "`--list` shows all test profiles and marks the default. A report "
      "without `template:` and without `--profile` uses the default.",
      how="`python -m nbreport template templates/T01-basic.docx --name t01 --default`, then `python -m nbreport "
      "template --list`, then export `templates/check/report.ipynb` without `--profile`."),
    C("TPL-12", "Several profiles and no default", "The export fails and lists the profiles, saying how to choose "
      "one (`template:` or `--profile`).", kind="error",
      how="Remove `default-profile.txt` from the profiles folder and export without `--profile`."),
    C("TPL-13", "Running the command again for the same name", "Write down whether it replaces the profile, asks, "
      "or refuses; and whether profile edits you made by hand are lost.", kind="probe",
      how="Edit `t01.json` by hand (any style name), run the T01 command again."),
    C("TPL-14", "A style the template doesn't have", "Export: an info or warning line that the style was "
      "created (or is missing); the document is still written.", kind="error",
      how="In `t01.json` set `styles.caption` to `No such style`; export with `--profile t01`."),
    C("TPL-15", "Other caption words", "Word: captions and references read `Fig. 1`. VS Code still shows `Figure "
      "1` (a known difference).", how="In `t01.json` set `numbering.fig` to `Fig. {n}`; export the check report."),
    C("TPL-16", "A placeholder in a text box or shape", "Write down whether `{{title}}` in a text box is filled.",
      kind="probe", how="In Word, add a text box with `{{title}}` to `T01-basic.docx`, save as `T16-textbox.docx`, "
      "run the template command with `--name t16` and export."),
    C("TPL-17", "A content control made in Word", "A content control with the tag `title` (Developer tab ▸ Plain "
      "text content control ▸ Properties ▸ Tag) is filled like a placeholder.", kind="probe",
      how="Make it in Word in a copy of T06, save as `T17-control.docx`, run the template command and export."),
    C("TPL-18", "Your own company template", "Write down everything that is not filled, placed or styled as you "
      "expect. This is the most important template test.",
      how="Put `{{title}}`, `{{docno}}`, `{{body}}` … into a copy of your real company template and run the "
      "command."),
    C("TPL-19", "A file that is not a Word document", "A clear message, no traceback.", kind="error",
      how="`python -m nbreport template templates/check/report.ipynb`."),
])

# ------------------------------------------------------------------------------------------------ command line

CLI = Area("CLI", "", "Commands", """\
Run the commands in a terminal (cmd or PowerShell) with the Python that has nbreport. Every user error should give
one line `nbreport: <what is wrong>` and exit code 1; `set NBREPORT_DEBUG=1` shows the traceback instead.""",
           setup=False, cases=[
    C("CLI-01", "Help", "The help lists every command with a one-line description; `export --help` lists its "
      "options.", how="`python -m nbreport --help` and `python -m nbreport export --help`."),
    C("CLI-02", "A new report", "A folder with `report.ipynb`, `images/`, `data/example.xlsx` and `.vscode/`. "
      "Opened in VS Code, *Run All* works and the export gives a Word document.",
      how="`python -m nbreport new C:\\temp\\nbr-new --title \"My test\"`."),
    C("CLI-03", "A new report in a folder that is not empty", "`nbreport: … exists and is not empty`; nothing is "
      "overwritten.", kind="error", how="Run CLI-02's command again."),
    C("CLI-04", "The feature tour", "The tour folder; *Run All* runs without errors; the export gives a Word "
      "document with every feature.", how="`python -m nbreport tour C:\\temp\\nbr-tour`."),
    C("CLI-05", "Export to PDF", "A `.pdf` next to the `.docx`, with the contents page numbers filled in. Word "
      "must be installed.", how="`python -m nbreport export 03-pictures/report.ipynb --pdf`."),
    C("CLI-06", "Export a file that does not exist", "`nbreport: …` naming the file; exit code 1.", kind="error",
      how="`python -m nbreport export nothere.ipynb`."),
    C("CLI-07", "The reference list", "The list as text; with `--json` as JSON with `items` and any problems.",
      how="`python -m nbreport references 10-citations/report.ipynb` and the same with `--json`."),
    C("CLI-08", "Paste a picture", "With a picture on the clipboard: `images/pasted.png` is written. With text on "
      "the clipboard: a clear message.", how="`python -m nbreport paste 03-pictures pasted`, with and without a "
      "picture copied."),
    C("CLI-09", "Add data files", "A file dialog; the chosen files are copied to `data/`. Cancel: nothing happens, "
      "no error.", how="`python -m nbreport add-data 05-tables`."),
    C("CLI-10", "Annotate and sketch", "The drawing window opens. Save: the picture is updated, the original kept "
      "as `.orig.png`. `sketch` makes a new blank drawing.", how="`python -m nbreport annotate "
      "03-pictures/images/small.png`, `python -m nbreport sketch 03-pictures/images/sketch.png`."),
    C("CLI-11", "Annotate a file that does not exist", "A clear message.", kind="error",
      how="`python -m nbreport annotate nothere.png`."),
    C("CLI-12", "Extract pasted pictures", "The attachment of PIC-11 is written to `03-pictures/images/` and the "
      "cell links to the file; the notebook still exports the picture. Running it again changes nothing.",
      how="Close the notebook in VS Code, run `python -m nbreport extract 03-pictures/report.ipynb`, open it."),
    C("CLI-13", "Pack and unpack", "`03-pictures.nbz` is written; unpacking it into a new folder gives a report "
      "that exports the same. Unpacking over an existing folder: a clear message.",
      how="`python -m nbreport pack 03-pictures`, `python -m nbreport unpack 03-pictures.nbz --dest "
      "C:\\temp\\unpacked`, then the unpack again."),
    C("CLI-14", "Rewrite the VS Code files", "`.vscode/tasks.json` and `settings.json` are written with this "
      "Python's path.", how="`python -m nbreport vscode 05-tables`."),
    C("CLI-15", "Install the extension", "`code --install-extension` runs and reports success; after reloading "
      "VS Code the extension is listed.", how="`python -m nbreport install-extension`."),
    C("CLI-16", "restore-js", "Every `*.js.txt` in the folder becomes `*.js`.",
      how="`python -m nbreport restore-js <the kit's vscode-extension folder>` (on a copy)."),
    C("CLI-17", "The traceback for debugging", "The full traceback instead of the one line.",
      how="`set NBREPORT_DEBUG=1` (PowerShell: `$env:NBREPORT_DEBUG=1`), then CLI-06's command."),
    C("CLI-18", "export_report() in a cell", "The cell shows links to the written files and the export's messages.",
      how="In any test notebook, add a cell `from nbreport import export_report; export_report()` and run it."),
    C("CLI-19", "The VS Code tasks", "Each task in *Terminal ▸ Run Task* works: *Paste picture from clipboard*, "
      "*Add data files*, *Annotate picture* (with a picture open), *New sketch*, *Export report (Word)*, *Export "
      "report (Word and PDF)*, *Pasted pictures to files*, *Pack report into one file*. *Ctrl+Shift+B* exports.",
      how="In a report folder opened in VS Code."),
    C("CLI-20", "The test suite into a folder that is not empty", "`nbreport: … exists and is not empty`.",
      kind="error", how="Run `python -m nbreport testsuite` with the same folder again."),
    C("CLI-21", "Export all test notebooks at once", "One line per notebook and every export message in "
      "`export-log.txt`.", how="`python -m nbreport testsuite <folder> --export-all` after running the notebooks."),
])

# ----------------------------------------------------------------------------------------------------- VS Code

VSCODE = Area("VSC", "", "The VS Code extension", """\
Open a test folder in VS Code (*File ▸ Open Folder*), trust it, open `report.ipynb` and *Run All*. The
extension's numbers should always match the Word export.""", setup=False, cases=[
    C("VSC-01", "Live numbers", "References in Markdown cells show `Figure 1`, `Table 1` …; captions under outputs "
      "show `Figure 1: …`.", how="Open `09-cross-references/report.ipynb` and *Run All*."),
    C("VSC-02", "Numbers follow changes", "Moving a figure cell above another changes both numbers, and every "
      "reference, within a second. Undo restores them.", how="In `04-plots`, move FIG-04's cell above FIG-01."),
    C("VSC-03", "Numbers while typing", "Typing a new `@fig:sine` shows its number as soon as the cell is "
      "rendered; typing a new label in a cell's option lines numbers it.", how="In `04-plots`, edit a Markdown "
      "cell and a cell's `#| label:` line."),
    C("VSC-04", "Completion", "Typing `@` in a Markdown cell offers every label with its number and caption, and "
      "every citation key with its title.", how="In `10-citations`, type `@` in a Markdown cell."),
    C("VSC-05", "Warnings", "`@fig:nothere` and `[@nokey]` are underlined; the *Problems* panel lists them with "
      "source `nbreport`. Fixing the text removes them.", how="Open `09-cross-references` and `10-citations`."),
    C("VSC-06", "The cell status bar", "Below a labelled cell: `Figure 1 · fig:sine`; hovering shows the caption.",
      how="In `04-plots`."),
    C("VSC-07", "Citations and the list", "`[1]` … in the text, the reference list at `::: bibliography` with the "
      "same numbers as Word.", how="Open `10-citations`."),
    C("VSC-08", "Reference list changes", "Changing the title of an entry in the front matter updates the list in "
      "about a second, before saving. Changing `references.bib` and saving updates it too.",
      how="In `10-citations`, edit the raw cell, then edit `references.bib`."),
    C("VSC-09", "Live contents and lists", "The contents, figure and table lists show the entries; adding a "
      "heading adds it to the contents.", how="Open `11-lists-and-appendices`; add a heading."),
    C("VSC-10", "Appendices live", "Appendix headings and their references match Word (LIST-06, LIST-08).",
      how="Open `11-lists-and-appendices`."),
    C("VSC-11", "Without the extension", "Disable the extension: captions show the fallback `Figure (fig:sine):`, "
      "references the raw `@fig:sine`. Nothing breaks.", how="*Extensions ▸ nbreport ▸ Disable*, reload."),
    C("VSC-12", "An untrusted folder", "Opened in Restricted Mode: raw `@fig:x` text, no errors. Trusting the "
      "folder makes the numbers appear.", how="Open a copy of a test folder and choose *Don't Trust*."),
    C("VSC-13", "The wrong Python", "Set `nbreport.python` to a path that doesn't exist: write down the message "
      "and what still works (numbering should; the reference list can't be read).", kind="probe",
      how="*Settings ▸ nbreport.python*."),
    C("VSC-14", "A large notebook", "Write down whether typing becomes slow in a large report (copy the tour's "
      "cells three times).", kind="probe", how="Make a big notebook from the tour."),
    C("VSC-15", "VS Code and Word agree", "Every number, caption and reference-list entry in VS Code equals the "
      "Word document.", how="For each test notebook, compare the notebook with its exported document."),
    C("VSC-16", "Page breaks", "`::: pagebreak` shows a dashed line.", how="Open `11-lists-and-appendices`."),
])

AREAS: List[Area] = [FRONT_MATTER, MARKDOWN, PICTURES, PLOTS, TABLES, MEASUREMENTS, EQUATIONS, CODE, REFERENCES,
                     CITATIONS, STRUCTURE, ERRORS, TEMPLATES, CLI, VSCODE]
