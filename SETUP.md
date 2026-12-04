# Setting up nbreport on a new computer

nbreport makes measurement reports as Jupyter notebooks in VS Code and exports them to your company's Word template (and to PDF through Word). This guide takes a new Windows computer from nothing to a first exported report, in about 15 minutes. Most of that is waiting for downloads.

## What is in the kit

```
nbreport-kit/
    SETUP.md                          this guide
    CODE-GUIDE.md                     how all the code works
    README.md                         short overview
    setup_nbreport.py                 the setup script (Python)
    nbreport-references-0.4.0.vsix    the VS Code extension (live figure/table numbers)
    python/
        shared/      pyshared: the core shared with PySheet and PyReport
        pysheet/     PySheet's workbook model (reads .pysheet workbooks)
        pyreport/    PyReport: Markdown parser, Word export, annotation editor, sheets, measurement tables
        nbreport/    nbreport itself, the extension's source and a demo report
```

The kit contains no programs or batch files: everything is Python source and one `.vsix` (a zip archive VS Code installs).

## 1. Install the programs it needs

| Program | Why | Where |
|---|---|---|
| **Python 3.11 or newer, 64-bit** | Runs nbreport and your notebook code | python.org ▸ Downloads ▸ Windows installer (64-bit). In the installer, tick **Add python.exe to PATH**. |
| **Visual Studio Code** | Where you write the reports | code.visualstudio.com. In the installer, keep **Add to PATH** ticked (this gives the `code` command). |
| VS Code extensions **Python** and **Jupyter** (both by Microsoft) | Notebooks and kernels in VS Code | In VS Code: Extensions view (**Ctrl+Shift+X**), search *Python* and *Jupyter*, click *Install* |
| Microsoft **Word** (optional) | PDF export, and updating fields | Your Office installation |
| Microsoft **Excel** (optional) | Pictures of Excel charts in the report | Your Office installation |

Check Python in a new PowerShell window:

```powershell
python --version
```

It should say `Python 3.11` or newer. If it opens the Microsoft Store instead, the Python installer's *Add to PATH* box was not ticked: run the installer again and choose *Modify*.

## 2. Run the setup script

Unzip the kit anywhere, e.g. `C:\Users\<you>\Downloads\nbreport-kit`. Then in PowerShell:

```powershell
cd $env:USERPROFILE\Downloads\nbreport-kit
python setup_nbreport.py
```

The script:

1. checks the Python
2. creates an environment in `%USERPROFILE%\nbreport-env` (or, with `--global`, uses your normal Python, see below)
3. installs the four packages and everything they need (PySide6, pandas, matplotlib, python-docx, openpyxl, ipykernel, …). A few hundred MB is downloaded the first time.
4. checks that everything imports
5. installs the VS Code extension
6. prints the Python to use in VS Code, for example `C:\Users\you\nbreport-env\Scripts\python.exe`

Options:

| Option | Does |
|---|---|
| `--global` | No separate environment: install into the Python you ran the script with (your normal Python) |
| `--global --user` | The same, into your user folder, when the Python folder is not writable |
| `--editable` | Use the kit's `python\` folder in place: changes there take effect without running the script again (keep the kit folder where it is) |
| `--venv D:\envs\nbreport` | Put the environment somewhere else |
| `--no-extension` | Skip the VS Code extension |
| `--make-wheels FOLDER` | Download everything into a folder, for an offline computer (see below) |
| `--wheels FOLDER` | Install only from that folder (no internet used) |

Run the script again after updating the kit: it reuses the environment and updates the packages.

### Using your normal Python instead of an environment

```powershell
python setup_nbreport.py --global
```

installs nbreport and what it needs (PySide6, pandas, matplotlib, …) into the Python that `python` starts, so there is no `nbreport-env` to select: every notebook that uses your normal Python kernel can `import nbreport`, and the commands are simply `python -m nbreport …`. In VS Code choose that Python under **Select Kernel ▸ Python Environments** (it is usually listed as *Global Env* or by its version).

Things to know:

- New reports (`python -m nbreport new …`) and `python -m nbreport vscode <folder>` write the Python that runs them into the report's `.vscode\settings.json`, so run them with your normal Python.
- Reports made earlier with `nbreport-env` still point at it: run `python -m nbreport vscode <report folder>` once for each, then you can delete `%USERPROFILE%\nbreport-env`.
- nbreport's packages then share your Python with everything else you installed. If pip reports a version conflict with another package, the separate environment (the default) avoids that.
- If pip says it has no permission to write to the Python folder (Python installed "for all users"), add `--user`.

### A computer without internet

On a computer **with** internet (the same Windows and Python version), run:

```powershell
python setup_nbreport.py --make-wheels wheelhouse
```

Copy the kit folder, including the new `wheelhouse` folder, to the offline computer, and run:

```powershell
python setup_nbreport.py --wheels wheelhouse
```

The VS Code *Python* and *Jupyter* extensions also come from the internet. To install them offline, download their `.vsix` files on the online computer from the Marketplace website, then on the offline computer use the Extensions view's **… menu ▸ Install from VSIX…**.

## 3. Restart VS Code

Close every VS Code window and start it again, so the extension is loaded. To check, open the Extensions view: **nbreport references** should be listed and enabled.

If the setup script said it could not find the `code` command, install the extension by hand: Extensions view ▸ **… menu ▸ Install from VSIX…** ▸ choose `nbreport-references-0.4.0.vsix` from the kit.

