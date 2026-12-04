"""Set up nbreport on this computer from the kit (see SETUP.md).

    python setup_nbreport.py                       # environment in %USERPROFILE%\\nbreport-env, from the internet
    python setup_nbreport.py --global              # no separate environment: into the Python running this script
    python setup_nbreport.py --global --editable   # the same, using the kit's python/ folder in place
    python setup_nbreport.py --wheels wheelhouse   # offline: install only from a folder of wheels
    python setup_nbreport.py --make-wheels wheelhouse   # on a computer WITH internet: download everything needed

What it does:
1. checks the Python (3.11 or newer, 64-bit)
2. creates a virtual environment (``--venv``, default ``%USERPROFILE%\\nbreport-env``), or with
   ``--global`` uses the Python that runs this script (your normal Python: no environment to select)
3. installs the four packages from ``python/`` into it: pyshared, pysheet, pyreport, nbreport
   (and their dependencies: PySide6, pandas, matplotlib, python-docx, openpyxl, ipykernel, ...)
4. checks that nbreport imports and runs
5. installs the VS Code extension (``nbreport-references-*.vsix``) with VS Code's ``code`` command
6. prints the Python to choose in VS Code and how to start a first report

Run it again at any time: it reuses the environment and reinstalls the packages (e.g. after updating the kit).
"""

from __future__ import annotations

import argparse
import glob
import os
import platform
import shutil
import subprocess
import sys
import venv

KIT = os.path.dirname(os.path.abspath(__file__))
PACKAGES = ["shared", "pysheet", "pyreport", "nbreport"]   # in dependency order


def say(text: str) -> None:
    print(text, flush=True)


def run(cmd, **kw) -> None:
    say("  > " + " ".join('"%s"' % c if " " in c else c for c in cmd))
    res = subprocess.run(cmd, **kw)
    if res.returncode != 0:
        raise SystemExit("\nFailed (exit code %d). See the messages above; SETUP.md has a troubleshooting section."
                         % res.returncode)


def venv_python(folder: str) -> str:
    return os.path.join(folder, "Scripts", "python.exe") if os.name == "nt" else os.path.join(folder, "bin", "python")


def package_paths():
    paths = [os.path.join(KIT, "python", p) for p in PACKAGES]
    missing = [p for p in paths if not os.path.isfile(os.path.join(p, "pyproject.toml"))]
    if missing:
        raise SystemExit("The kit is incomplete, missing: %s" % ", ".join(missing))
    return paths


