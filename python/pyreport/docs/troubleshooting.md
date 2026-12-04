# Settings, safety and troubleshooting

## Where PyReport keeps its data

| What | Where |
|---|---|
| Settings (`settings.json`), the trust store, template profiles (`templates/`), logs, recovery snapshots (`recovery/`) | `%APPDATA%\PyReport` |
| …in the portable build | the `userdata` folder next to `PyReport.exe` (because of `portable.txt` there) |
| Override for testing | the environment variable `PYREPORT_DATA_DIR` |

## Settings

Most settings are made in the program (Kernel ▸ Choose Python…, template profiles, the window layout). `settings.json` holds:

| Key | Meaning |
|---|---|
| `python_executable` | The Python for code blocks in all documents (a document's own choice wins) |
| `recent_files` | File ▸ Open recent |
| `keep_backup_on_save` | Keep `report.pyreport.bak` when saving (default on) |
| `autosave_minutes` | How often unsaved work is snapshotted for recovery (default 2; 0 turns it off) |
| `pysheet_executable` | `PySheet.exe` for editing embedded `.pysheet` workbooks |
| `window_geometry`, `window_state` | The window's size and dock layout |
| `show_outline` | Whether the Outline dock is shown |

Edit it only while PyReport is closed.

## Offline by design

- PyReport never uses the network. The editor page cannot load anything from outside: every request other than PyReport's own files and the document's pictures is blocked, and the page's network access is switched off.
- The editor (TipTap, CodeMirror, KaTeX) is bundled with the program; all its parts have permissive open-source licences (MIT and similar), listed in `editor_web/dist/LICENSES.txt`.
- Links in the user guide open your browser only when you click them.

## Trust and safety

- **Opening a report never runs code.** Saved outputs and field values are shown as they were.
- Code runs only after you trust the report; the trust covers its code blocks and field expressions, and is asked again if someone else changes them (see [Code and fields](code.md#trust)). It is not a sandbox: trusted code can do what you can.
- Data (measurement tables, sheet figures, pictures) never needs trust. Embedded PySheet workbooks keep PySheet's own trust rules when opened in PySheet.
- Word and Excel are driven in separate processes with time limits, so a stuck Office dialog never freezes PyReport.
- **Blur** hides a region in the exported report only; the original picture stays in the `.pyreport` (see [Pictures](pictures.md#annotating)).

## Recovery

Every few minutes (setting `autosave_minutes`) PyReport snapshots unsaved work. If PyReport or the computer stops unexpectedly, the next start offers to **restore** it (*Yes*), keep it for later (*No*) or throw it away (*Discard*). A restored report is unsaved until you save it.

Saving itself is safe too: the new file is written next to the old one, checked, and only then swapped in. On network shares that forbid replacing files, the file is overwritten in place, with the backup kept first.

## The self-test

**Help ▸ Run self-test**, or `PyReport.exe --self-test [--report FILE] [--python EXE]` (from source: `python -m pyreport --self-test`), checks this installation:

| Check | Tests |
|---|---|
| packages | The libraries PyReport needs are there |
| document format | A sample report survives Markdown and saving/loading |
| editor page | The editor loads in QtWebEngine, offline |
| python kernel | Code runs in your Python (the one given, the one in the settings, or the first one found); *skipped* if there is none |
| docx export | A report is exported through the sample template, with captions and equations |
| sheet figures | An Excel workbook is read and drawn |
| pictures | An annotation is drawn |
| word and excel | Whether Word and Excel are available (optional: *skipped* if not) |
| trust store | The trust store works, and where the user data is |

The result is `RESULT: OK` or `RESULT: FAILED` with the error. *Copy report* puts it on the clipboard for a bug report.

## Common problems

| Problem | Try |
|---|---|
| "Choose Python" keeps coming back, or code does not start | Kernel ▸ Choose Python… and pick an installed Python 3.9 or newer; the dialog checks it. Then Kernel ▸ Restart |
| `ModuleNotFoundError` in a code block | Install the package into *your* Python: `"C:\path\to\python.exe" -m pip install numpy` |
| Code runs forever | Kernel ▸ Interrupt (Ctrl+Shift+C), then Restart if needed |
| A field stays grey | The code it depends on changed: run the code (F5) and update fields (F9) |
| The PDF export fails | Word must be installed; close any Word dialog that is waiting; the DOCX is still written |
| An Excel chart shows a placeholder | Excel draws Excel charts; without Excel only the placeholder is available |
| A sheet figure warns about missing values | Open the workbook (Edit workbook), recalculate, save |
| The export lists a missing style | Add the style to the template, or choose another one in the template profile |
| The report looks different after a crash | Open the `.bak` next to the file, or accept the recovery offer at the next start |

## Logs

PyReport writes a log to the `logs` folder of its user data (see above). It records starts, saves, exports (with the export log), kernel problems and errors. Attach it to bug reports together with the self-test report.
