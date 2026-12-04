"""The files of a new report folder: the starter notebook and the VS Code tasks and settings."""

from __future__ import annotations

import json
import uuid
from typing import List, Optional


def _cell(kind: str, text: str) -> dict:
    """A notebook cell as nbformat JSON ("raw", "markdown" or "code") with a fresh id; code cells get empty
    outputs.
    """
    cell = {"cell_type": kind, "id": uuid.uuid4().hex[:8], "metadata": {}, "source": text.splitlines(True)}
    if kind == "code":
        cell.update({"execution_count": None, "outputs": []})
    return cell


REFERENCES = """references:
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
"""


def notebook_json(title: str, template: Optional[str] = None) -> str:
    """The starter notebook: every feature once (pictures, grids, tables, Excel, captions, highlights,
    citations and the reference list, an appendix)."""
    front = "---\ntitle: %s\ndocno: TR-0000\nrevision: A\nauthor: \napprover: \ndate: \n" % json.dumps(title)
    if template:
        front += "template: %s\n" % json.dumps(template)
    front += "revisions:\n- {rev: A, date: '', text: First issue}\n" + REFERENCES + "---"
    cells: List[dict] = [
        _cell("raw", front),
        _cell("markdown", "# Introduction {#sec:intro}\n\n"
                          "Purpose of the measurement, the device under test and the requirements. "
                          "The setup is shown in @fig:setup, the results are in @sec:results and the limits come "
                          "from @tbl:limits, which are taken from the data sheet [@lna200-ds]. The ESD test follows @iec61000-4-2. "
                          "==The device meets all limits== (see @tbl:results).\n\n"
                          "Write `==text==` to highlight text: it is highlighted here and in Word. "
                          "References such as `@fig:setup` show the live number (with the nbreport VS Code extension) "
                          "and become real cross-references in Word.\n\n"
                          "Citations `[@lna200-ds]` become [1], [2] … in the order they are cited; the documents are "
                          "listed under `references:` in the front matter (the raw cell at the top), or in a "
                          "`references.yaml` / `.bib` file next to the notebook. The list is printed at "
                          "`::: bibliography` (see References below)."),
        _cell("code", "#| export: false\nimport pandas as pd\nimport matplotlib.pyplot as plt\n"
                      "from nbreport import (add_data, annotate, export_report, figure_grid, measurement_table, picture,\n"
                      "                      read_range, sheet, table)"),
        _cell("markdown", "# Test setup {#sec:setup}\n\n"
                          "Take a screenshot or copy a photo (Win+Shift+S), then run the cell below: the picture "
                          "is saved as `images/setup.png` and shown. `annotate(\"setup\")` adds arrows and labels.\n\n"
                          "The `#| label:` and `#| caption:` lines number the picture: the caption is shown under it "
                          "here and in Word."),
        _cell("code", "#| label: fig:setup\n#| caption: The test setup.\npicture(\"setup\")"),
        _cell("code", "#| export: false\n# add_data()          # pick measurement files: they are copied into data/\n"
                      "# annotate(\"setup\")  # draw on the picture (the original is kept)"),
        _cell("markdown", "The instruments are listed in @tbl:instruments. A Markdown table gets a number and a "
                          "caption from a `Table:` paragraph right before (or after) it, with an empty line between.\n\n"
                          "Table: Instruments used. {#tbl:instruments}\n\n"
                          "| Instrument | Model | Calibrated until |\n"
                          "|---|---|---|\n"
                          "| Signal generator | SG-12 | 2027-03 |\n"
                          "| Spectrum analyser | SA-7 | 2027-01 |"),
        _cell("code", "#| label: tbl:conditions\n#| caption: Test conditions.\n"
                      "table([['Condition', 'Value', 'Unit'],\n"
                      "       ['Supply voltage', 5.0, 'V'],\n"
                      "       ['Temperature', 23, '°C']])"),
        _cell("markdown", "# Results {#sec:results}\n\n"
                          "The limits are kept in an Excel workbook, `data/example.xlsx`, as the **named range** "
                          "`Limits` (Formulas ▸ Name Manager in Excel). `sheet()` shows it formatted as in Excel "
                          "(@tbl:limits); `read_range()` reads a named range, an Excel table or a range such as "
                          "`\"Sweep!A1:C6\"` into a DataFrame."),
        _cell("code", "#| label: tbl:limits\n#| caption: Limits from the datasheet (named range Limits).\n"
                      "sheet(\"data/example.xlsx\", \"Limits\")"),
        _cell("code", "sweep = read_range(\"data/example.xlsx\", \"Sweep\")   # the Excel table \"Sweep\" as a DataFrame\n"
                      "limits = read_range(\"data/example.xlsx\", \"Limits\", index_col=\"Parameter\")"),
        _cell("code", "#| label: fig:gain\n#| caption: Measured gain versus frequency.\n"
                      "fig, ax = plt.subplots(figsize=(6, 3))\n"
                      "ax.plot(sweep['Frequency (GHz)'], sweep['Gain (dB)'], marker='o')\n"
                      "ax.axhline(limits.loc['Gain', 'Min'], color='red', linestyle='--', label='Min')\n"
                      "ax.set_xlabel('Frequency (GHz)'); ax.set_ylabel('Gain (dB)'); ax.grid(True); ax.legend();"),
        _cell("code", "#| label: tbl:sweep\n#| caption: Measured sweep.\n"
                      "table(sweep, fmt={'Gain (dB)': '{:.1f}', 'Return loss (dB)': '{:.1f}'})"),
        _cell("markdown", "Several pictures and plots side by side are **one** figure, @fig:overview, with (a), (b), "
                          "(c) under each picture. Refer to one of them with the grid's label and a letter, "
                          "@fig:overview.b, or with its own label, @fig:rl. The caption of the whole figure comes "
                          "from the `#|` lines, the sub-captions from `figure_grid()`."),
        _cell("code", "#| label: fig:overview\n#| caption: The setup, the gain and the return loss.\n"
                      "fig_gain, ax = plt.subplots(figsize=(4, 3))\n"
                      "ax.plot(sweep['Frequency (GHz)'], sweep['Gain (dB)'], marker='o'); ax.set_xlabel('GHz'); ax.grid(True)\n"
                      "fig_rl, ax = plt.subplots(figsize=(4, 3))\n"
                      "ax.plot(sweep['Frequency (GHz)'], sweep['Return loss (dB)'], marker='o', color='C1')\n"
                      "ax.set_xlabel('GHz'); ax.grid(True)\n"
                      "figure_grid((\"setup\", \"Test setup\"),            # a picture of the report (images/setup.png)\n"
                      "            (fig_gain, \"Gain\"),                  # matplotlib figures\n"
                      "            (fig_rl, \"Return loss\", \"fig:rl\"),   # with its own label: @fig:rl\n"
                      "            cols=3)"),
        _cell("code", "#| label: tbl:results\n#| caption: Measured values against the limits.\n"
                      "results = pd.DataFrame({\n"
                      "    'Parameter': ['Gain', 'Noise figure', 'Return loss'],\n"
                      "    'Unit': ['dB', 'dB', 'dB'],\n"
                      "    'Min': [limits.loc['Gain', 'Min'], None, None],\n"
                      "    'Max': [limits.loc['Gain', 'Max'], limits.loc['Noise figure', 'Max'], limits.loc['Return loss', 'Max']],\n"
                      "    'Measured': [sweep['Gain (dB)'].min(), 2.4, sweep['Return loss (dB)'].max()],\n"
                      "})\n"
                      "measurement_table(results, tested_by='', equipment='SG-12, SA-7')"),
        _cell("markdown", "# Conclusion {#sec:conclusion}\n\n"
                          "Summarise the result here. ==Replace the example data in `data/example.xlsx` with your own.== "
                          "The raw data is in @sec:raw."),
        _cell("markdown", "# References\n\n::: bibliography\n:::"),
        _cell("markdown", "::: appendices\n:::\n\n"
                          "# Raw measurement data {#sec:raw}\n\n"
                          "Everything after `::: appendices` is an appendix: level-1 headings are Appendix A, B … "
                          "and `@sec:raw` shows \"Appendix A\". Figures and tables continue their numbering."),
        _cell("code", "#| label: tbl:raw\n#| caption: The complete sweep.\ntable(sweep)"),
        _cell("code", "#| export: false\n# Make the Word report: save the notebook first (Ctrl+S), then remove the # and run this cell.\n"
                      "# export_report()            # export_report(pdf=True) also makes the PDF (through Word)"),
    ]
    nb = {"cells": cells, "metadata": {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
                                       "language_info": {"name": "python"}},
          "nbformat": 4, "nbformat_minor": 5}
    return json.dumps(nb, indent=1, ensure_ascii=False) + "\n"


