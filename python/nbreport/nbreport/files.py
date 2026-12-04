"""Report folders: annotating pictures, sketches, pasted pictures as files, packing into one file.

A report is a folder::

    amplifier-test/
        report.ipynb
        images/        pictures (pasted, annotated, sketches)
        data/          CSV, Touchstone, Excel and PySheet files
        .vscode/       tasks (annotate, export, pack) and paste settings

Paths in the notebook are relative to it, so the folder can be moved or
copied freely.  ``pack`` zips the folder into one ``.nbz`` file for sending
or archiving and ``unpack`` restores it.

Annotating never loses the original: ``images/setup.png`` is the picture the
notebook shows (with the annotations drawn in), ``images/setup.orig.png`` the
untouched original and ``images/setup.annot.json`` the shapes, which stay
editable.
"""

from __future__ import annotations

import base64
import json
import os
import re
import shutil
import zipfile
from typing import Dict, List, Optional, Tuple

PACK_EXT = ".nbz"
SKIP_DIRS = {".ipynb_checkpoints", "__pycache__", ".git"}


class FilesError(ValueError):
    """A report file operation failed (no picture, bad folder, pack/unpack problem); the message is meant for the
    user.
    """
    pass


# ----------------------------------------------------------------------- annotation

def annotation_paths(picture: str) -> Tuple[str, str]:
    """(original, shapes) next to *picture*."""
    stem, ext = os.path.splitext(picture)
    if stem.endswith(".orig"):
        stem = stem[:-5]
    return stem + ".orig" + (ext or ".png"), stem + ".annot.json"


def _read(path: str) -> bytes:
    """The bytes of a file."""
    with open(path, "rb") as fh:
        return fh.read()


def _write(path: str, data: bytes) -> None:
    """Write bytes safely: to a .tmp file first, then replace the target, so a crash never leaves half a file."""
    tmp = path + ".tmp"
    with open(tmp, "wb") as fh:
        fh.write(data)
    os.replace(tmp, path)


def save_annotation(picture: str, original: bytes, layer: Dict, sketch: bool = False) -> None:
    """Store the shapes and draw them onto *picture*; an empty layer restores the original."""
    from pyreport import pictures as P

    orig_path, layer_path = annotation_paths(picture)
    if P.is_empty(layer) and not sketch:
        _write(picture, original)
        for p in (orig_path, layer_path):
            if os.path.exists(p):
                os.remove(p)
        return
    if not os.path.exists(orig_path) or _read(orig_path) != original:
        _write(orig_path, original)
    with open(layer_path, "w", encoding="utf-8") as fh:
        json.dump(layer, fh, indent=1)
    _write(picture, P.composite(original, P.normalize_layer(layer)))


def load_annotation(picture: str) -> Tuple[bytes, Optional[Dict]]:
    """(original picture, shapes or None)."""
    from pyreport import pictures as P

    orig_path, layer_path = annotation_paths(picture)
    if os.path.exists(orig_path) and os.path.exists(layer_path):
        with open(layer_path, encoding="utf-8") as fh:
            return _read(orig_path), P.normalize_layer(json.load(fh))
    if not os.path.isfile(picture):
        raise FilesError("%s does not exist" % picture)
    return _read(picture), None


def _gui_app():
    """The Qt application for the annotation window (created once); PyReport's picture painting reuses it."""
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    from pyreport import pictures as P

    P._app.keep = app  # type: ignore[attr-defined]  (painting reuses this application)
    return app


def annotate(picture: str, exec_dialog=None) -> bool:
    """Open the annotation editor on *picture*; True if it was changed."""
    _gui_app()
    from PySide6.QtWidgets import QDialog

    from pyreport.gui.annotate_dialog import AnnotateDialog

    picture = os.path.abspath(picture)
    original, layer = load_annotation(picture)
    sketch = _is_sketch(picture)
    dlg = AnnotateDialog(original, layer, sketch)
    dlg.setWindowTitle(("Sketch: " if sketch else "Annotate: ") + os.path.basename(picture))
    if (exec_dialog or (lambda d: d.exec()))(dlg) != QDialog.DialogCode.Accepted or dlg.result_layer is None:
        return False
    layer = dict(dlg.result_layer)
    if sketch:
        layer["sketch"] = True
    save_annotation(picture, dlg.picture if sketch else original, layer, sketch)
    return True


