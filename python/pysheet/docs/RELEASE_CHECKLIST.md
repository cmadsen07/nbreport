# Release checklist (Windows portable build)

The automated parts run in CI (`.github/workflows/build-windows.yml`) and in `packaging/build_windows.py`. The manual checks below need a **clean Windows 10/11 PC with no Python installed**. Use a standard user account, not an administrator.

## Automated

- [ ] `pytest`: all tests pass on Windows (CI).
- [ ] PyInstaller build succeeds.
- [ ] `PySheet.exe --self-test --report r.txt` exits with code 0, with the build Python removed from `PATH` (CI).

## Manual on a clean PC

1. [ ] Unzip to a path that contains spaces and non-ASCII characters (e.g. `C:\Users\<you>\Måling\PySheet test`). Start `PySheet.exe`; no console window appears.
2. [ ] Help ▸ Run self-test: all checks PASS. The kernel path shown is `...\PySheet\pysheet-kernel.exe`.
3. [ ] Import a VNA export with `;` delimiters and decimal commas. The numbers are right-aligned (they arrived as numbers).
4. [ ] Enter `=cell("B2") * 2`, press **F5**, then change B2: the result updates.
5. [ ] Insert ▸ Chart from selection, then F5; the chart appears. Change the data: the chart redraws. Open it in a window, hover for values, and zoom with a dragged rectangle.
6. [ ] Insert a button whose callback fills a range. Click it; Ctrl+Alt+Z undoes the whole run.
7. [ ] Run a long calculation (`=import time\ntime.sleep(30)`): the GUI stays responsive and **Cancel** stops it.
8. [ ] Save to a OneDrive/SharePoint-synced folder, then save again repeatedly. There are no errors and a `.bak` file exists.
9. [ ] Copy the file to another user account and open it there. The trust prompt appears, and *Keep Python disabled* leaves the cached values visible.
10. [ ] Make unsaved edits, wait 2 minutes, and kill `PySheet.exe` in Task Manager. On restart the recovery dialog offers the work, and restoring it shows the edits.
11. [ ] Python ▸ Environment: select an external Python 3.9+ (venv with `scipy`). `=import scipy; scipy.__version__` works. Remove it, and a missing-module hint appears.
12. [ ] A LaTeX cell `\frac{1}{2\pi\sqrt{LC}}` renders, and the row grows to fit.
13. [ ] Close PySheet: the `userdata\recovery` folder is empty and no `pysheet-kernel.exe` processes remain.
