"""PySheet — a Python-native spreadsheet application.

The top-level package must stay import-light: the calculation kernel
(``pysheet.kernel``) is loaded inside user-selected external Python
environments that do not have PySide6 or the rest of the application.
"""

__version__ = "1.4.0"