def _is_sketch(picture: str) -> bool:
    """True if the picture's annotation layer says it is a sketch (drawn from scratch, no photo under it)."""
    _, layer_path = annotation_paths(picture)
    try:
        with open(layer_path, encoding="utf-8") as fh:
            return bool(json.load(fh).get("sketch"))
    except (OSError, ValueError, AttributeError):
        return False


def new_sketch(picture: str, exec_dialog=None) -> bool:
    """Draw a new sketch into *picture* (a PNG; refuses to overwrite)."""
    _gui_app()
    from PySide6.QtWidgets import QDialog

    from pyreport import pictures as P
    from pyreport.gui.annotate_dialog import AnnotateDialog

    picture = os.path.abspath(picture if picture.lower().endswith(".png") else picture + ".png")
    if os.path.exists(picture):
        raise FilesError("%s already exists: use annotate to change it" % picture)
    os.makedirs(os.path.dirname(picture), exist_ok=True)
    dlg = AnnotateDialog(P.blank_png(), None, True)
    dlg.setWindowTitle("Sketch: " + os.path.basename(picture))
    if (exec_dialog or (lambda d: d.exec()))(dlg) != QDialog.DialogCode.Accepted or dlg.result_layer is None:
        return False
    layer = dict(dlg.result_layer)
    layer["sketch"] = True
    save_annotation(picture, dlg.picture, layer, sketch=True)
    return True


# ----------------------------------------------------------------------- pasted pictures

def extract_attachments(nb_path: str, folder: str = "images") -> List[str]:
    """Pictures pasted into markdown cells (stored inside the notebook) become files in *folder*.

    The links are rewritten to the files.  Save the notebook in VS Code first;
    VS Code reloads it after the change.
    """
    with open(nb_path, encoding="utf-8") as fh:
        nb = json.load(fh)
    base = os.path.dirname(os.path.abspath(nb_path))
    target = os.path.join(base, folder)
    stem = os.path.splitext(os.path.basename(nb_path))[0]
    written = []
    for k, cell in enumerate(nb.get("cells") or []):
        atts = cell.get("attachments") or {}
        if cell.get("cell_type") != "markdown" or not atts:
            continue
        src = "".join(cell["source"]) if isinstance(cell.get("source"), list) else str(cell.get("source") or "")
        for name, bundle in list(atts.items()):
            mime, b64 = next(iter(bundle.items()), (None, None))
            if not b64:
                continue
            data = base64.b64decode(b64 if isinstance(b64, str) else "".join(b64))
            ext = {"image/png": ".png", "image/jpeg": ".jpg", "image/gif": ".gif", "image/svg+xml": ".svg"}.get(
                mime, os.path.splitext(name)[1] or ".png")
            os.makedirs(target, exist_ok=True)
            n = 1
            while True:
                fname = "%s-%d%s" % (stem, n, ext)
                if not os.path.exists(os.path.join(target, fname)):
                    break
                n += 1
            _write(os.path.join(target, fname), data)
            written.append("%s/%s" % (folder, fname))  # as the link in the notebook
            src = src.replace("attachment:" + name, "%s/%s" % (folder, fname))
            del atts[name]
        cell["source"] = src.splitlines(True)
        if not atts:
            cell.pop("attachments", None)
    if written:
        tmp = nb_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(nb, fh, indent=1, ensure_ascii=False)
            fh.write("\n")
        os.replace(tmp, nb_path)
    return written


# ----------------------------------------------------------------------- mail-safe kit

def restore_js(folder: str) -> int:
    """Rename every ``*.js.txt`` under *folder* back to ``*.js`` (the mail-safe kit ships JavaScript as text).

    The content is unchanged; a ``.js.txt`` file is plain, readable JavaScript.
    Mail systems like Gmail block ``.js`` attachments, so the kit carries the
    extension's and the editor's JavaScript this way and restores it here.
    """
    count = 0
    for dirpath, _dirs, files in os.walk(folder):
        for f in files:
            if f.endswith(".js.txt"):
                src = os.path.join(dirpath, f)
                dst = src[:-4]  # drop ".txt"
                shutil.copyfile(src, dst)
                os.remove(src)
                count += 1
    return count


# ----------------------------------------------------------------------- one-file pack

