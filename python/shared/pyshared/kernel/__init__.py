"""Kernel building blocks shared by the PySheet and PyReport kernels.

Everything in this package is executed both by the desktop applications and
inside worker processes that may run in a *different*, user-selected Python
environment.  Constraints:

* standard library only; NumPy, Pandas and Matplotlib are optional (imported lazily);
* compatible with Python 3.9+ (no ``match``, no runtime ``X | Y`` unions);
* never imports PySide6 or any package outside ``pyshared.kernel``.
"""
