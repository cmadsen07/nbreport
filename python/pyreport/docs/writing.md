# Writing

The document is a column of **blocks**: paragraphs, headings, lists, quotes, tables, equations, code blocks, figures, sheet figures, measurement tables and a few special ones (contents, bibliography, page break). You edit them directly on the page.

## Adding blocks

- **The `/` menu.** At the start of an empty line, type `/`. A menu opens; keep typing to filter (`/tab`, `/code`, `/sheet`), move with the arrow keys and press Enter or Tab. Esc closes it. The entries:

  | Entry | Gives |
  |---|---|
  | Text, Heading 1–3 | A paragraph or heading |
  | Bullet list, Numbered list, Task list, Quote | Lists and quotes |
  | Code | A Python code block |
  | Table | A 3 × 3 table with a header row |
  | Equation | A display equation (LaTeX) |
  | Field (Python value) | A field showing the value of a Python expression |
  | Inline math | LaTeX inside the line |
  | Picture…, Picture grid…, Sketch…, Sheet figure… | Opens the matching dialog |
  | Divider, Page break, Table of contents, Bibliography | Special blocks |

- **The Insert menu** has the same entries plus Measurement table… and Data file….
- **The + button and the drag handle.** Hover over a block: a ⋮⋮ handle and a **+** appear in the left margin. Drag the handle to move the block; click **+** to add a text line below it.
- **Alt+Enter** adds an empty text line below the current block, **Alt+Shift+Enter** above it. This is the quickest way to write between two code blocks or figures. It works inside code blocks too.
- **Arrow keys** leave a code block: pressing ↓ on its last line moves to the next block, or creates a text line if there is none.

## Markdown shortcuts while typing

| Type | Becomes |
|---|---|
| `# ` `## ` `### ` (at line start) | Heading 1, 2, 3 |
| `- ` or `* ` | Bullet list |
| `1. ` | Numbered list |
| `[ ] ` / `[x] ` | Task list item |
| `> ` | Quote |
| `**bold**`, `*italic*`, `~~strike~~`, `` `code` `` | The formatting, once the closing mark is typed |
| `$x^2$` | Inline math |
| `{=expr}` | A field (when the closing `}` is typed) |
| `---` | A divider |

In a list, Enter on an empty item leaves the list. Tab and Shift+Tab indent and outdent list items.

## Formatting

**Format** menu and shortcuts: **Bold** (Ctrl+B), **Italic** (Ctrl+I), **Underline** (Ctrl+U), **Strikethrough**, **Inline code** (Ctrl+E); Text, Heading 1–3; Bullet list, Numbered list, Task list, Quote. To make a link, select the text and paste a URL onto it, or write `[text](https://…)` in the source view. Links are not followed by clicking in the editor.

## Tables

- `/table` or **Insert ▸ Table** adds a 3 × 3 table with a header row. Tab moves to the next cell (and adds a row at the end), Shift+Tab back.
- **Format ▸ Table**: add row below, add column right, delete row, delete column, delete table.
- A table with a caption and a `tbl:` label is numbered ("Table 2") and can be referenced; see [Structure](structure.md).
- For PASS/FAIL tables use a [measurement table](measurements.md).

## Undo and redo

**Ctrl+Z** undoes and **Ctrl+Y** (or Ctrl+Shift+Z) redoes, for text and for block settings alike. Code outputs, field values and sheet renders are not part of the text, so running code never fills the undo history. Changes made in the Source view are one undo step.

## The source view

**View ▸ Source (Markdown)** (Ctrl+Shift+M) shows the whole document as PyReport Markdown. You can edit it and press **Apply** (Ctrl+Enter in the source view): the document is replaced in one undo step. If the text has an error, the message is shown and nothing changes. See [The file format](file-format.md) for the syntax. The source view is handy for search and replace across the document and for pasting Markdown from elsewhere.

## Saving

- **Ctrl+S** saves, **Ctrl+Shift+S** saves under a new name. Saving runs in the background; you can keep typing. The window title shows `*` while there are unsaved changes.
- A backup of the previous version is kept next to the file (`report.pyreport.bak`) unless you turn that off (`keep_backup_on_save` in the settings).
- **File ▸ Open recent** lists recent files.
- Unsaved work is snapshotted every few minutes. If PyReport or the computer stops unexpectedly, the next start offers to restore it (see [Troubleshooting](troubleshooting.md#recovery)).
