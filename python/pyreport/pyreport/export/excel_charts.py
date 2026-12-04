"""Pictures of the charts in an .xlsx, drawn by Excel itself (SPEC §9), in a helper process.

    python -m pyreport.export.excel_charts <workbook.xlsx> <output folder>

openpyxl reads the cells but cannot draw charts, so PyReport asks a private,
invisible Excel to export each chart object as PNG.  The files are named
``<sheet>-<n>.png``: the worksheet's position (1-based, chart sheets not
counted) and the chart's position on it, the order openpyxl lists them in.
The workbook is opened read-only and never recalculated or saved.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from typing import Dict, Optional

XL_CALCULATION_MANUAL = -4135


class ExcelError(RuntimeError):
    pass


def excel_available() -> bool:
    if sys.platform != "win32":
        return False
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, r"Excel.Application\CurVer"):
            pass
    except OSError:
        return False
    try:
        import win32com.client  # noqa: F401
    except ImportError:
        return False
    return True


def export(xlsx_path: str, out_dir: str) -> int:
    """Run in the helper process; returns the number of pictures written."""
    import pythoncom
    import win32com.client

    pythoncom.CoInitialize()
    excel = None
    book = None
    count = 0
    try:
        excel = win32com.client.DispatchEx("Excel.Application")
        excel.Visible = False
        excel.DisplayAlerts = False
        excel.ScreenUpdating = False
        try:
            excel.AskToUpdateLinks = False
            excel.EnableEvents = False
        except Exception:
            pass
        book = excel.Workbooks.Open(os.path.abspath(xlsx_path), UpdateLinks=0, ReadOnly=True, AddToMru=False)
        try:
            excel.Calculation = XL_CALCULATION_MANUAL  # values as saved: PyReport never recalculates
        except Exception:
            pass
        for si in range(1, book.Worksheets.Count + 1):
            ws = book.Worksheets(si)
            objs = ws.ChartObjects()
            for k in range(1, objs.Count + 1):
                target = os.path.join(out_dir, "%d-%d.png" % (si, k))
                objs(k).Chart.Export(target, "PNG")
                if os.path.isfile(target):
                    count += 1
    finally:
        if book is not None:
            try:
                book.Close(False)
            except Exception:
                pass
        if excel is not None:
            try:
                excel.Quit()
            except Exception:
                pass
        pythoncom.CoUninitialize()
    return count


def export_in_helper(data: bytes, timeout: float = 120.0, python: Optional[str] = None) -> Dict[str, bytes]:
    """Chart pictures of an .xlsx given as bytes: {"<sheet>-<n>": PNG} (raises ExcelError)."""
    with tempfile.TemporaryDirectory(prefix="pyreport-charts-") as tmp:
        src = os.path.join(tmp, "workbook.xlsx")
        out = os.path.join(tmp, "charts")
        os.mkdir(out)
        with open(src, "wb") as fh:
            fh.write(data)
        from .helper import command, environment

        cmd = command("excel_charts", [src, out], python)
        kwargs = {"creationflags": 0x08000000} if sys.platform == "win32" else {}
        env = environment()
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env, **kwargs)
        except subprocess.TimeoutExpired:
            raise ExcelError("Excel did not finish within %d s" % timeout) from None
        except OSError as exc:
            raise ExcelError("cannot start the Excel helper: %s" % exc) from None
        if res.returncode != 0:
            lines = [line for line in (res.stderr or "").strip().splitlines() if line.strip()]
            raise ExcelError(lines[-1] if lines else "Excel failed (exit code %d)" % res.returncode)
        pictures = {}
        for name in os.listdir(out):
            if name.endswith(".png"):
                with open(os.path.join(out, name), "rb") as fh:
                    pictures[name[:-4]] = fh.read()
        return pictures


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) != 2:
        print("usage: python -m pyreport.export.excel_charts <workbook.xlsx> <output folder>", file=sys.stderr)
        return 2
    try:
        export(argv[0], argv[1])
    except Exception as exc:  # report the COM error text to the parent
        print("Excel could not export the charts: %s" % exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
