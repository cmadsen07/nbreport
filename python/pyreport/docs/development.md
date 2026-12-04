# For developers

## The repository

```
shared/      pyshared: the core shared with PySheet (kernel framing and host, runtime, trust, file container, settings, logs, recovery)
pysheet/     PySheet, the spreadsheet (unchanged behaviour; PyReport reads .pysheet workbooks through its headless modules)
pyreport/    PyReport
  pyreport/          the package: model/, persistence/, kernel/, app/, gui/, export/, sheets.py, pictures.py, editor_web/
  tests/             the test suite, including the user-journey suite
  docs/              this user guide (also shown by Help ▸ User guide)
  examples/          demo documents, one per milestone
  packaging/         the PyInstaller spec and build script (run by CI)
SPEC.md      the design and the milestone list
```

In the nbreport kit repository these folders (and `SPEC.md`) are under `python/`, next to `nbreport/`; `.github/workflows/build-windows.yml` is at the repository root, and the paths in the workflow start with `python/`.

`pyreport/README.md` describes the modules and the Markdown round-trip guarantee in detail.

**No executables in the repository.** Nothing that builds programs writes into the source folder: both build scripts refuse an output folder inside the repository, and the icon is drawn at build time. Portable builds are made by CI and downloaded as artifacts.

## Setting up

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -e "shared[dev]" -e "pysheet[dev]" -e "pyreport[dev]"
```

Run tests from inside each project folder (`pyreport/`, `pysheet/`, `shared/`): run from the repository root, the project folders would shadow the installed packages.

## Tests

```powershell
cd pyreport
..\.venv\Scripts\python -m pytest -q
```

About 180 tests, headless (Qt's offscreen platform), a few minutes. They cover the Markdown round trip (with Hypothesis), the file format, the kernel, numbering, export, pictures, measurement tables, sheet figures, the window and the user journeys.

Opt-in tests, skipped by default:

| Variable | Runs |
|---|---|
| `PYREPORT_TEST_WORD=1` | PDF export through Word |
| `PYREPORT_TEST_EXCEL=1` | Excel drawing chart pictures |
| `PYREPORT_TEST_PYTHON=<python.exe>` | The kernel in a bare interpreter |

### The user-journey suite

`tests/test_user_journey.py` uses PyReport the way a person does. A driver (`tests/ui.py`) operates the real main window through Qt's input events:

- **typing** reaches the TipTap editor inside QtWebEngine as key presses (Markdown shortcuts, the `/` and `@` menus, Tab through tables)
- **clicks and double-clicks** land on page elements at their screen position (double-clicks with real timing, so the page sees a genuine `dblclick`)
- **drags** pan sheet figures and draw arrows and sketches on the annotation canvas
- **menus** are opened by clicking the menu bar and the entry
- **shortcuts** (Ctrl+S, F5, Ctrl+L, …) go through Qt's shortcut handling
- **modal dialogs** are answered through their own widgets while they run: text typed into fields, boxes ticked, list entries chosen with the keyboard, buttons clicked. A dialog nobody expected fails the test instead of hanging it.

Only the operating system's file pickers are answered directly. The scenarios: writing, formatting, undo, the source view, save/new/open; code, outputs, fields and stale marks; headings, equations, labels, cross-references, contents and Problems; pasting, annotating, captions and sketches; measurement tables with PASS/FAIL and protocol mode; data files, the import wizard, code reading them, sheet figures, panning and Edit workbook; export with the sample template and the Properties dock; the user guide and the self-test; closing with unsaved changes and recovery after a crash.

```powershell
..\.venv\Scripts\python -m pytest tests/test_user_journey.py -q
```

The same tests run **in real windows** on the desktop:

```powershell
$env:PYREPORT_TEST_SCREEN = "1"; ..\.venv\Scripts\python -m pytest tests/test_user_journey.py -q
```

Add `$env:PYREPORT_TEST_SLOW = "200"` (milliseconds after each action) to watch them. Don't type or click while they run.

## The editor bundle

The editor page is built from `pyreport/pyreport/editor_web/src` with Node.js and committed as `dist/`:

```powershell
cd pyreport\pyreport\editor_web
npm ci
npm run build
```

The build fails if any bundled package has a non-permissive licence, and writes `dist/LICENSES.txt`. CI rebuilds it and checks that the committed `dist/` matches.

## Building the portable version (CI)

`.github/workflows/build-windows.yml` runs on every push to `main`, on pull requests and on version tags:

1. **test**: installs the three packages, rebuilds and compares the editor bundle, runs the shared, PyReport and PySheet tests, and PyReport's self-test from source.
2. **build**: `pyreport/packaging/build_windows.py --out <runner temp>` runs PyInstaller with `packaging/pyreport.spec`, then the frozen app's `--self-test`, and zips `PyReport/`. PySheet's portable folder is built the same way. Both are uploaded as artifacts with the self-test reports.

The portable folder contains `PyReport.exe`, `pyreport-helper.exe` (runs Word and Excel in a separate process), `_internal/` (Python, Qt, the editor page and `kernel_src/`, the kernel sources for the user's own Python), `docs/` and `portable.txt`.

## Release checklist

1. All CI jobs are green on `main`; the self-test reports say `RESULT: OK`.
2. Run the opt-in tests on a Windows machine with Office: `PYREPORT_TEST_WORD=1`, `PYREPORT_TEST_EXCEL=1`, and `PYREPORT_TEST_PYTHON` pointing at a clean python.org interpreter.
3. Run the user-journey suite on screen (`PYREPORT_TEST_SCREEN=1`).
4. Download the PyReport artifact, unzip it on a machine **without** a development setup, run `PyReport.exe --self-test`, then open each `examples/*.pyreport`, run all code, and export DOCX and PDF with the company template.
5. Check that `docs/` describes every new feature (`tests/test_docs.py` checks the links and that every menu entry is documented).
6. Set the version in `pyreport/pyreport/__init__.py`, update the README status, mark the milestone in `SPEC.md`, and tag the commit `vX.Y.Z`. CI builds the tagged artifacts.
