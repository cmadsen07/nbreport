"""Python environment selection for PySheet.

Resolution order for the interpreter that runs workbook code:

1. the workbook's ``python_executable`` setting (per-workbook override),
2. the global ``python_executable`` application setting,
3. the *bundled fallback*: the application's own interpreter.

The fallback runs the kernel inside the application's runtime: it provides
the standard library plus whatever the application itself ships (in the
portable build: NumPy, Pandas, Matplotlib), but packages cannot be installed
into it.  An external environment (venv / conda / system Python 3.9+) is the
intended way to use other packages.

The mechanics live in :mod:`pyshared.runtime.environment`; this module
supplies PySheet's :data:`KERNEL_SPEC`.
"""

from __future__ import annotations

import sys
from typing import Dict, List, Optional

from pyshared.runtime import environment as _env
from pyshared.runtime.environment import (  # noqa: F401  (re-exported)
    MIN_VERSION,
    KernelSpec,
    ProbeResult,
    PythonEnvironment,
    missing_package_hint,
    normalise_executable,
)

from pysheet.kernel.worker_main import BOOTSTRAP

KERNEL_EXE = "pysheet-kernel.exe" if sys.platform == "win32" else "pysheet-kernel"

KERNEL_SPEC = KernelSpec(
    bootstrap=BOOTSTRAP,
    packages=("pysheet", "pyshared"),
    kernel_exe=KERNEL_EXE,
    app_name="PySheet",
)


def kernel_search_path() -> str:
    """Folders (``os.pathsep``-joined) with importable ``pysheet`` and ``pyshared`` packages."""
    return _env.kernel_search_path(KERNEL_SPEC)


def bundled_worker_command(role: str) -> List[str]:
    return _env.bundled_worker_command(KERNEL_SPEC, role)


def resolve_environment(workbook_setting: Optional[str], global_setting: Optional[str]) -> PythonEnvironment:
    return _env.resolve_environment(KERNEL_SPEC, workbook_setting, global_setting, document_source="workbook")


def probe(executable: str, timeout: float = 30.0) -> ProbeResult:
    """Inspect an interpreter without running workbook code."""
    return _env.probe(executable, timeout, KERNEL_SPEC)


def discover_interpreters() -> List[Dict[str, str]]:
    """Python installations found on this computer: [{"path", "label"}]."""
    return _env.discover_interpreters("PySheet")
