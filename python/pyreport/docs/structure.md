# Structure: numbering, references, equations, citations

PyReport numbers headings, figures, tables, equations and listings while you write, and keeps every cross-reference up to date. The export turns them into real Word captions and fields.

## Headings

Heading 1–3 from the `/` menu, the Format menu or `# `, `## `, `### ` at the start of a line (levels 4–6 via the source view). Headings are numbered 1, 1.1, 1.1.1 in the editor; in Word, the template's own heading numbering is used. The **Outline** dock lists them; click one to jump there.

## Labels

A label names a block so it can be referenced: `sec:intro`, `fig:setup`, `tbl:results`, `eq:friis`, `code:load`.

- Put the cursor in the block and press **Ctrl+L** (Format ▸ Label…), or double-click the label shown at the block's top right. Type the label; an empty label removes it.
- The prefix says what kind of block it is and which sequence it is numbered in:

  | Prefix | For | Numbered as |
  |---|---|---|
  | `sec:` | headings | Section 1.2 |
  | `fig:` | figures, picture grids, sketches, code blocks whose output is a figure, sheet figures shown as pictures | Figure 3 |
  | `tbl:` | captioned tables, measurement tables, sheet figures shown as tables | Table 2 |
  | `eq:` | display equations | (4) |
  | `code:` | code blocks shown as listings | Listing 1 |

- After the prefix: letters, digits, `_`, `.` and `-`. Labels must be unique in a document.
- Renaming a code block's label keeps its stored outputs.
- Figures and tables with a caption are numbered even without a label; you only need the label to reference them.

## Captions

Figures, grids, sheet figures, tables and measurement tables have a caption line under them (or above, for tables, if the template profile says so). Click it and type. The editor shows the number in front ("Figure 3: …").

## Cross-references

Type **@** in the text. A menu lists every label with its current number and a short preview of its caption, then the references; keep typing to filter, Enter to insert.

- The reference shows the number ("Figure 3") and updates as the document changes.
- Variants (in the source view): `@fig:x[page]` gives the page number in Word, `@fig:x[number]` only the number ("3").
- Sub-figures of a grid are referenced as `@fig:pcb.a`, `@fig:pcb.b` ("Figure 2a").
- A reference to a label that does not exist shows red and is listed in **Problems**.

## Equations

- `/equation` adds a display equation; `/inline math` or `$...$` while typing adds math inside a line.
- Click an equation to edit its LaTeX; the rendered formula (KaTeX) updates as you type.
- Give it an `eq:` label to number it "(1)" and reference it.
- In Word, equations become native, editable Word equations.

## Citations and references

- **View ▸ References** is the document's reference list. *Add…* opens a form for one reference (type: article, conference paper, book, chapter, report, standard, thesis, web page, manual, patent, dataset, document; authors, title, year, publisher, number, URL, …). *Edit…* and *Remove* change the list. *Import BibTeX…* reads a `.bib` file and keeps it in the report, so it can be imported again after changes.
- Cite with **@** too: the menu lists references after the labels. Several at once and page numbers are written in the source view as `[@iec61000; @smith2020, p. 4]`.
- Citations are numbered [1], [2] in order of first citation. A `::: bibliography` block (`/bibliography`) shows the list of cited references.
- A citation of a key that is not in the list shows in **Problems**.
- In Word, the bibliography uses PyReport's IEEE-like format, or a CSL style named in the template profile.

## Table of contents

`/table of contents` (Insert ▸ Table of contents) adds a `[TOC]` block that lists the headings live. In Word it becomes a real table of contents with page numbers (updated when Word opens the file, or by the PDF export).

## Page breaks and dividers

`/page break` forces a new page in Word; `/divider` (or `---`) draws a horizontal line.

## Document properties

**View ▸ Properties** edits the front matter as a form: title, document number, revision, author, approver, date, the revision history table, plus any other properties you add. The export puts them into the template's content controls, document properties and revision table (see [Export](export.md)).

## Problems

**View ▸ Problems** lists everything that would make the report wrong:

- cross-references to labels that do not exist
- citations missing from the reference list
- code blocks whose last run failed, and fields that failed
- measurement tables with failing rows

Click an entry to jump to it. The export shows the same problems before it writes anything.
