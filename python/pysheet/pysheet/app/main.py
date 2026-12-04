"""Application entry point.

``python -m pysheet [workbook.pysheet | data.csv]``
``python -m pysheet --self-test [--report FILE]``

In a frozen (portable) build the same executable doubles as the bundled
Python kernel when called with ``--kernel-worker <role>`` (the build also
ships a separate console-subsystem ``pysheet-kernel`` executable, which the
application prefers).
"""

from __future__ import annotations

import multiprocessing
import os
import sys


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "--kernel-worker":
        from pysheet.kernel.worker_main import main as worker_main

        return worker_main(argv[1:])
    multiprocessing.freeze_support()
    if "--self-test" in argv:
        from pysheet.app.selftest import main as selftest_main

        return selftest_main(argv)

    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication

    from pysheet import __version__
    from pysheet.app.logs import log, setup_logging
    from pysheet.gui.main_window import MainWindow

    setup_logging()
    log.info("PySheet %s starting (frozen=%s)", __version__, getattr(sys, "frozen", False))
    app = QApplication(sys.argv[:1])
    app.setApplicationName("PySheet")
    app.setApplicationVersion(__version__)
    app.setOrganizationName("PySheet")
    icon = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "resources", "pysheet.png")
    if os.path.exists(icon):
        app.setWindowIcon(QIcon(icon))
    window = MainWindow()

    def excepthook(exc_type, exc, tb):
        if issubclass(exc_type, KeyboardInterrupt):
            return sys.__excepthook__(exc_type, exc, tb)
        try:
            window.handle_exception(exc_type, exc, tb)
        except Exception:
            sys.__excepthook__(exc_type, exc, tb)

    sys.excepthook = excepthook
    window.show()
    paths = [a for a in argv if not a.startswith("-")]
    if paths:
        target = paths[0]
        if target.lower().endswith(".pysheet"):
            window.open_path(target)
        else:
            window.import_csv(target)
    code = app.exec()
    log.info("exit code %s", code)
    return code


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
