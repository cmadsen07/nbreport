# Export to Word and PDF

PyReport writes the report into **your company's Word template**: the template's styles, headers and footers, title page, numbering and sections stay as they are, and PyReport fills in the properties and inserts the body. The result is a normal, editable Word document. The PDF is made by Word from that document.

## Template profiles

A template profile tells PyReport how to use a template: which content controls hold the title, document number and so on, where the body goes, and which styles to use.

**File ▸ Template profiles…**

- **New from a template…**: pick your `.dotx` or `.docx`. PyReport reads its content controls, bookmarks, styles and document properties, and suggests a mapping: controls it recognises (Title, DocNo, Revision, Author, Approver, Date, body, a revision table) are mapped to the document properties.
- **Create the sample template**: makes a company-style example template and profile, to try everything out.
- **Edit…** opens the profile:

  | Setting | Meaning |
  |---|---|
  | Name, Template | The profile's name and its template file |
  | Body | The content control or bookmark the report body replaces (default: the control tagged `body`); without one the body goes at the end |
  | Fields | For each property (title, docno, revision, author, approver, date, …): the content control (by tag or title), document property or custom property it goes into, and whether it is required |
  | Revision table | The table filled from the revision history, and its columns |
  | Styles | Paragraph, heading, caption, code and table styles (missing ones are reported; a *Code* style is created if needed) |
  | Numbering | Formats such as `Figure {n}` or `Figure {chapter}-{n}`; *Number per chapter* restarts numbers at each Heading 1 |
  | Code blocks show | What code blocks without their own `show` setting export: output only, code and output, … |
  | Table captions | Above or below tables |
  | Bibliography heading, CSL style | The heading above the bibliography and an optional CSL style file |
- **Delete** removes a profile (not the template).

Profiles are small JSON files in the `templates` folder of PyReport's user data.

## Exporting

**File ▸ Export…** (Ctrl+Shift+E):

- **Profile**: which template profile (remembered per document).
- **Word document (.docx)** and/or **PDF (made by Word)**, and the output name.
- **Run all code from a fresh session first**: restarts Python and runs every block, so the report matches its code exactly. Recommended for issued revisions.
- **Open when done**.

Before writing anything, the export checks the report. If it finds problems (a required property is empty, a cross-reference is broken, a field has no value, a code block failed), they are listed and you can cancel or *Export anyway*. After every export the **export log** lists what was done and any warnings (for example a style the template lacks, an Excel chart without a picture, or a workbook saved without calculating).

## What ends up in Word

| In PyReport | In Word |
|---|---|
| Properties (front matter) | Content controls, document properties, custom properties; empty ones leave no placeholder text |
| Revision history | Rows of the revision table |
| Headings | The template's heading styles and their numbering; labelled headings get bookmarks |
| Paragraphs, lists, quotes | The profile's styles; real Word lists |
| Tables, measurement tables, DataFrame outputs | Native tables with the profile's table style; PASS/FAIL cells shaded green/red |
| Sheet figures | Native tables with the workbook's formatting, or pictures (see [Sheet figures](sheets.md#in-word)) |
| Pictures, sketches, grids, plots | Pictures, annotations drawn in |
| Captions | The *Caption* style with a `SEQ` numbering field inside a bookmark |
| Cross-references | `REF` / `PAGEREF` fields to those bookmarks, so Word keeps them right |
| Equations | Native, editable Word equations |
| Code blocks | Their output, and/or their code in a *Code* style, as set by `show` |
| Fields `{=…}` | Plain text with the last value |
| Citations, bibliography | Numbers and a reference list (IEEE-like, or the profile's CSL style) |
| `[TOC]` | A Word table of contents |
| Page break | A page break |

The document is set to update its fields when Word opens it, so numbers and page numbers are right.

## PDF

The PDF is made by Microsoft Word, in a separate process with a time limit, so a stuck Word never freezes PyReport. Word opens the exported document invisibly, updates every field and the table of contents (twice, so page numbers settle), saves the DOCX with the updated numbers, and writes the PDF with bookmarks from the headings. Without Word, only the DOCX can be exported.