def pack(folder: str, target: Optional[str] = None) -> str:
    """Zip a report folder into ``<folder>.nbz`` (next to it) and return its path."""
    folder = os.path.abspath(folder)
    if not os.path.isdir(folder):
        raise FilesError("%s is not a folder" % folder)
    target = os.path.abspath(target or folder.rstrip("\\/") + PACK_EXT)
    if target.startswith(folder + os.sep):
        raise FilesError("the packed file must be outside the folder it packs")
    name = os.path.basename(folder.rstrip("\\/"))
    tmp = target + ".tmp"
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(name + "/.nbreport-pack", "nbreport %s\n" % __import__("nbreport").__version__)
        for dirpath, dirs, files in os.walk(folder):
            dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
            for f in sorted(files):
                if f.endswith((PACK_EXT, ".tmp")):
                    continue
                path = os.path.join(dirpath, f)
                zf.write(path, os.path.join(name, os.path.relpath(path, folder)).replace(os.sep, "/"))
    os.replace(tmp, target)
    return target


def unpack(packed: str, dest: Optional[str] = None, overwrite: bool = False) -> str:
    """Restore a packed report next to the ``.nbz`` (or into *dest*); returns the report folder."""
    packed = os.path.abspath(packed)
    dest = os.path.abspath(dest or os.path.dirname(packed))
    with zipfile.ZipFile(packed) as zf:
        names = zf.namelist()
        tops = {n.split("/", 1)[0] for n in names if n.strip("/")}
        if len(tops) != 1:
            raise FilesError("%s is not a packed report (one folder expected)" % packed)
        top = tops.pop()
        folder = os.path.join(dest, top)
        if os.path.exists(folder) and not overwrite:
            raise FilesError("%s already exists (unpack somewhere else, or allow overwriting)" % folder)
        for info in zf.infolist():
            target = os.path.abspath(os.path.join(dest, info.filename))
            if not (target == folder or target.startswith(folder + os.sep)):
                raise FilesError("%s contains an unsafe path: %s" % (packed, info.filename))
        for info in zf.infolist():
            if info.filename.endswith("/.nbreport-pack"):
                continue
            target = os.path.join(dest, info.filename)
            if info.is_dir():
                os.makedirs(target, exist_ok=True)
                continue
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with zf.open(info) as src, open(target, "wb") as out:
                shutil.copyfileobj(src, out)
    return folder


# ----------------------------------------------------------------------- new report

def new_report(folder: str, title: Optional[str] = None, notebook: str = "report.ipynb",
               template: Optional[str] = None) -> str:
    """Create a report folder from the template; returns the notebook's path.

    *template*: the template profile's name, written to the front matter (``template:``)."""
    from .template import example_workbook, notebook_json, settings_json, tasks_json

    folder = os.path.abspath(folder)
    if os.path.exists(folder) and os.listdir(folder):
        raise FilesError("%s exists and is not empty" % folder)
    for sub in ("images", "data", ".vscode"):
        os.makedirs(os.path.join(folder, sub), exist_ok=True)
    nb_path = os.path.join(folder, notebook)
    title = title or re.sub(r"[-_]+", " ", os.path.basename(folder)).strip().capitalize() or "Measurement report"
    with open(nb_path, "w", encoding="utf-8") as fh:
        fh.write(notebook_json(title, template))
    write_vscode(folder)
    example_workbook(os.path.join(folder, "data", "example.xlsx"))  # the starter notebook's Excel examples
    for sub in ("images", "data"):
        open(os.path.join(folder, sub, ".keep"), "w").close()
    return nb_path


def write_vscode(folder: str, python: Optional[str] = None) -> Tuple[str, str]:
    """(Re)write a report's ``.vscode/tasks.json`` and merge its ``settings.json``.

    The tasks are replaced; in the settings only nbreport's keys are set, so
    anything else there stays.  *python* (default: this interpreter) becomes
    the folder's Python, for the notebook and the tasks.  Use it after
    unpacking a report on another computer, or to update an older report.
    """
    from .template import settings_json, tasks_json

    vs = os.path.join(os.path.abspath(folder), ".vscode")
    os.makedirs(vs, exist_ok=True)
    tasks_path, settings_path = os.path.join(vs, "tasks.json"), os.path.join(vs, "settings.json")
    with open(tasks_path, "w", encoding="utf-8") as fh:
        fh.write(tasks_json())
    settings = {}
    if os.path.isfile(settings_path):
        try:
            with open(settings_path, encoding="utf-8") as fh:
                settings = json.load(fh)
        except ValueError:  # VS Code allows comments; keep a copy rather than lose them
            shutil.copyfile(settings_path, settings_path + ".bak")
            settings = {}
    settings.update(json.loads(settings_json(python)))
    with open(settings_path, "w", encoding="utf-8") as fh:
        json.dump(settings, fh, indent=2)
        fh.write("\n")
    return tasks_path, settings_path
