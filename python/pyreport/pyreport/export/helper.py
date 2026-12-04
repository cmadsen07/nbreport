"""Running the Office helpers (Word PDF, Excel charts) in a separate process.

From source the helper is ``python -m pyreport.export.<name>``; in the
portable build it is ``pyreport-helper.exe <name>`` next to PyReport.exe
(a console program started without a window, so errors reach stderr).
"""

from __future__ import annotations

import os
import sys
from typing import Dict, List, Optional

HELPERS = ("word_pdf", "excel_charts")
HELPER_EXE = "pyreport-helper.exe" if sys.platform == "win32" else "pyreport-helper"


def command(name: str, args: List[str], python: Optional[str] = None) -> List[str]:
    """The command line to run helper *name* (word_pdf or excel_charts) in its own process: python -m
    pyreport.export.NAME ..., or the bundled helper .exe in a frozen build. Word and Excel run out of process so
    a hanging Office can be killed.
    """
    if name not in HELPERS:
        raise ValueError("unknown helper %r" % name)
    if getattr(sys, "frozen", False) and python is None:
        exe = os.path.join(os.path.dirname(os.path.abspath(sys.executable)), HELPER_EXE)
        return [exe, name] + list(args)
    return [python or sys.executable, "-m", "pyreport.export." + name] + list(args)


def environment() -> Dict[str, str]:
    """The environment for a helper process; from source, this checkout is put on PYTHONPATH."""
    env = dict(os.environ)
    if not getattr(sys, "frozen", False):  # from source: make sure this checkout is importable
        root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        env["PYTHONPATH"] = root + os.pathsep + env.get("PYTHONPATH", "")
    return env


def main(argv: List[str]) -> int:
    """Entry point of the bundled helper executable: pyreport-helper word_pdf|excel_charts ARGS."""
    if not argv or argv[0] not in HELPERS:
        print("usage: pyreport-helper {%s} ..." % ",".join(HELPERS), file=sys.stderr)
        return 2
    if argv[0] == "word_pdf":
        from pyreport.export import word_pdf

        return word_pdf.main(argv[1:])
    from pyreport.export import excel_charts

    return excel_charts.main(argv[1:])
