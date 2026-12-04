"""The feature tour: ``python -m nbreport tour <folder>``.

A report folder whose notebook uses every feature once and explains it in the
text next to it: front matter and template fields, contents and lists of
figures and tables, pictures, plots, picture grids, tables, Excel ranges,
measurement tables, equations, cross-references, citations and the reference
list, appendices and the export.  It runs as it is (the pictures and data are
created with it), so *Run All* and then export it to see the Word result.
"""

from __future__ import annotations

import json
import os
from typing import List, Optional

from .template import _cell


FRONT = """---
title: "Feature tour: LNA-200 acceptance test"
subtitle: Everything nbreport can do, in one report
docno: TR-0042
revision: B
author: A. Author
approver: B. Approver
date: 2026-01-31
project: LNA-200
customer: Example Corp.
{template}revisions:
- {{rev: A, date: 2025-12-01, text: First issue, author: A. Author}}
- {{rev: B, date: 2026-01-31, text: Limits from data sheet rev. C, author: A. Author}}
references:
- references.bib
- id: lna200-ds
  title: LNA-200 low-noise amplifier data sheet
  company: Acme Corp.
  revision: C
  year: 2024
  url: https://example.com/lna200.pdf
- id: tp-lna200
  title: LNA-200 test procedure
  organization: Example Corp.
  number: TP-0017
  revision: D
  year: 2025
  note: Internal document
---"""

BIB = """@manual{iec61000-4-2,
  title        = {Electromagnetic compatibility (EMC) - Part 4-2: Testing and measurement techniques -
                  Electrostatic discharge immunity test},
  organization = {IEC},
  number       = {IEC 61000-4-2},
  edition      = {2},
  year         = {2008}
}

@article{friis1944,
  author  = {Friis, H. T.},
  title   = {Noise figures of radio receivers},
  journal = {Proceedings of the IRE},
  volume  = {32},
  number  = {7},
  pages   = {419--422},
  year    = {1944}
}
"""


