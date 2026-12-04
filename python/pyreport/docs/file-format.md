# The file format

A `.pyreport` file is a ZIP archive. Its text is **PyReport Markdown**, readable in any text editor; pictures, data files, workbooks and code outputs are stored beside it in the archive. The Source view (Ctrl+Shift+M) shows and edits the Markdown.

## PyReport Markdown

CommonMark with GFM tables and strikethrough, plus a few extensions in Pandoc style. Raw HTML is not allowed.

### Front matter

```yaml
---
title: Link budget verification
docno: TR-2026-0142
revision: B
author: A. Engineer
approver: B. Manager
date: 2026-11-28
revisions:
- {rev: A, date: 2026-10-02, text: First issue}
- {rev: B, date: 2026-11-28, text: Added measurements}
---
```

Read with YAML's safe loader only. Any other key is a property too (and can be mapped to the template).

### Text

| Syntax | Meaning |
|---|---|
| `**bold**` `*italic*` `~~strike~~` `` `code` `` | Formatting |
| `[text]{.underline}`, `[text]{.bold .italic}` | Underline; formatting as a span (always works) |
| `[text](https://example.com)` | Link |
| `$x^2$` | Inline math (`$5 and $10` stays text) |
| `{=expr}`, `{=expr:.1f}` | Field: a Python expression and an optional format (f-string rules) |
| `@fig:x`, `[@fig:x]`, `@fig:x[page]`, `@fig:x[number]` | Cross-references |
| `[@key]`, `[@key, p. 4; @other]`, `@key` | Citations |

### Blocks

| Syntax | Block |
|---|---|
| `# Heading {#sec:intro}` | Heading with a label |
| `- item`, `1. item`, `- [ ] task`, `> quote`, `---` | Lists, task list, quote, divider |
| `$$ E = mc^2 $$ {#eq:e}` | Display equation with a label |
| ```` ```python {#code:load show=output caption="…"} ```` | Code block; `show` is `code+output`, `output`, `code` or `none` |
| `::: figure {#fig:x}` / `![](asset:ID){width=80%}` / caption / `:::` | Figure |
| `::: grid {#fig:x cols=3}` / pictures (alt text = sub-caption) / caption / `:::` | Picture grid |
| `::: table {#tbl:x}` / GFM table / caption / `:::` | Captioned table |
| `::: measurement {#tbl:x mode=protocol roles="label unit min max measured result"}` / table / caption / `:::` | Measurement table (also `tested_by=`, `date=`, `equipment=`) |
| `::: sheet {#tbl:x src=workbook:ID range="Results!A1:F30" as=table}` / caption / `:::` | Sheet figure (`as=image`, `chart=D1` for a chart) |
| `[TOC]` | Table of contents |
| `::: bibliography` / `:::` | Bibliography |
| `::: pagebreak` / `:::` | Page break |
| `::: anything {…}` | Any other directive is kept unchanged |

Labels start with `sec:`, `fig:`, `tbl:`, `eq:` or `code:`. Code blocks, sheet figures and measurement tables always carry an id; without a label it is a hidden one such as `{#_b7f3a1c2}`, because their stored data (outputs, renders) is kept under it.

Pictures and workbooks are referenced as `asset:<id>` and `workbook:<id>`, never by file path.

### Round trip

The text PyReport writes reads back as exactly the same document. Where Markdown cannot express something directly (unusual combinations of formatting and punctuation), PyReport writes a safe form with escapes and `[text]{.bold}` spans. Small normalisations happen: spaces at the edges of formatting move outside it, empty paragraphs are dropped, and similar.

## Inside the `.pyreport` file

| Member | Holds |
|---|---|
| `manifest.json` | Format version, document id, application version |
| `document.md` | The report as PyReport Markdown |
| `assets/` | Pictures and data files, named by content hash, with `index.json` (name, type, import settings) |
| `annotations/<asset>.json` | Annotation and sketch shapes (vectors) |
| `workbooks/` | Embedded `.xlsx` workbooks (documents from before PySheet was removed may also hold `.pysheet`, which is no longer shown) with `index.json`; `<id>.render/` holds Excel chart pictures |
| `outputs/<block>/` | Code outputs (JSON and pictures) |
| `cache/fields.json` | Last field values |
| `refs/` | The reference list (CSL-JSON) and imported `.bib` files |
| `settings/document.json` | Per-document settings (the Python to use, the template profile, …) |

Rules: unknown members are kept when saving, so a newer version's data survives an older one. Outputs, caches and renders can always be rebuilt; if they are missing or damaged, the document still opens. Opening a file never runs code (only Markdown, safe YAML and JSON are read). Saving writes a temporary file, reads it back to check it, and only then replaces the old one.
