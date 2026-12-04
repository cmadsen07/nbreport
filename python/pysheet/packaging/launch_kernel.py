"""PyInstaller entry point for the bundled kernel (console subsystem, no window)."""

import sys

from pysheet.kernel.worker_main import main

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