def tour_notebook_json(template: Optional[str] = None) -> str:
    """The feature tour notebook as JSON text: front matter (with *template* if given), the lists, and one section
    per feature, each explaining in its text how the feature is written. new_tour() writes it with the pictures
    and data it uses.
    """
    md = lambda text: _cell("markdown", text)   # noqa: E731
    code = lambda text: _cell("code", text)     # noqa: E731
    front = FRONT.format(template=("template: %s\n" % json.dumps(template)) if template else
                         "# template: company        (the template profile; see Templates below)\n")
    cells: List[dict] = [
        _cell("raw", front),

        md("::: toc\n:::\n\n::: figures\n:::\n\n::: tables\n:::\n\n::: pagebreak\n:::"),

        md("# How to read this tour {#sec:howto}\n\n"
           "This notebook is a complete report that uses **every** nbreport feature once. Each section explains "
           "the feature it uses. Look at a Markdown cell's source (double-click it) and the `#|` lines of the code "
           "cells to see how it is done. Then **Run All** and export it (@sec:export) to see the same report in Word.\n\n"
           "**The raw cell at the very top** is the *front matter*. It holds the document properties (`title`, `docno`, "
           "`revision`, `author`, `approver`, `date`, the `revisions` table), your own fields (`project`, "
           "`customer`: anything the Word template has a place for, @sec:templates) and the reference list "
           "(@sec:references).\n\n"
           "**The three lists above** come from these blocks:\n\n"
           "```markdown\n::: toc\n:::\n\n::: figures\n:::\n\n::: tables\n:::\n```\n\n"
           "They are the contents, the list of figures and the list of tables. They are shown live here and become "
           "real Word fields in the export, with page numbers once Word updates them. Options: "
           "`::: toc {levels=2}`, and `{title=\"Innhold\"}` for another title or `{title=\"\"}` for none. "
           "`::: pagebreak` / `:::` starts a new page in Word."),

        code("#| export: false\n"
             "# Imports: '#| export: false' keeps this cell out of the report.\n"
             "import pandas as pd\n"
             "import matplotlib.pyplot as plt\n"
             "from nbreport import (add_data, annotate, export_report, figure_grid, measurement_table, picture,\n"
             "                      read_range, sheet, table)"),

        md("# Introduction {#sec:intro}\n\n"
           "The LNA-200 is tested against the limits of its data sheet [@lna200-ds], following the test procedure "
           "[@tp-lna200, sec. 4]. The ESD test is done to @iec61000-4-2. The noise figure of the chain is explained "
           "by [@friis1944; @lna200-ds, p. 3].\n\n"
           "## Writing text {#sec:text}\n\n"
           "Markdown cells are the report's text: **bold**, *italic*, `code`, ==highlighted== (`==text==`), "
           "[links](https://example.com), lists, quotes and inline math such as $P = U I$.\n\n"
           "- a bullet list\n- with two items\n\n"
           "1. a numbered list\n2. with two items\n\n"
           "> A quote, for remarks or notes.\n\n"
           "Headings get labels with `{#sec:name}`: `# Results {#sec:results}`. Then `@sec:results` refers to "
           "the heading and shows @sec:results here, and a real cross-reference in Word."),

        md("# Test setup {#sec:setup}\n\n"
           "## Pictures {#sec:pictures}\n\n"
           "`picture(\"setup\")` shows `images/setup.png`. The first time you run it with a name that does not "
           "exist yet, it saves the picture on the **clipboard** under that name: take a screenshot "
           "(Win+Shift+S) or copy a photo, then run the cell. `annotate(\"setup\")` opens an editor for arrows, "
           "boxes, text and blur, and keeps the original. `add_data()` copies measurement files into `data/`.\n\n"
           "The `#| label:` and `#| caption:` lines number the output: the caption appears under the picture, "
           "here and in Word, and `@fig:setup` shows @fig:setup."),
        code("#| label: fig:setup\n#| caption: The test setup: signal generator, LNA-200 on its test board, spectrum analyser.\n"
             "picture(\"setup\")"),
        md("A picture can also go straight into a Markdown cell, alone in its paragraph. The alt text is the "
           "caption and `{#fig:… width=50%}` sets the label and size:\n\n"
           "![The test board, top side.](images/board-top.png){#fig:board-top width=45%}\n\n"
           "That is @fig:board-top. Write `@fig:board-top[number]` for the bare number (@fig:board-top[number]) "
           "and `@fig:board-top[page]` for its page in Word (@fig:board-top[page])."),

        md("## Instruments and conditions {#sec:instruments}\n\n"
           "A Markdown table becomes a numbered table when a `Table:` paragraph is right before (or after) it, "
           "with an empty line in between. That gives @tbl:instruments.\n\n"
           "Table: Instruments used. {#tbl:instruments}\n\n"
           "| Instrument | Model | Serial | Calibrated until |\n"
           "|---|---|---|---|\n"
           "| Signal generator | SG-12 | 10443 | 2027-03 |\n"
           "| Spectrum analyser | SA-7 | 2291 | 2027-01 |\n"
           "| Power supply | PS-3 | 877 | 2026-11 |\n\n"
           "`table()` makes a table from Python: a list of rows (the first row is the header), a dict of columns "
           "or a DataFrame. That gives @tbl:conditions. Table captions go **above** the table."),
        code("#| label: tbl:conditions\n#| caption: Test conditions.\n"
             "table([[\"Condition\", \"Value\", \"Unit\"],\n"
             "       [\"Supply voltage\", 5.0, \"V\"],\n"
             "       [\"Supply current (max)\", 45, \"mA\"],\n"
             "       [\"Ambient temperature\", 23, \"°C\"]])"),

        md("# Results {#sec:results}\n\n"
           "## Data from Excel {#sec:excel}\n\n"
           "The limits are kept in `data/example.xlsx` as a **named range** `Limits` (Excel: Formulas ▸ Name "
           "Manager). `sheet()` shows a range as it is formatted in Excel (@tbl:limits). It takes a named range, "
           "an Excel table, `\"Sheet!A1:D4\"` or a sheet name. `read_range()` reads the same into a DataFrame."),
        code("#| label: tbl:limits\n#| caption: Limits from the data sheet (the named range Limits).\n"
             "sheet(\"data/example.xlsx\", \"Limits\")"),
        code("# No label, no caption: nothing is shown in the report for a cell without output.\n"
             "sweep = read_range(\"data/example.xlsx\", \"Sweep\")        # the Excel table \"Sweep\"\n"
             "limits = read_range(\"data/example.xlsx\", \"Limits\", index_col=\"Parameter\")"),

        md("## Plots {#sec:plots}\n\n"
           "Matplotlib plots are numbered like pictures (@fig:gain). End the cell with `;` (or `plt.show()`) so the "
           "figure is shown once."),
        code("#| label: fig:gain\n#| caption: Measured gain versus frequency, with the lower limit.\n"
             "fig, ax = plt.subplots(figsize=(6, 3))\n"
             "ax.plot(sweep[\"Frequency (GHz)\"], sweep[\"Gain (dB)\"], marker=\"o\", label=\"Measured\")\n"
             "ax.axhline(limits.loc[\"Gain\", \"Min\"], color=\"red\", linestyle=\"--\", label=\"Min\")\n"
             "ax.set_xlabel(\"Frequency (GHz)\"); ax.set_ylabel(\"Gain (dB)\"); ax.grid(True); ax.legend();"),

        md("## Several pictures in one figure {#sec:grid}\n\n"
           "`figure_grid()` puts pictures and plots side by side as **one** numbered figure with (a), (b), (c) "
           "sub-captions: @fig:overview. Refer to a part with a letter, `@fig:overview.a` (@fig:overview.a), or "
           "with the label you gave it, `@fig:rl` (@fig:rl). Pass the matplotlib figures themselves, don't call "
           "`plt.show()`: the grid takes them over."),
        code("#| label: fig:overview\n#| caption: The test board and the measured gain and return loss.\n"
             "fig_gain, ax = plt.subplots(figsize=(4, 3))\n"
             "ax.plot(sweep[\"Frequency (GHz)\"], sweep[\"Gain (dB)\"], marker=\"o\"); ax.set_xlabel(\"GHz\"); ax.grid(True)\n"
             "fig_rl, ax = plt.subplots(figsize=(4, 3))\n"
             "ax.plot(sweep[\"Frequency (GHz)\"], sweep[\"Return loss (dB)\"], marker=\"o\", color=\"C1\")\n"
             "ax.set_xlabel(\"GHz\"); ax.grid(True)\n"
             "figure_grid((\"board-bottom\", \"Test board, bottom side\"),   # a picture from images/\n"
             "            (fig_gain, \"Gain\"),                           # a matplotlib figure\n"
             "            (fig_rl, \"Return loss\", \"fig:rl\"),            # with its own label\n"
             "            cols=3)"),

        md("## Tables from DataFrames {#sec:tables}\n\n"
           "`table(df)` writes a DataFrame as a real Word table. `fmt=` sets the number format per column "
           "(@tbl:sweep)."),
        code("#| label: tbl:sweep\n#| caption: The measured sweep.\n"
             "table(sweep, fmt={\"Gain (dB)\": \"{:.1f}\", \"Return loss (dB)\": \"{:.1f}\"})"),

        md("## Measurement results {#sec:measurement}\n\n"
           "`measurement_table()` compares measured values with limits. It writes PASS/FAIL per row (shaded in "
           "Word) and a summary, with the sign-off fields under the table (@tbl:results). The columns are found "
           "by their names: Parameter, Unit, Min, Max, Measured."),
        code("#| label: tbl:results\n#| caption: Measured values against the limits.\n"
             "results = pd.DataFrame({\n"
             "    \"Parameter\": [\"Gain\", \"Noise figure\", \"Return loss\"],\n"
             "    \"Unit\": [\"dB\", \"dB\", \"dB\"],\n"
             "    \"Min\": [limits.loc[\"Gain\", \"Min\"], None, None],\n"
             "    \"Max\": [limits.loc[\"Gain\", \"Max\"], limits.loc[\"Noise figure\", \"Max\"], limits.loc[\"Return loss\", \"Max\"]],\n"
             "    \"Measured\": [sweep[\"Gain (dB)\"].min(), 2.4, sweep[\"Return loss (dB)\"].max()],\n"
             "})\n"
             "measurement_table(results, tested_by=\"A. Author\", equipment=\"SG-12, SA-7\")"),

        md("## Equations and code {#sec:equations}\n\n"
           "A display equation with a label is numbered (@eq:friis) and becomes a Word equation:\n\n"
           "$$ F = F_1 + \\frac{F_2 - 1}{G_1} + \\frac{F_3 - 1}{G_1 G_2} $$ {#eq:friis}\n\n"
           "Code can be part of the report too. `#| show: code` shows only the code, `#| show: code+output` shows "
           "the code and its output, and a `code:` label numbers it as a listing (@code:nf)."),
        code("#| label: code:nf\n#| caption: Cascaded noise figure (Friis).\n#| show: code+output\n"
             "import math\n"
             "F = [10 ** (nf / 10) for nf in (2.4, 8.0)]       # noise factors of the LNA and the analyser\n"
             "G1 = 10 ** (sweep[\"Gain (dB)\"].min() / 10)\n"
             "print(\"System noise figure: %.2f dB\" % (10 * math.log10(F[0] + (F[1] - 1) / G1)))"),

        md("# References to other documents {#sec:references}\n\n"
           "Cite documents with `[@key]`. They are numbered [1], [2] … in the order they are first cited. "
           "Forms used in the introduction:\n\n"
           "| Write | Shows |\n|---|---|\n"
           "| `[@lna200-ds]` | [@lna200-ds] |\n"
           "| `[@tp-lna200, sec. 4]` | [@tp-lna200, sec. 4] |\n"
           "| `[@friis1944; @lna200-ds, p. 3]` | [@friis1944; @lna200-ds, p. 3] |\n"
           "| `@iec61000-4-2` | @iec61000-4-2 |\n\n"
           "The documents are listed under `references:` in the front matter. That list can hold entries "
           "(id, title, company or organization, number, revision, edition, year, url, note) and file names: "
           "here `references.bib`, a BibTeX file (from Zotero, JabRef, Mendeley …), holds two of them. A "
           "`references.yaml` or `references.bib` next to the notebook is found without naming it. In VS Code, "
           "typing `@` offers the ids, and an unknown id is shown in red.\n\n"
           "The list itself is printed where `::: bibliography` stands: see the References chapter at the end. "
           "If you leave it out, it is added at the end."),

        md("# Templates and document properties {#sec:templates}\n\n"
           "The export fills your company's Word template. Make a template profile from any Word document:\n\n"
           "1. type `{{title}}`, `{{docno}}`, `{{revision}}`, `{{date}}`, `{{project}}` … where the values go "
           "(cover page, headers, footers, tables), and `{{body}}` where the report text goes;\n"
           "2. a table row with `{{rev}} {{date}} {{text}}` becomes the revision history;\n"
           "3. `{{toc}}`, `{{list_of_figures}}`, `{{list_of_tables}}` alone in a paragraph put those lists into the "
           "template itself;\n"
           "4. custom document properties (File ▸ Info ▸ Properties ▸ Advanced ▸ Custom) and `DOCPROPERTY` "
           "fields are filled too: the property `ProjectNumber` from `project_number:` in the front matter;\n"
           "5. run the command in the cell below once. It prints what it found and writes a check document.\n\n"
           "Then put `template: company` in the front matter. Every key of the front matter can fill a template "
           "field: this report's `project` and `customer` are examples."),
        code("#| export: false\n"
             "# Make a template profile from a Word document (run once; remove the # first):\n"
             "# !python -m nbreport template \"C:\\Templates\\Company report.docx\" --name company --default\n"
             "# !python -m nbreport template --list"),

        md("# Export {#sec:export}\n\n"
           "Save the notebook (Ctrl+S), then run the cell below. Alternatively, press Ctrl+Shift+B in VS Code "
           "(the *Export report* task). `report.docx` is written next to the notebook, and "
           "`export_report(pdf=True)` also makes the PDF through Word. The export log lists empty properties, "
           "unknown references and anything it could not do."),
        code("#| export: false\n"
             "# export_report()            # remove the # to export (save the notebook first)"),

        md("# Conclusion {#sec:conclusion}\n\n"
           "==The LNA-200 meets all limits== (@tbl:results). The raw data is in @sec:raw, and a summary of the "
           "Markdown syntax is in @sec:cheatsheet."),

        md("# References\n\n::: bibliography\n:::"),

        md("::: appendices\n:::\n\n"
           "# Raw data {#sec:raw}\n\n"
           "Everything after `::: appendices` (and its closing `:::`) is an appendix. Level-1 headings are "
           "Appendix A, B …, sub-headings A.1, A.2 …, and `@sec:raw` shows @sec:raw. Figures and tables keep "
           "counting (@tbl:raw)."),
        code("#| label: tbl:raw\n#| caption: Raw sweep data as read from Excel.\ntable(sweep)"),

        md("# Syntax summary {#sec:cheatsheet}\n\n"
           "Table: The syntax used in this report. {#tbl:cheatsheet}\n\n"
           "| Write | For |\n|---|---|\n"
           "| `# Title {#sec:x}` | a heading with a label |\n"
           "| `@sec:x`, `@fig:x`, `@tbl:x`, `@eq:x`, `@code:x` | a cross-reference |\n"
           "| `@fig:x[number]`, `@fig:x[page]` | the bare number, the page |\n"
           "| `![Caption.](images/a.png){#fig:x width=50%}` | a picture in a Markdown cell |\n"
           "| `Table: Caption. {#tbl:x}` next to a table | a numbered Markdown table |\n"
           "| `$$ … $$ {#eq:x}` | a numbered equation |\n"
           "| `==text==` | highlighted text |\n"
           "| `[@key]`, `[@a; @b, p. 4]`, `@key` | citations |\n"
           "| `::: bibliography` / `:::` | the reference list |\n"
           "| `::: toc`, `::: figures`, `::: tables` / `:::` | contents, lists of figures and tables |\n"
           "| `::: appendices` / `:::` | the start of the appendices |\n"
           "| `::: pagebreak` / `:::` | a page break |\n"
           "| `#\\| label:`, `#\\| caption:`, `#\\| show:`, `#\\| export: false` | options of a code cell |"),
    ]
    nb = {"cells": cells, "metadata": {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
                                       "language_info": {"name": "python"}},
          "nbformat": 4, "nbformat_minor": 5}
    return json.dumps(nb, indent=1, ensure_ascii=False) + "\n"