def code_cli():
    found = shutil.which("code")
    if found:
        return found
    for base in (os.environ.get("ProgramFiles", r"C:\Program Files"),
                 os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs")):
        cand = os.path.join(base, "Microsoft VS Code", "bin", "code.cmd")
        if os.path.isfile(cand):
            return cand
    return None


def restore_js() -> int:
    """The mail-safe kit ships JavaScript as readable text (foo.js.txt); rename it back to foo.js.

    Gmail and similar block .js attachments, so the kit carries the VS Code
    extension and PyReport's editor page this way.  A .js.txt file is plain,
    unchanged JavaScript, so this just renames it before the packages install.
    """
    count = 0
    for dirpath, _dirs, files in os.walk(os.path.join(KIT, "python")):
        for f in files:
            if f.endswith(".js.txt"):
                src = os.path.join(dirpath, f)
                os.replace(src, src[:-4])
                count += 1
    if count:
        say("Restored %d JavaScript file(s) that travelled as text (mail-safe kit)." % count)
    return count


def check_python() -> None:
    if sys.version_info < (3, 11):
        raise SystemExit("nbreport needs Python 3.11 or newer; this is %s. Install it from python.org." % platform.python_version())
    if platform.architecture()[0] != "64bit":
        raise SystemExit("nbreport needs a 64-bit Python (PySide6 has no 32-bit version).")
    say("Python %s at %s: fine" % (platform.python_version(), sys.executable))


def make_wheels(target: str) -> None:
    """Download wheels for the four packages and everything they need, for an offline installation."""
    target = os.path.abspath(target)
    os.makedirs(target, exist_ok=True)
    say("Downloading and building wheels into %s (needs internet) ..." % target)
    run([sys.executable, "-m", "pip", "wheel", "--wheel-dir", target] + package_paths())
    say("\nDone. Copy the kit together with %s to the offline computer and run there:\n"
        "  python setup_nbreport.py --wheels %s" % (target, os.path.basename(target)))


def install_extension(py: str, skip: bool) -> None:
    if skip:
        say("Skipping the VS Code extension (--no-extension).")
        return
    if code_cli() is None:
        say("VS Code's 'code' command was not found, so the live-reference extension was not installed.\n"
            "  Install VS Code and its 'code' command, then run:  \"%s\" -m nbreport install-extension" % py)
        return
    vsix = sorted(glob.glob(os.path.join(KIT, "nbreport-references-*.vsix")))
    ext_src = os.path.join(KIT, "python", "nbreport", "vscode-extension")
    env = {k: v for k, v in os.environ.items() if k != "ELECTRON_RUN_AS_NODE"}
    if vsix:                                                        # full kit: a ready .vsix
        run([py, "-m", "nbreport", "install-extension", "--vsix", vsix[-1]], env=env)
    elif os.path.isfile(os.path.join(ext_src, "package.json")):    # mail-safe kit: build from the source
        run([py, "-m", "nbreport", "install-extension", "--ext-dir", ext_src], env=env)
    else:
        say("No VS Code extension in the kit; skipping it.")


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--venv", default=os.path.join(os.path.expanduser("~"), "nbreport-env"),
                   help="where the environment goes (default: %(default)s)")
    p.add_argument("--wheels", help="install only from this folder of wheels (offline)")
    p.add_argument("--make-wheels", metavar="FOLDER", help="only download wheels for an offline installation")
    p.add_argument("--global", dest="use_global", action="store_true",
                   help="install into the Python that runs this script (%s) instead of a separate environment"
                        % sys.executable)
    p.add_argument("--user", action="store_true",
                   help="with --global: install into your user site-packages (when the Python folder is not writable)")
    p.add_argument("--editable", action="store_true",
                   help="install the packages in editable mode: changes in the kit's python/ folder take effect "
                        "without installing again (keep the kit folder where it is)")
    p.add_argument("--no-extension", action="store_true", help="do not install the VS Code extension")
    a = p.parse_args(argv)
    if a.user and not a.use_global:
        p.error("--user only goes with --global")

    check_python()
    restore_js()                       # mail-safe kit: JavaScript travelled as .js.txt
    if a.make_wheels:
        make_wheels(a.make_wheels)
        return 0
    paths = package_paths()

    if a.use_global:
        py = sys.executable
        say("Installing into this Python, without a separate environment: %s" % py)
        if sys.prefix != sys.base_prefix:
            say("  (this Python is itself a virtual environment: %s)" % sys.prefix)
    else:
        env_dir = os.path.abspath(a.venv)
        py = venv_python(env_dir)
        if os.path.isfile(py):
            say("Using the existing environment %s" % env_dir)
        else:
            say("Creating the environment %s ..." % env_dir)
            venv.create(env_dir, with_pip=True)

    say("Installing nbreport and what it needs ...")
    cmd = [py, "-m", "pip", "install", "--upgrade"]
    if a.user:
        cmd.append("--user")
    if a.wheels:
        cmd += ["--no-index", "--find-links", os.path.abspath(a.wheels)]
    if a.editable:
        for path in paths:
            cmd += ["-e", path]
    else:
        cmd += paths
    run(cmd)

    say("Checking the installation ...")
    run([py, "-c", "import nbreport, pyreport, PySide6, docx, openpyxl, ipykernel; "
                   "print('nbreport', nbreport.__version__, '/ pyreport', pyreport.__version__, ': imports fine')"])
    run([py, "-m", "nbreport", "--help"], stdout=subprocess.DEVNULL)

    install_extension(py, a.no_extension)

    say("\n" + "=" * 70)
    say("nbreport is set up.\n")
    if a.use_global:
        say("nbreport is in your normal Python, so any notebook with that kernel can use it:\n  %s\n" % py)
        say("Existing reports made with the old environment: point them at this Python once with\n"
            "  \"%s\" -m nbreport vscode <report folder>\n" % py)
    else:
        say("Python for VS Code (Select Kernel > Python Environments, if it is not offered):\n  %s\n" % py)
    say("Start a report:\n  \"%s\" -m nbreport new %%USERPROFILE%%\\Documents\\reports\\my-first-report" % py)
    say("  (in PowerShell: & \"%s\" -m nbreport new $env:USERPROFILE\\Documents\\reports\\my-first-report)" % py)
    say("then open that folder in VS Code (File > Open Folder) and open report.ipynb.")
    say("Restart VS Code once so the extension is loaded.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
