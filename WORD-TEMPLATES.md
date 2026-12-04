# Report templates from a Word document

You design the template in Word, mark the places for the report's data with `{{…}}`, and run one command. It makes a template profile and a check document that shows every report element in your template.

## 1. Prepare the document in Word

Start from a report you already have, or from your company template. Make it look the way reports should look: cover page, headers and footers, logo, styles, heading numbering. Then type placeholders where the data goes.

| Type this | Where | Filled with (front matter of the report) |
|---|---|---|
| `{{title}}` | anywhere: cover page, header, footer, tables, text boxes | `title:` |
| `{{subtitle}}` | | `subtitle:` |
| `{{docno}}` | | `docno:` |
| `{{revision}}` | | `revision:` |
| `{{author}}` (or `{{prepared_by}}`) | | `author:` |
| `{{approver}}` (or `{{approved_by}}`) | | `approver:` |
| `{{date}}` | | `date:` |
| `{{project}}`, `{{customer}}` or any other name | | the key of the same name, e.g. `project: LNA-200` |
| `{{body}}` alone in a paragraph | in the page (not in a table or text box) | the report's text |
| `{{toc}}`, `{{list_of_figures}}`, `{{list_of_tables}}` (also `{{Table of contents}}`, `{{list of figures}}` …) | in the page, e.g. on the front pages (not in a header or footer) | the contents and lists, as Word fields (filled by every export). Each gets a paragraph of its own; text next to it, such as a title "Contents", stays |
| `{{rev}}` `{{date}}` `{{text}}` in the cells of one table row (also `{{author}}`) | the revision history table, below its header row | one row per entry of `revisions:` |

Notes:

- **Formatting** a placeholder formats the value: make `{{title}}` 28 pt bold and the title will be 28 pt bold. A placeholder may have several formats; the first character's format is used.
- **Without `{{body}}`**, the report starts at the first paragraph in the *Heading 1* style, and everything from there to the end is removed as example text. This lets you use a finished report as the template. Use `--keep-content` to keep that text and put the report after it.
- **Heading numbering**: if *Heading 1*, *Heading 2* … are numbered in Word (Home ▸ Multilevel List linked to the heading styles), reports get "1 Introduction", "2.1 …", and appendices get "Appendix A", "A.1". If they are not numbered, the headings stay unnumbered and appendices are written as "Appendix A: Title".
- **Styles** the report uses, if the template has them: *Body Text* (otherwise *Normal*), *Caption*, *Quote*, *List Paragraph*, *Bibliography*, *Code*, and *Table Grid* (or the first table style). Change these, or the caption formats, in the profile `.json` afterwards.
- **Document properties**: custom properties (File ▸ Info ▸ Properties ▸ Advanced Properties ▸ Custom) are filled too. So are `DOCPROPERTY` fields that show them in the body, headers or footers, even when the property doesn't exist yet. The front-matter key is the property name in snake_case: `ProjectNumber` → `project_number:`, `Classification` → `classification:`. A property whose name means a known field (`Document Number`, `DocNo`, `Prepared By` …) takes that field (`docno`, `author`). The file's own *Title* and *Author* properties are always set from `title` and `author` (they show in Explorer and in PDF metadata).
- **A table of contents or lists already in the document** (inserted with Word's References tab) work as they are: every export fills them with the report's headings, figures and tables.
- Content controls already in the document (tagged or titled *Title*, *DocNo*, *Body* …) work too. You don't need placeholders for them.

Save the document as `.docx` or `.dotx` and close it in Word.

## 2. Run the command

In a terminal with the nbreport Python (the VS Code terminal of a report folder works):

```powershell
python -m nbreport template "C:\Templates\Company report.docx" --name company --default
```

- `--name`: the profile's name (default: the file name). Reports choose it with `template: company`.
- `--default`: use this profile for reports that don't name one.
- `--keep-content`: don't remove the example text after the first Heading 1.
- `--no-check`: skip the check document.

It prints what it found:

```text
Profile 'company': C:\Users\you\AppData\Roaming\PyReport\templates\company.json
Report text: from the first Heading 1 (the example text after it was removed) (3 paragraphs/tables removed)
Fields (front-matter key <- place in the template):
  title      <- body, footer  (required)
  docno      <- body, header  (required)
  revision   <- header
  project    <- body
  project_number <- custom property 'ProjectNumber'
Not in the template (add {{subtitle}} where they should go if you want them): subtitle, approver, date
Lists in the template: contents, list of figures (Word fields, filled with the report's headings, figures and tables by every export)
Revision history: the table titled 'Revisions', columns rev, date, text, author
Check document (…): …\templates\company\company - check.docx
Use it in a report's front matter:  template: company
```

Open the **check document** in Word. It uses every element: cover fields, revision table, numbered headings, lists, a table and a figure with captions, an equation, code, citations and the reference list, and an appendix. Press **Ctrl+A, F9** to update the fields. If something looks wrong, fix the Word document and run the command again. That replaces the profile.

The command does not change your original document. It saves a converted copy, with the placeholders turned into content controls, as `templates\company\company.docx`.

## 3. Use it

In the report's front matter (the raw cell at the top):

```yaml
---
title: LNA-200 acceptance test
docno: TR-0042
revision: A
project: LNA-200
project_number: P-1234        # fills the custom property ProjectNumber
template: company
revisions:
- {rev: A, date: 2026-01-31, text: First issue, author: A. Author}
---
```

`python -m nbreport new my-report --template company` writes the `template:` line for you.

Other commands:

```powershell
python -m nbreport template --list                  # the profiles; * marks the default
python -m nbreport template --set-default company   # change the default
```

The profiles are plain files in `%APPDATA%\PyReport\templates`. To use them on another computer, copy the `.json` files and the folders next to them. The template paths are relative, so they still work after copying.