def example_workbook(path: str) -> None:
    """``data/example.xlsx`` for the starter notebook: a named range "Limits" and an Excel table "Sweep"."""
    import openpyxl
    from openpyxl.styles import Font, PatternFill
    from openpyxl.workbook.defined_name import DefinedName
    from openpyxl.worksheet.table import Table, TableStyleInfo

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Limits"
    for row in [["Parameter", "Unit", "Min", "Max"], ["Gain", "dB", 18, 22],
                ["Noise figure", "dB", None, 3.0], ["Return loss", "dB", None, -10]]:
        ws.append(row)
    for cell in ws[1]:
        cell.font = Font(bold=True)
        cell.fill = PatternFill("solid", fgColor="DDEBF7")
    ws.column_dimensions["A"].width = 16
    wb.defined_names["Limits"] = DefinedName("Limits", attr_text="Limits!$A$1:$D$4")

    sw = wb.create_sheet("Sweep")
    sw.append(["Frequency (GHz)", "Gain (dB)", "Return loss (dB)"])
    for f, g, rl in [(1, 19.2, -15.1), (2, 19.6, -16.3), (3, 19.8, -14.2), (4, 19.5, -13.0), (5, 18.9, -12.4)]:
        sw.append([f, g, rl])
    table = Table(displayName="Sweep", ref="A1:C6")
    table.tableStyleInfo = TableStyleInfo(name="TableStyleMedium2", showRowStripes=True)
    sw.add_table(table)
    for col in "ABC":
        sw.column_dimensions[col].width = 18
    wb.save(path)


