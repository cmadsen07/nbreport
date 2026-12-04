"""Shared core for PySheet and PyReport.

Sub-packages:

* ``kernel``      – code that also runs inside worker processes in a
                    user-selected Python (framing, value encoding, plotting,
                    completion, CSV reading, code compilation, worker host)
* ``runtime``     – interpreter resolution and worker process management
* ``security``    – trusted-document store
* ``persistence`` – safe ZIP container reading and atomic writing
* ``app``         – per-application paths, settings, logging, recovery
* ``gui``         – Qt helpers (LaTeX rendering)

This module must stay import-light: it is shipped to external interpreters.
"""

__version__ = "0.1.0"
