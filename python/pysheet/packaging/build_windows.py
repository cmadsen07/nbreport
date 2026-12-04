"""Build the portable Windows distribution of PySheet.

    py -3.12 packaging/build_windows.py --out <folder>   # venv, tests, build, self-test, zip
    python packaging/build_windows.py --no-venv --skip-tests --out <folder>   # CI: the current interpreter

Result: <out>/dist/PySheet/ (portable folder) and <out>/dist/PySheet-<version>-win64-portable.zip
Requirements (build machine only): 64-bit Python 3.11-3.13 from python.org.

Nothing is built inside the repository: the output, PyInstaller's work folder
and the build environment must be outside it (default: the system's
temporary directory).

The self-test runs the frozen app with the build interpreter hidden from PATH
(and PYTHONHOME / PYTHONPATH removed), so it must use its bundled kernel.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = os.path.dirname(ROOT)


def inside_repo(path: str) -> bool:
    path, repo = os.path.normcase(os.path.abspath(path)), os.path.normcase(REPO)
    return path == repo or path.startswith(repo + os.sep)


def run(cmd, env=None) -> None:
    print("  $ " + " ".join(cmd), flush=True)
    result = subprocess.run(cmd, cwd=ROOT, env=env)
    if result.returncode != 0:
        raise SystemExit("command failed (exit code %d): %s" % (result.returncode, " ".join(cmd)))


def build_python(no_venv: bool, out: str) -> str:
    if no_venv:
        return sys.executable
    venv = os.path.join(out, "venv")
    if not os.path.isdir(venv):
        print("== Creating build environment", flush=True)
        run([sys.executable, "-m", "venv", venv])
    py = os.path.join(venv, "Scripts", "python.exe") if os.name == "nt" else os.path.join(venv, "bin", "python")
    run([py, "-m", "pip", "install", "--upgrade", "pip"])
    # pyshared is not on PyPI: install the monorepo sibling first
    run([py, "-m", "pip", "install", "-e", os.path.join("..", "shared")])
    run([py, "-m", "pip", "install", "-e", ".[dev,build]"])
    return py


def self_test(exe: str, report: str) -> None:
    env = {k: v for k, v in os.environ.items() if k.upper() not in ("PYTHONHOME", "PYTHONPATH")}
    env["PATH"] = os.pathsep.join(p for p in env.get("PATH", "").split(os.pathsep) if "python" not in p.lower())
    print("== Self-test of the frozen build (bundled Python only)", flush=True)
    code = subprocess.call([exe, "--self-test", "--report", report], cwd=ROOT, env=env)
    if os.path.exists(report):
        with open(report, encoding="utf-8", errors="replace") as fh:
            print(fh.read())
    if code != 0:
        raise SystemExit("self-test failed (exit code %d)" % code)


def make_zip(folder: str, target: str) -> None:
    if os.path.exists(target):
        os.remove(target)
    base = os.path.dirname(folder)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as zf:
        for dirpath, _dirs, files in os.walk(folder):
            for name in files:
                path = os.path.join(dirpath, name)
                zf.write(path, os.path.relpath(path, base))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--skip-tests", action="store_true", help="do not run the test suite first")
    parser.add_argument("--no-venv", action="store_true", help="build with the current interpreter (CI)")
    parser.add_argument("--no-zip", action="store_true", help="leave only the dist/PySheet folder")
    parser.add_argument("--out", default=os.path.join(tempfile.gettempdir(), "pysheet-build"),
                        help="output folder, outside the repository (default: %(default)s)")
    args = parser.parse_args(argv)
    out = os.path.abspath(args.out)
    if inside_repo(out):
        raise SystemExit("refusing to build into %s: the output must be outside the repository (%s)" % (out, REPO))
    os.makedirs(out, exist_ok=True)

    py = build_python(args.no_venv, out)
    if not args.skip_tests:
        print("== Running tests", flush=True)
        run([py, "-m", "pytest", "-q"], env=dict(os.environ, QT_QPA_PLATFORM="offscreen"))

    print("== Building portable folder", flush=True)
    dist = os.path.join(out, "dist", "PySheet")
    shutil.rmtree(dist, ignore_errors=True)
    run([py, "-m", "PyInstaller", os.path.join("packaging", "pysheet.spec"), "--noconfirm",
         "--distpath", os.path.join(out, "dist"), "--workpath", os.path.join(out, "work")])

    exe = os.path.join(dist, "PySheet.exe" if os.name == "nt" else "PySheet")
    self_test(exe, os.path.join(out, "dist", "selftest-report.txt"))
    shutil.rmtree(os.path.join(dist, "userdata"), ignore_errors=True)

    if not args.no_zip:
        version = subprocess.check_output([py, "-c", "import pysheet; print(pysheet.__version__)"], cwd=ROOT,
                                          text=True).strip()
        target = os.path.join(out, "dist", "PySheet-%s-win64-portable.zip" % version)
        make_zip(dist, target)
        print("== Done: %s" % target, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
