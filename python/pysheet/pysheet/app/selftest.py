"""Installation self-test.

``PySheet --self-test [--report FILE]`` (or Help ▸ Run self-test) checks that
the portable installation works on this computer without a separate Python:
file format, the bundled kernel process, NumPy/Pandas/Matplotlib in the
kernel, scripts, CSV import, LaTeX rendering and the trust store.
"""

from __future__ import annotations

import os
import platform
import sys
import tempfile
import time
import traceback
from typing import Callable, List, Optional, Tuple


class _Report:
    def __init__(self) -> None:
        self.lines: List[str] = []
        self.ok = True

    def check(self, name: str, fn: Callable[[], Optional[str]]) -> None:
        t0 = time.perf_counter()
        try:
            detail = fn() or ""
            self.lines.append("PASS  %-28s %s (%.2f s)" % (name, detail, time.perf_counter() - t0))
        except Exception as exc:
            self.ok = False
            self.lines.append("FAIL  %-28s %s: %s" % (name, type(exc).__name__, exc))
            self.lines.extend("      " + l for l in traceback.format_exc().splitlines()[-6:])

    def text(self) -> str:
        return "\n".join(self.lines)


def run_self_test(environment=None, timeout: float = 90.0) -> Tuple[bool, str]:
    from pysheet import __version__

    rep = _Report()
    rep.lines.append("PySheet %s self-test on %s, %s, Python %s%s" % (
        __version__, platform.platform(), platform.machine(), platform.python_version(),
        " (portable build)" if getattr(sys, "frozen", False) else ""))
    tmp = tempfile.mkdtemp(prefix="pysheet-selftest-")

    def packages():
        out = []
        for name in ("numpy", "pandas", "matplotlib", "PySide6"):
            mod = __import__(name)
            out.append("%s %s" % (name, getattr(mod, "__version__", "?")))
        return ", ".join(out)

    def file_format():
        import numpy as np
        import pandas as pd

        from pysheet.core import commands as C
        from pysheet.core.cell import CellContent, CellType
        from pysheet.core.workbook import Workbook
        from pysheet.persistence.workbook_file import load_workbook, save_workbook

        wb = Workbook()
        sid = wb.sheets[0].id
        C.UndoStack(wb).push(C.SetContents([
            ((sid, 0, 0), CellContent(CellType.VALUE, value=1.5)),
            ((sid, 1, 0), CellContent(CellType.VALUE, value=np.arange(5.0))),
            ((sid, 2, 0), CellContent(CellType.VALUE, value=pd.DataFrame({"a": [1, 2]}))),
            ((sid, 3, 0), CellContent(CellType.FORMULA, "cell('A1') * 2")),
        ]))
        path = os.path.join(tmp, "t.pysheet")
        save_workbook(wb, path)
        wb2 = load_workbook(path)
        assert wb2.cell((sid, 0, 0)).value == 1.5
        assert list(wb2.cell((sid, 1, 0)).value) == [0, 1, 2, 3, 4]
        assert wb2.cell((sid, 2, 0)).value.shape == (2, 1)
        return "save/load ok"

    def kernel():
        from pysheet.calculation.engine import Engine
        from pysheet.core import commands as C
        from pysheet.core.cell import CellContent, CellType
        from pysheet.core.parsing import parse_input
        from pysheet.core.workbook import Workbook
        from pyshared.kernel.values import ImageValue

        wb = Workbook()
        stack = C.UndoStack(wb)
        engine = Engine(wb, stack, trusted=True)
        if environment is not None:
            engine.global_python = environment.executable
        sid = wb.sheets[0].id
        try:
            stack.push(C.SetContents([
                ((sid, 0, 0), parse_input("10")),
                ((sid, 1, 0), parse_input("=cell('A1') + 5")),
                ((sid, 2, 0), parse_input("=import numpy as np\nfloat(np.mean([1, 2, 3]))")),
                ((sid, 3, 0), parse_input("=import pandas as pd\nint(pd.Series([1, 2, 3]).sum())")),
                ((sid, 4, 0), parse_input("=from matplotlib.figure import Figure\nfig = Figure()\nfig.subplots().plot([1, 2], [3, 4])\nfig")),
                ((sid, 5, 0), CellContent(CellType.SCRIPT, "sheet['C1'] = 'script ok'")),
            ]))
            engine.initialize()
            if not engine.wait_idle(timeout):
                raise RuntimeError("calculation did not finish within %.0f s" % timeout)
            values = [wb.cell((sid, r, 0)).value for r in range(1, 4)]
            if values != [15, 2.0, 6]:
                errors = [wb.cell((sid, r, 0)).error for r in range(1, 5)]
                raise AssertionError("unexpected results %r; errors %r" % (values, errors))
            img = wb.cell((sid, 4, 0)).value
            if not isinstance(img, ImageValue):
                raise AssertionError("plot not rendered: %r %r" % (img, wb.cell((sid, 4, 0)).error))
            engine.run_script((sid, 5, 0))
            if not engine.wait_idle(timeout):
                raise RuntimeError("script did not finish")
            assert wb.cell((sid, 0, 2)).value == "script ok"
            info = engine.runtime_info or {}
            return "Python %s at %s" % (info.get("python"), info.get("executable"))
        finally:
            engine.shutdown()

    def csv_import():
        from pyshared.kernel.csvio import load_table

        path = os.path.join(tmp, "t.csv")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("f;g\n1,5;2\n")
        rows, eff = load_table(path)
        assert rows == [["f", "g"], [1.5, 2]], rows
        return "delimiter %r, decimal %r" % (eff["delimiter"], eff["decimal"])

    def latex():
        from PySide6.QtGui import QGuiApplication

        if QGuiApplication.instance() is None:
            return "skipped (no GUI application)"
        from pyshared.gui.latex import render_latex

        image, error = render_latex(r"\frac{1}{2\pi\sqrt{LC}}")
        if error or image is None or image.isNull():
            raise AssertionError(error or "no image")
        return "%dx%d px" % (image.width(), image.height())

    def trust_store():
        from pysheet.core.workbook import Workbook
        from pysheet.security.trust import TrustStore

        store = TrustStore(os.path.join(tmp, "trust.json"))
        wb = Workbook()
        store.trust(wb)
        assert TrustStore(os.path.join(tmp, "trust.json")).is_trusted(wb)
        from pysheet.app.paths import user_data_dir

        return "user data in %s" % user_data_dir()

    rep.check("packages", packages)
    rep.check("file format", file_format)
    rep.check("python kernel", kernel)
    rep.check("csv import", csv_import)
    rep.check("latex", latex)
    rep.check("trust store", trust_store)
    rep.lines.append("RESULT: %s" % ("OK" if rep.ok else "FAILED"))
    return rep.ok, rep.text()


def main(argv: List[str]) -> int:
    report_path = None
    if "--report" in argv:
        i = argv.index("--report")
        report_path = argv[i + 1] if i + 1 < len(argv) else None
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtGui import QGuiApplication

    app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])  # needed for LaTeX / QImage
    ok, text = run_self_test()
    app.processEvents()
    if report_path:
        with open(report_path, "w", encoding="utf-8") as fh:
            fh.write(text + "\n")
    if sys.stdout is not None:
        try:
            print(text)
        except Exception:
            pass
    return 0 if ok else 1
