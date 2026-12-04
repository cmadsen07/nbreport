"""Start PyReport: ``python -m pyreport [file.pyreport]`` (``--self-test [--report FILE] [--python EXE]``, ``--version``)."""

from __future__ import annotations

import os
import sys
from typing import List, Optional


def main(argv: Optional[List[str]] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--self-test" in argv:
        from pyreport.app.selftest import main as selftest_main

        return selftest_main(argv)
    if "--version" in argv:
        from pyreport import __version__

        print("PyReport %s" % __version__)
        return 0
    # QtWebEngine must not try to reach the network for anything (spell-check downloads, ...)
    os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-background-networking --disable-component-update")
    from pyreport.gui.editor_view import register_schemes

    register_schemes()  # before the QApplication exists
    from PySide6.QtWidgets import QApplication

    from pyreport.app.logs import log, setup_logging

    app = QApplication(sys.argv[:1])
    app.setApplicationName("PyReport")
    app.setOrganizationName("PyReport")
    setup_logging()
    log.info("PyReport starting")
    from pyreport.gui.main_window import MainWindow

    win = MainWindow()
    win.show()
    if argv:
        win.open_path(argv[0])
    return app.exec()