# The Python with nbreport installed, from this report's .vscode/settings.json (written by `nbreport new`).
# It is also the interpreter VS Code offers for the notebook, so the report folder can be opened on its own.
PY = "${config:python.defaultInterpreterPath}"


def tasks_json() -> str:
    """The report's .vscode/tasks.json: VS Code tasks (Terminal ▸ Run Task, Ctrl+Shift+B for the export) that run
    python -m nbreport paste / add-data / annotate / sketch / export / extract / pack with the report's Python.
    """
    def task(label, args, group=None):
        """One task entry running python -m nbreport with *args* in the report folder; the terminal always
        shows what the command printed.
        """
        t = {"label": label, "type": "process", "command": PY, "args": ["-m", "nbreport"] + args,
             "options": {"cwd": "${workspaceFolder}"}, "problemMatcher": [],
             # always show what the command printed: where the file went, or why it failed
             "presentation": {"reveal": "always", "focus": False, "panel": "shared", "clear": True}}
        if group:
            t["group"] = group
        return t

    tasks = {
        "version": "2.0.0",
        "tasks": [
            task("Paste picture from clipboard", ["paste", "${workspaceFolder}", "${input:pictureName}"]),
            task("Add data files", ["add-data", "${workspaceFolder}"]),
            task("Annotate picture", ["annotate", "${file}"]),
            task("New sketch", ["sketch", "${workspaceFolder}/images/${input:sketchName}.png"]),
            task("Export report (Word)", ["export", "${workspaceFolder}/report.ipynb"],
                 {"kind": "build", "isDefault": True}),
            task("Export report (Word and PDF)", ["export", "--pdf", "${workspaceFolder}/report.ipynb"]),
            task("Pasted pictures to files", ["extract", "${workspaceFolder}/report.ipynb"]),
            task("Pack report into one file", ["pack", "${workspaceFolder}"]),
        ],
        "inputs": [{"id": "sketchName", "type": "promptString", "description": "Name of the sketch",
                    "default": "sketch"},
                   {"id": "pictureName", "type": "promptString",
                    "description": "Name of the picture (saved as images/<name>.png)", "default": "picture"}],
    }
    return json.dumps(tasks, indent=2) + "\n"


def settings_json(python: Optional[str] = None) -> str:
    """*python*: the interpreter with nbreport installed (default: the one running this)."""
    import sys

    settings = {
        # the Python for the notebook's kernel and the tasks: open this folder on its own in VS Code
        "python.defaultInterpreterPath": python or sys.executable,
        # pictures pasted into markdown cells are saved as files in images/ instead of inside the notebook
        "ipynb.pasteImagesAsAttachments.enabled": False,
        "markdown.copyFiles.destination": {"**/*.ipynb": "images/", "**/*.md": "images/"},
        # code runs in the notebook's folder, so data/... and images/... work as relative paths
        "jupyter.notebookFileRoot": "${fileDirname}",
        "files.exclude": {"**/.ipynb_checkpoints": True},
    }
    return json.dumps(settings, indent=2) + "\n"
