# PyInstaller spec: the portable one-folder build of PyReport (run by packaging/build_windows.py).
#
# Produces <dist>/PyReport/ with
#   PyReport(.exe)          the window (windowed)
#   pyreport-helper(.exe)   console helper for Word (PDF) and Excel (charts), started hidden
#   _internal/kernel_src/   kernel sources: code blocks run in the user's own Python
#   _internal/pyreport/editor_web/   the editor page (TipTap, CodeMirror, KaTeX), served offline
#   docs/                   the user guide (also shown by Help > User guide)
#   portable.txt            keeps settings, trust store, logs and recovery inside the folder
#
# The build never writes into the repository: build_windows.py passes --distpath
# and --workpath outside it, and the icon is drawn at build time (PYREPORT_ICON).

import glob
import os
import shutil
import sys

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))                 # pyreport/ (the project)
SHARED = os.path.abspath(os.path.join(ROOT, "..", "shared"))          # pyshared (monorepo sibling)
PYSHEET = os.path.abspath(os.path.join(ROOT, "..", "pysheet"))        # pysheet (monorepo sibling)
sys.path[0:0] = [ROOT, SHARED, PYSHEET]
from pyreport import __version__  # noqa: E402

excludes = [
    "tkinter", "_tkinter", "IPython", "jupyter", "notebook", "pytest", "hypothesis", "sphinx", "scipy",
    "matplotlib", "PyQt5", "PyQt6", "PySide2", "gi", "cairo",
    "PySide6.Qt3DCore", "PySide6.Qt3DRender", "PySide6.QtQuick3D", "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets", "PySide6.QtCharts", "PySide6.QtDataVisualization", "PySide6.QtBluetooth",
    "PySide6.QtLocation", "PySide6.QtSensors", "PySide6.QtSerialPort", "PySide6.QtSql",
    "PySide6.QtTest", "PySide6.QtDesigner", "PySide6.QtHelp", "PySide6.QtRemoteObjects", "PySide6.QtScxml",
    "PySide6.QtTextToSpeech", "PySide6.QtWebSockets",
]
hidden = [
    "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebChannel", "PySide6.QtSvg",
    "pyreport.export.word_pdf", "pyreport.export.excel_charts", "pyreport.export.helper",
    "win32com", "win32com.client", "pythoncom", "pywintypes",
    "docx", "lxml.etree", "openpyxl", "latex2mathml.converter", "citeproc", "yaml",
    "mdit_py_plugins", "markdown_it",
    "pysheet.core.workbook", "pysheet.persistence.workbook_file", "pysheet.persistence.export",
    "pysheet.gui.import_dialog",
    "numpy", "pandas",  # cells of .pysheet workbooks may hold arrays and tables
]
datas = []

# the editor page, served from pyreport-app:// (pyreport/gui/editor_view.py: EDITOR_DIR)
EDITOR = os.path.join(ROOT, "pyreport", "editor_web")
for name in ("index.html", "editor.css"):
    datas.append((os.path.join(EDITOR, name), "pyreport/editor_web"))
for path in glob.glob(os.path.join(EDITOR, "dist", "**", "*"), recursive=True):
    if os.path.isfile(path):
        rel = os.path.relpath(os.path.dirname(path), EDITOR)
        datas.append((path, os.path.join("pyreport", "editor_web", rel)))

# kernel sources for the user's own Python (pyshared.runtime.environment.kernel_search_path)
datas.append((os.path.join(ROOT, "pyreport", "__init__.py"), "kernel_src/pyreport"))
for path in glob.glob(os.path.join(ROOT, "pyreport", "kernel", "*.py")):
    datas.append((path, "kernel_src/pyreport/kernel"))
datas.append((os.path.join(SHARED, "pyshared", "__init__.py"), "kernel_src/pyshared"))
for path in glob.glob(os.path.join(SHARED, "pyshared", "kernel", "*.py")):
    datas.append((path, "kernel_src/pyshared/kernel"))

# the user guide (Help > User guide reads _internal/docs; a copy goes next to the exe below)
for path in glob.glob(os.path.join(ROOT, "docs", "*.md")):
    datas.append((path, "docs"))

a = Analysis(
    [os.path.join(SPECPATH, "launch_app.py"), os.path.join(SPECPATH, "launch_helper.py")],
    pathex=[ROOT, SHARED, PYSHEET],
    binaries=[],
    datas=datas,
    hiddenimports=hidden,
    hookspath=[],
    excludes=excludes,
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data)

version_file = None
if sys.platform == "win32":
    from PyInstaller.utils.win32.versioninfo import (
        FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct, VSVersionInfo,
    )

    numbers = [int(x) for x in __version__.split(".")[:3] if x.isdigit()]
    parts = tuple((numbers + [0, 0, 0, 0])[:4])
    version_file = VSVersionInfo(
        ffi=FixedFileInfo(filevers=parts, prodvers=parts),
        kids=[
            StringFileInfo([StringTable("040904B0", [
                StringStruct("FileDescription", "PyReport - report editor"),
                StringStruct("FileVersion", __version__),
                StringStruct("ProductName", "PyReport"),
                StringStruct("ProductVersion", __version__),
                StringStruct("OriginalFilename", "PyReport.exe"),
            ])]),
            VarFileInfo([VarStruct("Translation", [1033, 1200])]),
        ],
    )

icon = os.environ.get("PYREPORT_ICON") or None

app_exe = EXE(
    pyz,
    [s for s in a.scripts if "launch_helper" not in s[0]],
    [],
    exclude_binaries=True,
    name="PyReport",
    console=False,
    icon=icon,
    version=version_file,
)
helper_exe = EXE(
    pyz,
    [s for s in a.scripts if "launch_app" not in s[0]],
    [],
    exclude_binaries=True,
    name="pyreport-helper",
    console=True,
    icon=icon,
    version=version_file,
)
coll = COLLECT(app_exe, helper_exe, a.binaries, a.zipfiles, a.datas, strip=False, upx=False, name="PyReport")

dist_dir = os.path.join(DISTPATH, "PyReport")
if os.path.isdir(dist_dir):
    with open(os.path.join(dist_dir, "portable.txt"), "w") as fh:
        fh.write("PyReport portable installation.\n"
                 "Settings, the trust store, logs and recovery copies are kept in the 'userdata' folder next to this file.\n"
                 "Delete this file to use the per-user configuration folder instead.\n")
    docs = os.path.join(dist_dir, "docs")
    shutil.rmtree(docs, ignore_errors=True)
    shutil.copytree(os.path.join(ROOT, "docs"), docs)
