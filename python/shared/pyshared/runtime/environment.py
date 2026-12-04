"""Python environment selection for application kernels.

Resolution order for the interpreter that runs document code:

1. the document's ``python_executable`` setting (per-file override),
2. the global ``python_executable`` application setting,
3. the *bundled fallback*: the application's own interpreter (optional).

Each application describes its kernel with a :class:`KernelSpec`.

The fallback runs the kernel inside the application's runtime: it provides
the standard library plus whatever the application itself ships (in the
portable build: NumPy, Pandas, Matplotlib), but packages cannot be installed
into it.  An external environment (venv / conda / system Python 3.9+) is the
intended way to use other packages.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

MIN_VERSION = (3, 9)


@dataclass(frozen=True)
class KernelSpec:
    """How an application starts its kernel.

    * ``bootstrap``   – ``python -c`` code; receives the search path(s) joined
      with ``os.pathsep`` as ``sys.argv[1]`` and the role as ``sys.argv[2:]``
    * ``packages``    – top-level packages the kernel imports (e.g.
      ``("pysheet", "pyshared")``); their parent folders form the search path
    * ``kernel_exe``  – frozen builds: name of the bundled kernel executable
    * ``worker_flag`` – frozen builds without that executable: the app's own
      executable is started with this flag
    * ``app_name``    – shown in labels and hints
    """

    bootstrap: str
    packages: Tuple[str, ...]
    kernel_exe: str
    app_name: str
    worker_flag: str = "--kernel-worker"
    min_version: Tuple[int, int] = MIN_VERSION
    probe_packages: Tuple[str, ...] = ("numpy", "pandas", "matplotlib", "scipy", "sympy")
    environment_hint: str = "Python ▸ Environment…"


def _frozen_dir() -> str:
    return getattr(sys, "_MEIPASS", None) or os.path.dirname(os.path.abspath(sys.executable))


def kernel_search_path(spec: KernelSpec) -> str:
    """Folders (joined with ``os.pathsep``) holding the kernel packages for external envs.

    In a frozen build the application's modules live inside an archive, so the
    kernel sources are shipped as plain files under ``kernel_src``.
    """
    if getattr(sys, "frozen", False):
        for base in (_frozen_dir(), os.path.dirname(os.path.abspath(sys.executable))):
            candidate = os.path.join(base, "kernel_src")
            if os.path.isdir(candidate):
                return candidate
    import importlib

    out: List[str] = []
    for name in spec.packages:
        module = importlib.import_module(name)
        location = os.path.abspath(module.__file__)
        # a package's __file__ is <parent>/<name>/__init__.py; a module's is <parent>/<name>.py
        parent = os.path.dirname(os.path.dirname(location)) if hasattr(module, "__path__") else os.path.dirname(location)
        if parent not in out:
            out.append(parent)
    return os.pathsep.join(out)


def bundled_worker_command(spec: KernelSpec, role: str) -> List[str]:
    if getattr(sys, "frozen", False):
        kernel = os.path.join(os.path.dirname(os.path.abspath(sys.executable)), spec.kernel_exe)
        if os.path.isfile(kernel):
            return [kernel, role]
        return [sys.executable, spec.worker_flag, role]
    return [sys.executable, "-c", spec.bootstrap, kernel_search_path(spec), role]


@dataclass
class PythonEnvironment:
    executable: Optional[str]  # None = bundled fallback
    source: str = "bundled"    # document | global | bundled (PySheet: "workbook" for the per-file setting)
    spec: Optional[KernelSpec] = field(default=None, compare=False, repr=False)

    @property
    def is_bundled(self) -> bool:
        return self.executable is None

    @property
    def label(self) -> str:
        if self.is_bundled:
            return "Bundled Python %d.%d" % sys.version_info[:2]
        return self.executable

    def worker_command(self, role: str = "session") -> List[str]:
        if self.spec is None:
            raise ValueError("PythonEnvironment has no KernelSpec")
        if self.is_bundled:
            return bundled_worker_command(self.spec, role)
        return [self.executable, "-c", self.spec.bootstrap, kernel_search_path(self.spec), role]


def resolve_environment(spec: KernelSpec, document_setting: Optional[str], global_setting: Optional[str],
                        document_source: str = "document", allow_bundled: bool = True) -> PythonEnvironment:
    """Per-document override, then the global setting, then the bundled fallback.

    With ``allow_bundled=False`` (an app that always uses the user's own
    Python) a missing setting gives an environment with ``executable=None``
    and ``source="unset"``; the caller asks the user to choose one.
    """
    if document_setting:
        return PythonEnvironment(normalise_executable(document_setting), document_source, spec)
    if global_setting:
        return PythonEnvironment(normalise_executable(global_setting), "global", spec)
    return PythonEnvironment(None, "bundled" if allow_bundled else "unset", spec)


def normalise_executable(path: str) -> str:
    """Accept an interpreter path or an environment directory."""
    path = os.path.expanduser(path.strip().strip('"'))
    if os.path.isdir(path):
        candidates = (
            ["python.exe", os.path.join("Scripts", "python.exe")] if sys.platform == "win32"
            else [os.path.join("bin", "python3"), os.path.join("bin", "python")]
        )
        for c in candidates:
            p = os.path.join(path, c)
            if os.path.isfile(p):
                return p
    found = shutil.which(path) if not os.path.isabs(path) else None
    return found or path


@dataclass
class ProbeResult:
    ok: bool
    executable: str
    version: Optional[str] = None
    packages: Dict[str, Optional[str]] = field(default_factory=dict)
    error: Optional[str] = None


def _probe_code(min_version: Tuple[int, int], packages: Sequence[str]) -> str:
    return (
        "import sys, json\n"
        "sys.path[:] = [p for p in sys.path if p not in ('', '.')]\n"
        "from importlib.metadata import version\n"
        "def v(n):\n"
        "    try: return version(n)\n"
        "    except Exception: return None\n"
        "print(json.dumps({'version': '%%d.%%d.%%d' %% sys.version_info[:3], 'ok': sys.version_info >= %r,"
        " 'packages': {n: v(n) for n in %r}}))\n" % (tuple(min_version), tuple(packages))
    )


_PROBE = _probe_code(MIN_VERSION, ("numpy", "pandas", "matplotlib", "scipy", "sympy"))


def probe(executable: str, timeout: float = 30.0, spec: Optional[KernelSpec] = None) -> ProbeResult:
    """Inspect an interpreter without running document code."""
    min_version = spec.min_version if spec else MIN_VERSION
    code = _probe_code(min_version, spec.probe_packages) if spec else _PROBE
    try:
        kwargs = {"creationflags": 0x08000000} if sys.platform == "win32" else {}
        out = subprocess.run([executable, "-c", code], capture_output=True, timeout=timeout, text=True, **kwargs)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return ProbeResult(False, executable, error=str(exc))
    if out.returncode != 0:
        return ProbeResult(False, executable, error=(out.stderr or out.stdout).strip()[-2000:])
    try:
        data = json.loads(out.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return ProbeResult(False, executable, error="unexpected output: %r" % out.stdout[-500:])
    if not data.get("ok"):
        return ProbeResult(False, executable, data.get("version"), data.get("packages", {}),
                           "Python %d.%d or newer is required" % tuple(min_version))
    return ProbeResult(True, executable, data.get("version"), data.get("packages", {}))


def missing_package_hint(module: str, env: PythonEnvironment) -> str:
    """Installation guidance for a ModuleNotFoundError."""
    top = module.partition(".")[0]
    if env.is_bundled:
        where = env.spec.environment_hint if env.spec else "Python ▸ Environment…"
        return (
            "Package %r is not available in the bundled Python. Select an external "
            "environment (%s) that has it installed, e.g. a venv "
            "where you ran:  pip install %s" % (top, where, top)
        )
    return "Package %r is not installed in %s. Install it with:\n    \"%s\" -m pip install %s" % (top, env.executable, env.executable, top)


def discover_interpreters(app_name: str = "this application") -> List[Dict[str, str]]:
    """Python installations found on this computer: [{"path", "label"}].

    Looks at the py launcher, PATH, the interpreter behind the current
    virtual environment, the usual Windows install folders and conda.
    Nothing is executed except ``py -0p`` (the launcher's own listing).
    """
    found: "Dict[str, str]" = {}

    def add(path: Optional[str], label: str) -> None:
        if not path:
            return
        path = os.path.normpath(os.path.expandvars(os.path.expanduser(path.strip().strip('"'))))
        if not os.path.isfile(path):
            return
        if "WindowsApps" in path and label.startswith("PATH"):
            return  # Microsoft Store placeholder, not a real interpreter
        key = os.path.normcase(os.path.realpath(path))
        if key not in found_keys:
            found_keys[key] = path
            found[path] = label

    found_keys: Dict[str, str] = {}
    exe = "python.exe" if sys.platform == "win32" else "python3"
    base = getattr(sys, "_base_executable", None)
    if not getattr(sys, "frozen", False):
        if base and os.path.normcase(base) != os.path.normcase(sys.executable):
            add(base, "Global Python %d.%d (behind the current virtual environment)" % sys.version_info[:2])
        add(sys.executable, "Python %d.%d running %s" % (sys.version_info[0], sys.version_info[1], app_name))
    if sys.platform == "win32":
        try:
            out = subprocess.run(["py", "-0p"], capture_output=True, text=True, timeout=10, creationflags=0x08000000).stdout
            for line in out.splitlines():
                parts = line.strip().split(None, 1)
                if len(parts) == 2:
                    tag, rest = parts
                    path = rest.lstrip("* ").strip()
                    add(path, "py launcher %s" % tag.replace("-V:", "").lstrip("-"))
        except (OSError, subprocess.SubprocessError):
            pass
    for name in ("python", "python3"):
        add(shutil.which(name), "PATH (%s)" % name)
    for var, label in (("VIRTUAL_ENV", "active virtual environment"), ("CONDA_PREFIX", "active conda environment")):
        root = os.environ.get(var)
        if root:
            add(os.path.join(root, "Scripts" if sys.platform == "win32" and var == "VIRTUAL_ENV" else "", exe)
                if sys.platform == "win32" else os.path.join(root, "bin", "python"), label)
    import glob

    if sys.platform == "win32":
        patterns = [r"%LOCALAPPDATA%\Programs\Python\Python3*\python.exe", r"C:\Python3*\python.exe",
                    r"%PROGRAMFILES%\Python3*\python.exe"]
        conda_roots = [r"%USERPROFILE%\miniconda3", r"%USERPROFILE%\anaconda3", r"%USERPROFILE%\miniforge3",
                       r"%USERPROFILE%\mambaforge", r"%PROGRAMDATA%\miniconda3", r"%PROGRAMDATA%\anaconda3"]
        for pat in patterns:
            for p in sorted(glob.glob(os.path.expandvars(pat)), reverse=True):
                add(p, "Python installation")
        for root in conda_roots:
            root = os.path.expandvars(root)
            add(os.path.join(root, "python.exe"), "conda base")
            for p in sorted(glob.glob(os.path.join(root, "envs", "*", "python.exe"))):
                add(p, "conda env %s" % os.path.basename(os.path.dirname(p)))
    else:
        for p in sorted(glob.glob("/usr/bin/python3.*") + glob.glob("/usr/local/bin/python3.*"), reverse=True):
            if p[-1].isdigit():
                add(p, "system Python")
        for root in ("~/miniconda3", "~/anaconda3", "~/miniforge3"):
            add(os.path.join(os.path.expanduser(root), "bin", "python"), "conda base")
            for p in sorted(glob.glob(os.path.join(os.path.expanduser(root), "envs", "*", "bin", "python"))):
                add(p, "conda env %s" % os.path.basename(os.path.dirname(os.path.dirname(p))))
    return [{"path": p, "label": label} for p, label in found.items()]
