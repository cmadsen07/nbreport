"""PyInstaller entry point for the GUI executable."""

import sys

from pysheet.app.main import main

if __name__ == "__main__":
    sys.exit(main())