def _draw_pictures(images: str) -> None:
    """Sample pictures (a test setup and a board) so the tour runs without a screenshot."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import FancyArrowPatch, FancyBboxPatch, Rectangle

    fig, ax = plt.subplots(figsize=(7, 2.4), dpi=110)
    ax.set_xlim(0, 10)
    ax.set_ylim(0, 3)
    ax.axis("off")
    for x, label, color in ((0.3, "Signal\ngenerator\nSG-12", "#dbe8f6"), (3.9, "LNA-200\n(test board)", "#fde9c8"),
                            (7.5, "Spectrum\nanalyser\nSA-7", "#dbe8f6")):
        ax.add_patch(FancyBboxPatch((x, 0.7), 2.2, 1.6, boxstyle="round,pad=0.05", fc=color, ec="#2f4a6d", lw=1.5))
        ax.text(x + 1.1, 1.5, label, ha="center", va="center", fontsize=11)
    for x0, x1 in ((2.55, 3.85), (6.15, 7.45)):
        ax.add_patch(FancyArrowPatch((x0, 1.5), (x1, 1.5), arrowstyle="-|>", mutation_scale=18, lw=1.8, color="#2f4a6d"))
    ax.text(5.0, 0.25, "Power supply PS-3: 5.0 V", ha="center", fontsize=9, color="#555")
    fig.savefig(os.path.join(images, "setup.png"), bbox_inches="tight")
    plt.close(fig)
    for side, color in (("top", "#2e7d4f"), ("bottom", "#3b6e9e")):
        fig, ax = plt.subplots(figsize=(4, 3), dpi=110)
        ax.set_xlim(0, 40)
        ax.set_ylim(0, 30)
        ax.axis("off")
        ax.add_patch(Rectangle((1, 1), 38, 28, fc=color, ec="#222", lw=2))
        if side == "top":
            ax.add_patch(Rectangle((16, 11), 8, 8, fc="#222"))
            ax.text(20, 15, "LNA", color="white", ha="center", va="center", fontsize=10)
            for y in (15,):
                ax.plot([1, 16], [y, y], color="#d4af37", lw=3)
                ax.plot([24, 39], [y, y], color="#d4af37", lw=3)
            for (x, y) in ((8, 22), (31, 22), (8, 7), (31, 7)):
                ax.add_patch(Rectangle((x, y), 3, 2, fc="#c9b28a", ec="#555"))
            ax.text(3, 26, "IN", color="white", fontsize=9)
            ax.text(33, 26, "OUT", color="white", fontsize=9)
        else:
            for x in range(4, 38, 4):
                for y in range(4, 28, 4):
                    ax.add_patch(Rectangle((x, y), 0.8, 0.8, fc="#d4af37"))
            ax.text(20, 15, "ground plane", color="white", ha="center", va="center", fontsize=11)
        fig.savefig(os.path.join(images, "board-%s.png" % side), bbox_inches="tight")
        plt.close(fig)


def new_tour(folder: str, template: Optional[str] = None) -> str:
    """Create the feature-tour report folder; returns the notebook's path."""
    from .files import FilesError, write_vscode
    from .template import example_workbook

    folder = os.path.abspath(folder)
    if os.path.exists(folder) and os.listdir(folder):
        raise FilesError("%s exists and is not empty" % folder)
    for sub in ("images", "data", ".vscode"):
        os.makedirs(os.path.join(folder, sub), exist_ok=True)
    _draw_pictures(os.path.join(folder, "images"))
    example_workbook(os.path.join(folder, "data", "example.xlsx"))
    with open(os.path.join(folder, "references.bib"), "w", encoding="utf-8") as fh:
        fh.write(BIB)
    path = os.path.join(folder, "report.ipynb")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(tour_notebook_json(template))
    write_vscode(folder)
    return path
