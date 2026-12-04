# PyInstaller spec: portable one-folder build.
#
#   pyinstaller packaging/pysheet.spec --noconfirm
#
# Produces dist/PySheet/ with
#   PySheet(.exe)          GUI (windowed)
#   pysheet-kernel(.exe)   bundled Python kernel (console subsystem, started hidden)
#   _internal/kernel_src/  kernel sources for user-selected external interpreters
#   portable.txt           keeps settings / trust store / recovery inside the folder
#
# The bundled kernel provides the standard library plus NumPy, Pandas and
# Matplotlib.  Extra packages can be bundled by listing them in the
# environment variable PYSHEET_EXTRA_PACKAGES (comma separated), e.g.
#   set PYSHEET_EXTRA_PACKAGES=scipy,scikit-rf
# Users can always select an external Python environment instead.

import glob
import os
import sys

from PyInstaller.utils.hooks import collect_all

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))
SHARED = os.path.abspath(os.path.join(ROOT, "..", "shared"))  # the pyshared package (monorepo sibling)
sys.path.insert(0, ROOT)
sys.path.insert(1, SHARED)
from pysheet import __version__  # noqa: E402

block_cipher = None

excludes = [
    "tkinter", "_tkinter", "IPython", "jupyter", "notebook", "pytest", "sphinx",
    "scipy", "lxml", "sqlalchemy", "PyQt5", "PyQt6", "PySide2", "gi", "cairo",
    "matplotlib.backends.backend_gtk3agg", "matplotlib.backends.backend_gtk4agg",
    "matplotlib.backends.backend_tkagg", "matplotlib.backends.backend_wxagg",
    "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineQuick", "PySide6.QtWebChannel",
    "PySide6.Qt3DCore", "PySide6.Qt3DRender", "PySide6.QtQuick", "PySide6.QtQml", "PySide6.QtQuickWidgets",
    "PySide6.QtMultimedia", "PySide6.QtMultimediaWidgets", "PySide6.QtCharts", "PySide6.QtDataVisualization",
    "PySide6.QtBluetooth", "PySide6.QtPositioning", "PySide6.QtLocation", "PySide6.QtSensors",
    "PySide6.QtSerialPort", "PySide6.QtSql", "PySide6.QtTest", "PySide6.QtDesigner", "PySide6.QtHelp",
    "PySide6.QtOpenGL", "PySide6.QtOpenGLWidgets", "PySide6.QtPdf", "PySide6.QtPdfWidgets",
    "PySide6.QtRemoteObjects", "PySide6.QtScxml", "PySide6.QtTextToSpeech", "PySide6.QtWebSockets",
]
hidden = [
    "pysheet.kernel.worker_main", "pysheet.kernel.session", "pysheet.kernel.api", "pyshared.kernel.plotting",
    "pyshared.kernel.csvio", "pyshared.kernel.completion", "pysheet.kernel.controls", "pyshared.kernel.host",
    "numpy", "pandas", "matplotlib", "matplotlib.backends.backend_agg", "matplotlib.figure", "matplotlib.pyplot",
    "PySide6.QtSvg",
]
datas = [(os.path.join(ROOT, "pysheet", "resources", "pysheet.png"), "pysheet/resources")]
binaries = []

# kernel sources for external interpreters (they import pysheet.kernel and pyshared.kernel from here)
datas.append((os.path.join(ROOT, "pysheet", "__init__.py"), "kernel_src/pysheet"))
for path in glob.glob(os.path.join(ROOT, "pysheet", "kernel", "*.py")):
    datas.append((path, "kernel_src/pysheet/kernel"))
datas.append((os.path.join(SHARED, "pyshared", "__init__.py"), "kernel_src/pyshared"))
for path in glob.glob(os.path.join(SHARED, "pyshared", "kernel", "*.py")):
    datas.append((path, "kernel_src/pyshared/kernel"))

for pkg in [p.strip() for p in os.environ.get("PYSHEET_EXTRA_PACKAGES", "").split(",") if p.strip()]:
    if pkg in excludes:
        excludes.remove(pkg)
    d, b, h = collect_all(pkg)
    datas += d
    binaries += b
    hidden += h

a = Analysis(
    [os.path.join(ROOT, "packaging", "launch_app.py"), os.path.join(ROOT, "packaging", "launch_kernel.py")],
    pathex=[ROOT, SHARED],
    binaries=binaries,
    datas=datas,
    hiddenimports=hidden,
    hookspath=[],
    excludes=excludes,
    cipher=block_cipher,
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

version_file = None
if sys.platform == "win32":
    from PyInstaller.utils.win32.versioninfo import (
        FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct, VSVersionInfo,
    )

    parts = tuple(int(x) for x in (__version__.split(".") + ["0", "0", "0"])[:4])
    version_file = VSVersionInfo(
        ffi=FixedFileInfo(filevers=parts, prodvers=parts),
        kids=[
            StringFileInfo([StringTable("040904B0", [
                StringStruct("FileDescription", "PySheet - Python spreadsheet"),
                StringStruct("FileVersion", __version__),
                StringStruct("ProductName", "PySheet"),
                StringStruct("ProductVersion", __version__),
                StringStruct("OriginalFilename", "PySheet.exe"),
            ])]),
            VarFileInfo([VarStruct("Translation", [1033, 1200])]),
        ],
    )

icon = os.path.join(ROOT, "packaging", "pysheet.ico")

app_exe = EXE(
    pyz,
    [s for s in a.scripts if "launch_kernel" not in s[0]],
    [],
    exclude_binaries=True,
    name="PySheet",
    console=False,
    disable_windowed_traceback=False,
    icon=icon,
    version=version_file,
)
kernel_exe = EXE(
    pyz,
    [s for s in a.scripts if "launch_app" not in s[0]],
    [],
    exclude_binaries=True,
    name="pysheet-kernel",
    console=True,
    icon=icon,
    version=version_file,
)
coll = COLLECT(
    app_exe,
    kernel_exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    name="PySheet",
)

dist_dir = os.path.join(DISTPATH, "PySheet")
if os.path.isdir(dist_dir):
    with open(os.path.join(dist_dir, "portable.txt"), "w") as fh:
        fh.write("PySheet portable installation.\n"
                 "Settings, the trust store, logs and recovery copies are kept in the 'userdata' folder next to this file.\n"
                 "Delete this file to use the per-user configuration folder instead.\n")
