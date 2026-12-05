# Fixed after the 0.4.0 test run

What the manual test suite found on a Windows PC with Office:

- **Two cells with the same label** (REF-05): the second cell's output took the first one's place and the second was lost, with misleading messages. Now both outputs are exported, the first cell keeps the label and the number, and the export says `cell 19: the label fig:twice is already used by cell 18 …`. A code cell can't take a label from a Markdown figure either. VS Code numbers the same way and lists the duplicate in the Problems panel.
- **VS Code showed a KaTeX error for every labelled display equation** (`$$ … $$ {#eq:x}`: "Can't use function '$' in math mode"). The extension now takes the label off before VS Code's math sees it, and shows the live equation number "(1)" at the right, as Word does.
- **Word equations**: sums and integrals with limits (`\sum_{i=1}^{N}`, `\int_0^\infty`) had an empty box with the summand or integrand next to it; it now sits in the box. Matrix brackets (`pmatrix`, `bmatrix` …) grow with the matrix, and `\quad`, `\,` … keep their space (it was "Ωif").
- **Invalid labels** (ERR-12): `{#Fig:upper}` and `{#fig:with space}` were ignored without a word, and `@Fig:upper` was then reported as a missing citation. The export now says why the label isn't one.
- **A file that isn't a notebook** (ERR-10): a plain message (`… is not a Jupyter notebook: it does not hold notebook JSON`) instead of the JSON parser's.
- **`python -m nbreport testsuite <folder> --export-all` runs the notebooks** before exporting them, so the log shows real results instead of "no output to export" for every cell. It runs each in a new kernel of the nbreport Python, as *Run All* would but without stopping at the deliberate error cells, saves it with the outputs, and adds `run: cell 22 ended with ZeroDivisionError …` lines to the log. The broken reports in `12-errors` are exported as they are (ERR-04 must stay unrun). `--no-run` gives the old behaviour. nbreport now depends on `nbclient` and `nbformat` (run the setup script again).

The kit's `nbreport-references-0.4.0.vsix` is rebuilt with the extension's changes.

