"""PyInstaller entry point for the console helper (started hidden by PyReport).

    pyreport-helper word_pdf <input.docx> <output.pdf> [--no-save-docx]
    pyreport-helper excel_charts <workbook.xlsx> <output folder>

Word and Excel are driven from a separate process so a stuck Office dialog
never freezes the window; errors are reported on stderr, which a windowed
executable does not have, hence this small console program.
"""

import sys

from pyreport.export.helper import main

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
