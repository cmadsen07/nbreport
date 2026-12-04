# PyReport user guide

PyReport is a report editor for engineering work. One `.pyreport` file holds formatted text, Python code that runs inside the document, measurement data and tables, pictures and sketches, and spreadsheets shown as figures. It exports to Word through your company template and to PDF through Word. Everything works offline.

This guide describes every feature. It is also inside the program: **Help ▸ User guide** (F1).

## Contents

1. [Getting started](getting-started.md): installing, starting, choosing Python, your first report
2. [Writing](writing.md): the editor, blocks, formatting, lists, tables, the `/` menu, the source view
3. [Code and fields](code.md): code blocks, outputs, fields, the kernel, trust, the console, functions for documents
4. [Structure](structure.md): headings, labels, numbering, cross-references, equations, citations, contents, properties, problems
5. [Pictures and sketches](pictures.md): pasting, annotating, blurring, sketches, picture grids
6. [Data and measurement tables](measurements.md): data files, the import wizard, Touchstone, measurement tables, protocol mode
7. [Sheet figures](sheets.md): PySheet and Excel workbooks in the report, editing them, reading them from code
8. [Export to Word and PDF](export.md): template profiles, the DOCX, the PDF, the export log
9. [Keyboard and menus](shortcuts.md): every shortcut and menu entry
10. [The file format](file-format.md): PyReport Markdown and what is inside a `.pyreport` file
11. [Settings, safety and troubleshooting](troubleshooting.md): settings, portable mode, offline use, trust, recovery, logs, the self-test
12. [For developers](development.md): the repository, tests (including the user-journey suite), building, the release checklist

## PyReport at a glance

| You want to… | Do this |
|---|---|
| Add any kind of block | Type `/` at the start of a line, or use the **Insert** menu |
| Run code | **Ctrl+Enter** in a code block (**Shift+Enter** runs and moves on, **F5** runs everything) |
| Show a Python value in the text | **Ctrl+Shift+F**, or type `{=expression}` |
| Paste a screenshot | **Ctrl+V**; double-click the picture to annotate it |
| Number and reference things | **Ctrl+L** gives the block a label; type `@` to reference it |
| Record measurements with PASS/FAIL | **Insert ▸ Measurement table…** |
| Show part of a spreadsheet | **Insert ▸ Sheet figure…** |
| Make the Word/PDF report | **File ▸ Export…** (**Ctrl+Shift+E**) |
| See or edit the text as Markdown | **View ▸ Source (Markdown)** (**Ctrl+Shift+M**) |
| Check the installation | **Help ▸ Run self-test** |