Tests: Python tests for each fix (`tests/test_nbreport.py`, PyReport's `test_export.py`; with Office, `test_equation_layout_with_office` checks the Word equations), and 14 in `node test/numbering.test.js`.

# Fixed after 0.4.0

The problems the 0.4.0 test suite found, and the live view's caption words:

- **A reference in a code cell's caption** (`#| caption: Compare with @fig:a`) now reads "Compare with Figure 1" in Word, and in the notebook too. The caption is Markdown like any other text: citations, `*emphasis*` and `` `code` `` work in it, and a reference to a label that doesn't exist is reported.
- **A caption without a label** (`#| caption:` alone) is no longer dropped: Word shows it under the output, not numbered, as the notebook does. Nothing can refer to it, and the numbers of the other figures are unchanged.
- **HTML output that is not a DataFrame** (`IPython.display.HTML`, an object's `_repr_html_`) is exported as its text, with bold, italic, code and links, instead of `<IPython.core.display.HTML object>`. An HTML table becomes a Word table; scripts and styles are left out.
- **An inline picture can have a width**: `![](images/a.png){width=1cm}` inside a sentence is 1 cm wide, and `{width=1cm}` is no longer printed. Widths may be a percentage or cm, mm, in, pt, px, for figures too; a width that isn't one of these is reported.
- **The live view uses the template's caption words**: with a profile whose numbering says "Fig. {n}", or chapter numbers ("Figure 2.1"), VS Code shows the same numbers as Word. The extension reads them with the reference list (`python -m nbreport references --json` now returns `numbering`); until then, or when the profile can't be found, it shows the default words.

The manual test suite's PIC-07, PIC-15 and CODE-15 are now checks with an expected result instead of probes. The kit's `nbreport-references-0.4.0.vsix` is rebuilt with the extension's change (the setup script reinstalls it over the old one).

Tests: a Python test for each fix (`tests/test_nbreport.py`, `test_new_features.py`, `test_vscode_extension.py`, PyReport's `test_editor_json.py`), the numbering comparison with the Word export run with a profile's words and chapter numbers too, and 12 tests in `node test/numbering.test.js`.

# Changes in 0.4.0

Documentation and a manual test suite.

| New | What it is |
|---|---|
| `docs/ARCHITECTURE.md` | How the parts interact: the four places code runs, the data passed between them (with real examples of each format), what happens when a cell runs, an export, the template command and the VS Code extension, the rules that exist in both Python and JavaScript and must stay in step, how errors are reported, and where to change things |
| `docs/REFERENCE.md` | Every function and class (617 of them): signature, what it does, where it is called from. Generated from the code by `python tools/gen_reference.py` (`--check` lists functions without a description) |
| `python -m nbreport testsuite [folder]` | The manual test suite: 188 cases in 15 areas (132 checks, 22 error cases, 34 probes for features that may be missing). It writes a test report per area whose notebook prints each case's expected result next to the case, so the Word document can be checked directly, plus small broken reports, Word templates for the template command, `MANUAL-TESTS.md` and `results.xlsx` (Pass / Fail / Missing feature, with a summary per area). `--export-all` exports every test notebook and collects the messages in `export-log.txt` |

Excel ranges are left out of the tests (to be replaced by xlwings).

Fixed (found by running the test suite):

- matplotlib's return values (`[<matplotlib.lines.Line2D at 0x…>]`, `Text(0, 0.5, '…')`) are no longer exported as text under plots.
- A labelled code cell with nothing to export (not run, or its plot not shown) now gives a warning naming the label, instead of the label silently disappearing.
- A caption ending in a quote (`#| caption: Ratio 1:2 "quoted"`) kept losing the last quote.
- A DataFrame shown directly (without `table()`) no longer exports its 0, 1, 2 index as a column.
- `table(df, index=True, columns=[…])`: the titles may leave out the index column, and a `fmt` dict may use the old or the new column titles.
- Reports with citations no longer warn "the template has no style 'Bibliography'": the style is created (Word only adds it to a document once it has been used there).
- Reference list: journal articles read `vol. 32, no. 7` (was `no. 7, vol. 32`), page ranges use an en dash, and an entry ending with an edition no longer ends with two full stops (`4th ed..`).
- The message for a template profile that doesn't exist now points to `python -m nbreport template` instead of the PyReport application.

Found by the test suite and fixed since: see *Fixed after 0.4.0* above.

Tests: 28 Python tests and 10 in `node test/numbering.test.js`.

## Restored in the repository

Files the guides refer to that were missing from the repository are back, taken from the original development repository (nothing rewritten from scratch):

- `nbreport-references-0.4.0.vsix`, built from `python/nbreport/vscode-extension` with `nbreport.vsix.build_vsix`.
- PyReport's editor source: `editor_web/src/` (`editor.js`, `codeblock.js`), `scripts/build.mjs`, `package.json` and `package-lock.json`. `npm ci && npm run build` gives a `dist/editor.js` identical to the committed one.
- Tests: `python/nbreport/tests/test_nbreport.py` and `test_vscode_extension.py` (which runs `test/suite.js` in VS Code with `NBREPORT_TEST_VSCODE=1`), and the shared and PyReport suites.
- CI and packaging: `.github/workflows/build-windows.yml`, `python/pyreport/packaging/`, `python/SPEC.md`, PyReport's `examples/`.
- `tools/make_kit.py` builds the kit zip and the mail-safe kit (`--mail-safe`, see MAIL-SAFE.md).

## PySheet removed

PySheet is no longer part of the kit: `python/pysheet` is gone, and the setup script installs three packages (pyshared, pyreport, nbreport).

- Sheet figures, `sheet()` and `read_range()` take Excel workbooks (`.xlsx`) only. A `.pyreport` saved earlier with a `.pysheet` workbook still opens, but that figure shows an error instead of the sheet.
- The CSV import wizard is now PyReport's own (`pyreport/gui/import_dialog.py`), with the same options as before.
- *Edit workbook* opens the workbook in Excel; the `pysheet_executable` setting is gone.
- PyReport's `m8-demo.pyreport` no longer has the PySheet budget figures.

Without Office's `MML2OMML.XSL` (a computer without Office, or CI), equations are exported as text or pictures; the tests that check Word equations are then skipped, and the self-test says so instead of failing.

# Changes in 0.3.3

Fixed: the live contents (`::: toc`) and the lists of figures and tables didn't show in VS Code unless they were written in one exact way.

- **VS Code** now reads `:::` blocks the way the export does. The opening line may come directly after text (no blank line needed), have more colons (`:::: toc`), be indented up to 3 spaces, or have blank lines before the closing `:::`. Before, these showed as plain text in the notebook although the Word export had the contents. `::: pagebreak` now shows as a thin dashed line.
- **Export:** a `::: toc`, `::: figures`, `::: tables`, `::: bibliography`, `::: appendices` or `::: pagebreak` without its closing `:::` used to swallow everything after it, so headings and text after it went missing from the Word document. That text now stays, with a warning to close the directive.
- After installing, reload VS Code (Command Palette ▸ **Developer: Reload Window**) so it loads the new extension.
- Tests: 23 Python tests and 10 in `node test/numbering.test.js`.

# Changes in 0.3.2

Fixed: *"The document property 'toc' is empty"* when exporting with a template made from Word.

- `python -m nbreport template` now recognises the contents and list placeholders in any form: `{{toc}}`, `{{TOC}}`, `{{Table of contents}}`, `{{list of figures}}`, `{{table-of-tables}}` … They no longer have to be alone in their paragraph either. Text and page breaks next to them ("Contents {{toc}}") are kept, and the list gets a paragraph of its own. They never become fields any more. A list placeholder that can't be converted (in a header or footer, or typed across a tab) is reported.
- Profiles made with 0.3.0, where `{{toc}}` became a field named `toc`, work without changes: the export puts the contents (or the list of figures/tables) in that place. Run the template command again to make it permanent.

# Changes in 0.3.1

| Wish | What to use | Where it is documented |
|---|---|---|
| Fill custom document properties | Nothing to do: `python -m nbreport template` now finds the document's custom properties and its `DOCPROPERTY` fields and fills them from the front matter (`ProjectNumber` ← `project_number:`). Title and author also go into the file's own properties. `DOCPROPERTY` fields show the new values at once, even before Word updates fields | `WORD-TEMPLATES.md` |
| Contents, list of figures, list of tables | `::: toc`, `::: figures`, `::: tables` (each closed by `:::`); options `{levels=2}`, `{title="…"}`. Live lists in the notebook, filled Word TOC fields with unnumbered titles in the export. In templates: `{{toc}}`, `{{list_of_figures}}`, `{{list_of_tables}}`, or Word's own TOC fields, which are filled too | README ▸ *Contents, list of figures, list of tables* |
| A notebook that shows every feature | `python -m nbreport tour [folder]`: a complete report that uses and explains everything. It runs as it is | `SETUP.md` ▸ *Your first report* |

Also:

- Picture links in `code spans` and fenced code (examples in the text) are no longer read as pictures.
- `::: pagebreak` is documented.
- Tests: 20 Python tests (`python -m pytest -q` in `python/nbreport`) and 9 in `node test/numbering.test.js`.

# Changes in 0.3.0

| Wish | What to use | Where it is documented |
|---|---|---|
| A reference list (data sheets, standards …) | `references:` in the front matter, or `references.yaml` / `references.bib` next to the notebook; cite with `[@key]`; the list goes at `::: bibliography` (added at the end when missing). Numbered [1], [2] … in the notebook (VS Code extension) and in Word | `python/nbreport/README.md` ▸ *References to other documents* |
| Appendices | `::: appendices` + `:::`: the level-1 headings after it are Appendix A, B … (A.1 below), `@sec:x` shows "Appendix A"; Word uses the template's heading numbering with letters | README ▸ *Appendices* |
| Templates from a Word document | Put `{{title}}`, `{{docno}}`, `{{body}}`, `{{rev}} {{date}} {{text}}` … in a Word document, then `python -m nbreport template "Company report.docx" --name company --default`. Makes the profile and a check document | `WORD-TEMPLATES.md` |

Also new:

- **Commands:** `python -m nbreport references report.ipynb` lists a report's references. `python -m nbreport template --list` lists the template profiles and `--set-default NAME` sets the default profile. `python -m nbreport new <folder> --template NAME` writes the `template:` line.
- **Default profile:** with several profiles, a report without `template:` uses the default profile (set with `--default` or `--set-default`) instead of stopping with an error.
- **Reference list heading:** the "References" heading is now an ordinary numbered chapter. It no longer appears twice when you write your own heading.
- **Front matter:** any key can fill a `{{placeholder}}` of the same name (`project:`, `customer:` …).
- **Starter notebook:** it now cites two documents, has a References chapter and an appendix with the full sweep.
- **VS Code extension 0.3.0:** citations show as [1] (red when the id is unknown), `::: bibliography` shows the numbered list, `::: appendices` shows a divider, and appendix headings are numbered A, B. `@` completion offers the reference ids. The extension reads the reference list with the report's Python (`python.defaultInterpreterPath`, or the new `nbreport.python` setting) and reads it again when the front matter or a reference file changes.

After updating, run the setup script again (packages and extension 0.3.0), then reload VS Code.
Tests: `python -m pytest -q` in `python/nbreport` (17 tests; the new ones are in `tests/test_references_appendices_templates.py`), and `node test/numbering.test.js` in the extension folder.

# Changes in 0.2.0

| Wish | What to use | Where it is documented |
|---|---|---|
| Pictures in a grid, static and matplotlib, with an overall caption/label and per-picture captions/labels | `figure_grid(("top", "Top side"), (fig, "Gain", "fig:gain"), cols=2)` with `#| label:` / `#| caption:` for the whole figure; refer to `@fig:board`, `@fig:board.a` or `@fig:gain` | `python/nbreport/README.md` ▸ *Pictures and plots in a grid* |
| Show figure and table captions | Automatic after `import nbreport`: the `#| caption:` is shown under figures and above tables, with the live number from the VS Code extension. Markdown tables: `Table: Caption {#tbl:x}` next to the table | README ▸ *Captions in the notebook* |
| Excel named range or range | `sheet("data/lab.xlsx", "Limits")` (also Excel tables and `"Sheet!LocalName"`); `read_range("data/lab.xlsx", "Limits")` returns a DataFrame | README ▸ *Named ranges and Excel tables* |
| Show a DataFrame and a table | `table(df)`, `table([[header...], [row...]])`, `table({"col": [...]})`, with `fmt=` for numbers; exported as a real Word table | README ▸ *Tables* |
| Use the global Python, not a virtual environment | `python setup_nbreport.py --global` (optional `--user`, `--editable`) | `SETUP.md` ▸ *Using your normal Python instead of an environment* |
| Highlight text | `==text==` in Markdown cells: highlighted in the notebook and yellow-highlighted in Word | README ▸ *Text* table |

**Starter notebook:** `python -m nbreport new <folder>` now makes a notebook that uses every feature above, plus `data/example.xlsx` (a named range `Limits` and an Excel table `Sweep`) so the Excel cells work at once. Paste a screenshot for the `picture("setup")` cell, then Run All.

After updating: run the setup script again (it reinstalls the packages and the VS Code extension 0.2.0), then reload VS Code.
Tests for the new features: `python -m pytest -q tests/test_new_features.py` in `python/nbreport`, and `node test/numbering.test.js` in the extension folder (after the setup script has renamed the `.js.txt` files).
