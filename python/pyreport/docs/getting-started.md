# Getting started

## What you need

- Windows 10 or 11 (64-bit). PyReport is developed for Windows first; most of it also runs elsewhere, but PDF export and Excel charts need Microsoft Office.
- For code blocks: your own Python (3.9 or newer; a venv, conda or the python.org installer). PyReport puts its kernel code on that Python's path when it starts it, so **nothing has to be installed into your Python** for code blocks to work. Install the packages *your* code uses (NumPy, Pandas, Matplotlib, scikit-rf, …) there as usual.
- Optional: Microsoft Word (PDF export, field updating) and Microsoft Excel (pictures of Excel charts).

## Two ways to run PyReport

**The portable build.** Unzip `PyReport-<version>-win64-portable.zip` anywhere (a USB stick works) and start `PyReport.exe` in that folder. Settings, the trust store, logs and recovery copies stay in a `userdata` folder next to it, because of the `portable.txt` file there; delete that file to use your normal user folder instead. The portable build is made by the project's continuous integration, never in the source folder.

**From the source code.** In the repository (see [For developers](development.md)):

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -e shared -e pysheet -e "pyreport[dev]"
.venv\Scripts\python -m pyreport
```

`python -m pyreport report.pyreport` opens a file directly. `python -m pyreport --version` prints the version and `python -m pyreport --self-test` checks the installation (see [Troubleshooting](troubleshooting.md#the-self-test)).

## The window

- **The document** fills the middle. It looks like a page and is edited directly: there is no separate preview.
- **Docks** (View menu), which can be moved, tabbed and closed:
  - **Outline**: headings, figures and tables; click one to jump to it
  - **Problems**: broken references, missing citations, failed code, failing measurements
  - **Properties**: title, document number, revision, author, approver, date, the revision history
  - **References**: the document's reference list (citations)
  - **Source**: the document as Markdown text, editable
  - **Console**: what code prints, and a Python prompt in the document's session
- **The status bar** shows messages and the Python kernel's state (off, starting, idle, busy).

## Your first report

1. Start PyReport. A new, untitled report opens.
2. Click into the page and type a title starting with `# ` (hash, space): it becomes a heading.
3. Press Enter and write some text. **Ctrl+B** makes text bold, **Ctrl+I** italic.
4. Type `/code` and press Enter to add a code block. Type `x = 6 * 7` and `x` on the next line, then press **Ctrl+Enter**.
   - The first time, PyReport asks which Python to use. Pick one from the list (or browse to `python.exe`) and choose whether it is for all documents or just this one.
   - Before a document's code runs for the first time, PyReport asks whether you trust it. For your own new report, answer **Yes**; the answer is remembered (see [Code and fields](code.md#trust)).
   - `42` appears under the block.
5. Press **Alt+Enter** to get a text line below the code block, type `The answer is `, press **Ctrl+Shift+F**, type `x` and Enter. The field shows `42`.
6. Save with **Ctrl+S**. The report is one `.pyreport` file; pictures, data files, workbooks and code outputs are all inside it.
7. Make the Word report with **File ▸ Export…**. If you have no template yet, PyReport offers to create a profile; *Create the sample template* gives you a company-style example to try (see [Export](export.md)).

## Choosing Python later

**Kernel ▸ Choose Python…** lists the Python installations PyReport finds (the `py` launcher, `PATH`, your virtual environments, conda, the usual install folders) and lets you browse for another. Each one is checked before it is used. You can set it for all documents or only for the open one; a document's own choice wins.
