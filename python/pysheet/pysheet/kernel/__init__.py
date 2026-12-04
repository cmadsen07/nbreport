"""Calculation kernel.

Everything in this package is executed both by the desktop application and
inside worker processes that may run in a *different*, user-selected Python
environment.  Constraints:

* standard library only; NumPy and Pandas are optional (imported lazily);
* compatible with Python 3.9+ (no ``match``, no runtime ``X | Y`` unions);
* never imports PySide6 or other ``pysheet`` sub-packages;
* may import ``pyshared.kernel`` (shipped next to it to external interpreters).
"""

import os as _os

from pyshared.kernel.codeexec import register_kernel_dir as _register

KERNEL_PROTOCOL_VERSION = 1

# Frames of this package are kernel internals, hidden from user tracebacks.
_register(_os.path.dirname(_os.path.abspath(__file__)))