## 4. The Word template

The export fills in your company's Word template. It uses **template profiles**, small JSON files that say which content controls hold the title, document number and so on. They live in `%APPDATA%\PyReport\templates`.

You can get one in any of these ways:

- **Make one from a Word document** (the easiest): write `{{title}}`, `{{docno}}`, `{{body}}` … into your company template or a finished report, then run

  ```powershell
  python -m nbreport template "C:\Templates\Company report.docx" --name company --default
  ```

  It also writes a check document that shows every report element in your template. See `WORD-TEMPLATES.md`.
- **Copy** the profiles from another computer: copy everything in `%APPDATA%\PyReport\templates` from there, including the `.dotx` files, or fix the template path in each `.json` afterwards.
- **Create one** with PyReport, which the kit installs too:

  ```powershell
  & $env:USERPROFILE\nbreport-env\Scripts\python.exe -m pyreport
  ```

  In PyReport, use **File ▸ Template profiles… ▸ New from a template…** to choose your `.dotx`, or **Create the sample template** to try things out.

With no profile at all, the export uses PyReport's sample template. With several profiles, add `template: <profile name>` to the report's front matter (the raw cell at the top).

## 5. Your first report

```powershell
& $env:USERPROFILE\nbreport-env\Scripts\python.exe -m nbreport new $env:USERPROFILE\Documents\reports\first-report
code $env:USERPROFILE\Documents\reports\first-report
```

1. When VS Code asks, answer **Yes, I trust the authors**. The extension and the tasks only work in trusted folders.
2. Open `report.ipynb`. Click **Select Kernel ▸ Python Environments** and choose `nbreport-env`. The report's settings point VS Code at it, so it is usually listed first, often marked *Recommended*.
3. Run the first cell (imports) with **Shift+Enter**.
4. Take a screenshot (**Win+Shift+S**) and run the `picture("setup")` cell. The picture is saved in `images\` and shown.
5. Click **Run All**, then **save (Ctrl+S)**, then press **Ctrl+Shift+B**. `report.docx` appears next to the notebook.

**The feature tour** is a report that uses and explains every feature (contents and lists, pictures, grids, tables, Excel, measurement tables, equations, citations, appendices, templates):

```powershell
& $env:USERPROFILE\nbreport-env\Scripts\python.exe -m nbreport tour $env:USERPROFILE\Documents\reports\nbreport-tour
code $env:USERPROFILE\Documents\reports\nbreport-tour
```

It runs as it is (its pictures and data are created with it): open `report.ipynb`, **Run All**, save, **Ctrl+Shift+B**.

A complete example with outputs is in `python\nbreport\examples\amplifier-test`. Point it at your Python first:

```powershell
& $env:USERPROFILE\nbreport-env\Scripts\python.exe -m nbreport vscode python\nbreport\examples\amplifier-test
```

`python\nbreport\README.md` describes every feature: pictures, annotation, data files, measurement tables, Excel ranges, export, packing.

## 6. Moving reports between computers

A report is a folder. Move or copy the whole folder, or pack it into one file:

```powershell
& $env:USERPROFILE\nbreport-env\Scripts\python.exe -m nbreport pack  C:\path\to\report-folder
& $env:USERPROFILE\nbreport-env\Scripts\python.exe -m nbreport unpack C:\path\to\report-folder.nbz
```

`unpack` points the report at the Python on the computer you unpack it on. For a folder you copied by hand, run `python -m nbreport vscode <folder>` once.

## Troubleshooting

| Problem | Do |
|---|---|
| `python` opens the Microsoft Store | Reinstall Python with **Add python.exe to PATH**, or use the full path `C:\Users\<you>\AppData\Local\Programs\Python\Python3xx\python.exe` |
| pip fails with a network or proxy error | Your network blocks pip: use the offline route (`--make-wheels` on another computer), or set the proxy: `$env:HTTPS_PROXY = "http://proxy:port"` |
| `nbreport-env` is not offered as a kernel | Open the **report folder itself** in VS Code (not a folder above it); or **Ctrl+Shift+P ▸ Python: Select Interpreter ▸ Enter interpreter path…** and paste the path the setup script printed |
| `ModuleNotFoundError: nbreport` in a cell | The notebook uses another Python: select the `nbreport-env` kernel (or, after `--global`, your normal Python) |
| References show as `@fig:x`, not "Figure 1" | Restart VS Code; check that the folder is trusted (**Ctrl+Shift+P ▸ Workspaces: Manage Workspace Trust**) and that the extension is enabled |
| Ctrl+Shift+B says there is no build task | VS Code has a folder above the report open: open the report folder itself |
| The PDF export fails | Word must be installed; close any Word dialog that is waiting |
| The annotation window does not appear | It may be behind VS Code: check the taskbar. The cell runs until the window closes |
| Export: "several template profiles exist" | Add `template: <name>` to the front matter, or use `export_report(profile="<name>")` |

## Uninstalling

- Delete the folder `%USERPROFILE%\nbreport-env`. After `--global`: `python -m pip uninstall nbreport pyreport pysheet pyshared`.
- In VS Code, uninstall **nbreport references** in the Extensions view.
- Optionally delete `%APPDATA%\PyReport`, which holds the template profiles and PyReport's settings.

Your reports are not touched.
