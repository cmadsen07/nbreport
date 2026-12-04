"""Getting pictures and data into a report from the notebook itself.

Code runs in the notebook's folder, so these put files in ``images/`` and
``data/`` next to the notebook and give back the relative paths::

    #| label: fig:setup
    #| caption: The test setup.
    picture("setup")              # 1st run: saves the picture on the clipboard as images/setup.png

    annotate("setup")             # draw arrows, text, blur … on it (the original is kept)

    add_data()                    # pick files: copied into data/, their paths printed
    add_data(r"C:\\Users\\me\\Downloads\\run3.csv")
"""

from __future__ import annotations

import base64
import filecmp
import os
import re
import shutil
from typing import Any, Dict, List, Optional, Union

IMAGES, DATA = "images", "data"
PICTURE_EXTS = (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp")


class InputError(ValueError):
    """A picture or data file could not be read or added; the message is meant for the user."""
    pass


def _qt_app():
    """A Qt application for the clipboard and dialogs (also inside a Jupyter kernel)."""
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    from pyreport import pictures as P

    P._app.keep = app  # type: ignore[attr-defined]
    return app


def _safe_name(name: str) -> str:
    """A picture name made safe as a Windows file name (forbidden characters become "_"; empty -> "picture")."""
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")
    return name or "picture"


def picture_path(name: str, folder: str = IMAGES) -> str:
    """``"setup"`` -> ``images/setup.png``; a name with a folder or extension is kept as it is."""
    name = name.replace("\\", "/")
    if "/" not in name:
        name = folder + "/" + name
    head, tail = os.path.split(name)
    stem, ext = os.path.splitext(tail)
    return os.path.join(head, _safe_name(stem) + (ext.lower() if ext.lower() in PICTURE_EXTS else ".png"))


def clipboard_png() -> Optional[bytes]:
    """The picture on the clipboard as PNG (None if there is none)."""
    _qt_app()
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    from PySide6.QtWidgets import QApplication

    img = QApplication.clipboard().image()
    if img.isNull():
        return None
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    buf.close()
    return bytes(ba)


class Picture:
    """A picture file of the report, shown as the cell's output (a figure in the export)."""

    def __init__(self, path: str, width: Optional[int] = None, note: str = ""):
        """A picture file of the report, shown in the notebook. *width*: display width in pixels; *note*: shown
        with it.
        """
        self.path, self.width, self.note = path, width, note

    def __repr__(self) -> str:
        """"<Picture images/setup.png>" (text output; the export uses the image data, not this)."""
        return "<Picture %s>" % self.path.replace(os.sep, "/")

    def _repr_mimebundle_(self, include=None, exclude=None):
        """The picture as image/png or image/jpeg for the notebook (other formats are converted to PNG), with
        the display width as metadata. convert.py exports a code cell's image outputs as its figure.
        """
        with open(self.path, "rb") as fh:
            data = fh.read()
        mime = "image/jpeg" if self.path.lower().endswith((".jpg", ".jpeg")) else "image/png"
        if mime == "image/png" and not data.startswith(b"\x89PNG"):  # gif/bmp/webp: shown as PNG
            data = _to_png(data)
        bundle = {mime: base64.b64encode(data).decode("ascii"), "text/plain": repr(self)}
        meta = {mime: {"width": int(self.width)}} if self.width else {}
        return bundle, meta


def _to_png(data: bytes) -> bytes:
    """Convert picture bytes (GIF, BMP, WebP ...) to PNG with Qt."""
    _qt_app()
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    from PySide6.QtGui import QImage

    img = QImage.fromData(data)
    if img.isNull():
        raise InputError("this picture format cannot be read")
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    buf.close()
    return bytes(ba)


def _forget_annotations(path: str) -> None:
    """Delete a picture's annotation files (the .annot.json and the original copy) when the picture is replaced, so
    old drawings are not put on a new picture.
    """
    from .files import annotation_paths

    for p in annotation_paths(path):
        if os.path.exists(p):
            os.remove(p)


def picture(name: str, source: Optional[str] = None, replace: bool = False, width: Optional[int] = None) -> Picture:
    """A picture of the report by name, saved in ``images/`` the first time.

    * the first run saves the picture on the **clipboard** (a screenshot:
      Win+Shift+S, or *Copy* in any program) as ``images/<name>.png``
    * ``source=`` copies a picture file instead (``source=r"C:\\photos\\bench.jpg"``)
    * later runs show the saved file, with its annotations
    * ``replace=True`` takes the clipboard (or *source*) again, dropping old annotations
    * ``width=`` the width in pixels in the notebook and the report

    Give the cell ``#| label: fig:...`` and ``#| caption: ...`` to number it.
    """
    if source:
        ext = os.path.splitext(source)[1].lower()
        if ext not in PICTURE_EXTS:
            raise InputError("%s is not a picture (%s)" % (source, ", ".join(PICTURE_EXTS)))
        target = os.path.splitext(picture_path(name))[0] + (".jpg" if ext == ".jpeg" else ext)
    else:
        target = picture_path(name)
    if os.path.isfile(target) and not replace:
        return Picture(target, width)
    os.makedirs(os.path.dirname(target) or ".", exist_ok=True)
    if source:
        if not os.path.isfile(source):
            raise InputError("%s does not exist" % source)
        shutil.copyfile(source, target)
        note = "copied %s" % os.path.basename(source)
    else:
        png = clipboard_png()
        if png is None:
            raise InputError("There is no picture on the clipboard. Take a screenshot (Win+Shift+S) or copy a "
                             "picture, then run this cell again. (Or give a file: picture(%r, source=...))" % name)
        tmp = target + ".tmp"
        with open(tmp, "wb") as fh:
            fh.write(png)
        os.replace(tmp, target)
        note = "pasted from the clipboard"
    _forget_annotations(target)
    return Picture(target, width, note)


def annotate(name: str, width: Optional[int] = None) -> Picture:
    """Open the annotation editor on a picture of the report and show the result.

    Arrows, boxes, ellipses, pen, text, numbered markers, highlight, blur and
    crop.  The original is kept beside the picture (``setup.orig.png``) and the
    shapes stay editable (``setup.annot.json``); clearing all shapes restores
    the original.  The window opens on top; the cell finishes when it closes.
    """
    from .files import annotate as _annotate

    path = picture_path(name)
    if not os.path.isfile(path):
        jpg = os.path.splitext(path)[0] + ".jpg"
        path = jpg if os.path.isfile(jpg) else path
    if not os.path.isfile(path):
        raise InputError("%s does not exist yet: save it with picture(%r) first" % (path, name))
    _qt_app()
    _annotate(path, exec_dialog=_exec_on_top)
    return Picture(path, width)


def _exec_on_top(dlg) -> int:
    """Show a Qt dialog in front of VS Code and wait until it closes (the annotation window opened from a cell)."""
    from PySide6.QtCore import Qt

    dlg.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
    dlg.show()
    dlg.raise_()
    dlg.activateWindow()
    return dlg.exec()


def choose_files(title: str = "Add data files to the report") -> List[str]:
    """A file dialog (several files) from the notebook."""
    _qt_app()
    from PySide6.QtWidgets import QFileDialog

    paths, _ = QFileDialog.getOpenFileNames(None, title, os.path.expanduser("~"),
                                            "Data files (*.csv *.txt *.tsv *.dat *.log *.xlsx *.xlsm *.pysheet "
                                            "*.s1p *.s2p *.s3p *.s4p *.json *.mat *.npz);;All files (*)")
    return list(paths)


class Added(list):
    """The relative paths of added files (a list), shown as a short summary."""

    def __repr__(self) -> str:
        """The added files as text ("Added to the report: data/x.csv ...")."""
        if not self:
            return "No files added."
        return "Added to the report:\n" + "\n".join("  %s" % p for p in self)


def add_data(*paths: str, folder: str = DATA, replace: bool = False) -> Union[Added, str]:
    """Copy data files into ``data/`` (a file dialog when no path is given); returns their relative paths.

    A file already there with the same content is left as it is; one with
    different content is only overwritten with ``replace=True``.
    """
    sources = list(paths) or choose_files()
    added = Added()
    for src in sources:
        target = os.path.join(folder, os.path.basename(src))
        if not os.path.isfile(src):
            if os.path.isfile(target):  # added before; the original has moved on (another computer, a cleaned folder)
                added.append(target.replace(os.sep, "/"))
                continue
            raise InputError("%s does not exist" % src)
        os.makedirs(folder, exist_ok=True)
        if os.path.abspath(src) != os.path.abspath(target):
            if os.path.exists(target) and not filecmp.cmp(src, target, shallow=False) and not replace:
                raise InputError("%s already exists with other content (add_data(..., replace=True) overwrites "
                                 "it)" % target.replace(os.sep, "/"))
            shutil.copyfile(src, target)
        added.append(target.replace(os.sep, "/"))
    return added[0] if len(paths) == 1 and len(added) == 1 else added
