"""Build the portable Windows distribution of PyReport (meant for CI).

    python packaging/build_windows.py --out <folder outside the repository>

Result: <out>/PyReport/ (the portable folder), <out>/selftest-report.txt and,
unless --no-zip, <out>/PyReport-<version>-win64-portable.zip.

The build never writes executables into the repository: the output folder
and PyInstaller's work folder must be outside it (the default is a folder in
the system's temporary directory), and the icon is drawn at build time.

After building, the frozen app runs its self-test.  Code blocks run in the
user's own Python, so the self-test gets ``--python`` (the build interpreter)
for its kernel check; everything else runs from the frozen folder alone.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # pyreport/
REPO = os.path.dirname(ROOT)                                           # the monorepo


def inside_repo(path: str) -> bool:
    path, repo = os.path.normcase(os.path.abspath(path)), os.path.normcase(REPO)
    return path == repo or path.startswith(repo + os.sep)


def run(cmd, env=None) -> None:
    print("  $ " + " ".join(cmd), flush=True)
    result = subprocess.run(cmd, cwd=ROOT, env=env)
    if result.returncode != 0:
        raise SystemExit("command failed (exit code %d): %s" % (result.returncode, " ".join(cmd)))


def draw_icon(path: str) -> bool:
    """A simple document-with-chart icon as .ico (Qt draws it; nothing binary is kept in the repository)."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QPointF, QRectF, Qt
    from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter, QPen, QPolygonF

    app = QGuiApplication.instance() or QGuiApplication([])  # noqa: F841
    img = QImage(256, 256, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(QPen(QColor("#1f4e79"), 10))
    p.setBrush(QColor("#ffffff"))
    p.drawRoundedRect(QRectF(40, 16, 176, 224), 18, 18)
    p.setPen(QPen(QColor("#9aa7b4"), 10, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    for y in (64, 92):
        p.drawLine(QPointF(72, y), QPointF(184, y))
    p.setPen(QPen(QColor("#2f6fdd"), 14, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.drawPolyline(QPolygonF([QPointF(72, 196), QPointF(104, 150), QPointF(136, 172), QPointF(184, 120)]))
    p.end()
    return img.save(path, "ICO")


def self_test(exe: str, report: str, python: str) -> None:
    env = {k: v for k, v in os.environ.items() if k.upper() not in ("PYTHONHOME", "PYTHONPATH")}
    print("== Self-test of the frozen build", flush=True)
    code = subprocess.call([exe, "--self-test", "--report", report, "--python", python], cwd=os.path.dirname(exe),
                           env=env)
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
    parser.add_argument("--out", default=os.path.join(tempfile.gettempdir(), "pyreport-build"),
                        help="output folder, outside the repository (default: %(default)s)")
    parser.add_argument("--no-zip", action="store_true", help="leave only the PyReport folder")
    parser.add_argument("--no-self-test", action="store_true", help="do not run the frozen self-test")
    args = parser.parse_args(argv)

    out = os.path.abspath(args.out)
    if inside_repo(out):
        raise SystemExit("refusing to build into %s: the output must be outside the repository (%s)" % (out, REPO))
    dist, work = os.path.join(out, "dist"), os.path.join(out, "work")
    shutil.rmtree(os.path.join(dist, "PyReport"), ignore_errors=True)
    os.makedirs(work, exist_ok=True)

    env = dict(os.environ)
    icon = os.path.join(work, "pyreport.ico")
    if draw_icon(icon):
        env["PYREPORT_ICON"] = icon
    print("== Building the portable folder in %s" % dist, flush=True)
    run([sys.executable, "-m", "PyInstaller", os.path.join("packaging", "pyreport.spec"), "--noconfirm",
         "--distpath", dist, "--workpath", work], env=env)

    folder = os.path.join(dist, "PyReport")
    exe = os.path.join(folder, "PyReport.exe" if os.name == "nt" else "PyReport")
    if not args.no_self_test:
        self_test(exe, os.path.join(out, "selftest-report.txt"), sys.executable)
        shutil.rmtree(os.path.join(folder, "userdata"), ignore_errors=True)

    if not args.no_zip:
        from pyreport import __version__

        target = os.path.join(out, "PyReport-%s-win64-portable.zip" % __version__)
        make_zip(folder, target)
        print("== Done: %s" % target, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
