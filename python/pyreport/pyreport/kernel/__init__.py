"""PyReport's Python kernel: runs code blocks and fields in the user's own Python.

Everything in this package runs inside a worker process started with the
interpreter the user chose.  Constraints (as for ``pyshared.kernel``):

* standard library only; NumPy, Pandas and Matplotlib are optional (imported lazily);
* compatible with Python 3.9+;
* never imports PySide6 or other ``pyreport`` sub-packages (they need packages the
  user's Python may not have); ``pyshared.kernel`` is shipped next to it.
"""

import os as _os

from pyshared.kernel.codeexec import register_kernel_dir as _register

KERNEL_PROTOCOL_VERSION = 1

_register(_os.path.dirname(_os.path.abspath(__file__)))
