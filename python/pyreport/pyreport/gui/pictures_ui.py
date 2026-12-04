"""Pictures in the window: annotating, sketches, picture grids."""

from __future__ import annotations

from typing import Any, Dict, Optional

from PySide6.QtCore import QObject
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QDialog, QMessageBox

from pyreport import pictures as P
from pyreport.model import schema as S

from .annotate_dialog import AnnotateDialog
from .grid_dialog import GridDialog


class PicturesUI(QObject):
    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.compositor = P.Compositor()
        win.editor.blockEdit.connect(self.edit_block)
        win.editor.loaded.connect(self.push_versions)
        menu = win.insert_menu
        before = next((a for a in menu.actions() if a.text().startswith("&Table")), None)
        for text, slot in (("Picture &grid…", self.insert_grid), ("S&ketch…", self.insert_sketch)):
            a = QAction(text, win)
            a.triggered.connect(slot)
            menu.insertAction(before, a)

    # ------------------------------------------------------------ pictures for the editor
    def picture(self, aid: str):
        return self.compositor.picture(self.win.ctl.bundle, aid)

    def push_versions(self) -> None:
        b = self.win.ctl.bundle
        self.win.editor.set_asset_versions({aid: self.compositor.version(b, aid) for aid in b.annotations})

    def _data(self, src: str) -> Optional[bytes]:
        if not src.startswith("asset:"):
            return None
        got = self.picture(src[6:])
        return got[0] if got else None

    # ------------------------------------------------------------ editing
    def edit_block(self, msg: Dict[str, Any]) -> None:
        kind = msg.get("kind")
        if kind == "figure":
            self.annotate(int(msg["pos"]), msg.get("attrs") or {})
        elif kind == "gridFigure":
            self.edit_grid(int(msg["pos"]), msg.get("attrs") or {})

    def annotate(self, pos: int, attrs: Dict[str, Any]) -> None:
        src = str(attrs.get("src") or "")
        bundle = self.win.ctl.bundle
        if not src.startswith("asset:") or src[6:] not in bundle.assets:
            QMessageBox.information(self.win, "Annotate", "This picture is not stored in the document.")
            return
        aid = src[6:]
        asset = bundle.assets.get(aid)
        sketch = asset.kind == "sketch"
        try:
            dlg = AnnotateDialog(asset.data, bundle.annotations.get(aid), sketch, self.win)
        except P.LayerError as exc:
            QMessageBox.warning(self.win, "Annotate", str(exc))
            return
        if self.win._exec_dialog(dlg) != QDialog.DialogCode.Accepted or dlg.result_layer is None:
            return
        new_aid = aid
        if sketch and dlg.picture != asset.data:  # the canvas was resized
            new_aid = bundle.assets.add(dlg.picture, "sketch.png", "image/png", "sketch")
            self.win.editor.command("setAttrsAt", pos=pos, type="figure", attrs={"src": "asset:" + new_aid})
        self.set_layer(new_aid, dlg.result_layer)

    def set_layer(self, aid: str, layer: Dict[str, Any]) -> None:
        bundle = self.win.ctl.bundle
        if P.is_empty(layer):
            if bundle.annotations.pop(aid, None) is None:
                return
        else:
            bundle.annotations[aid] = layer
        self.win.ctl.dirty_extra = True
        self.push_versions()
        self.win._update_title()

    def insert_sketch(self) -> None:
        dlg = AnnotateDialog(P.blank_png(), None, True, self.win)
        if self.win._exec_dialog(dlg) != QDialog.DialogCode.Accepted or dlg.result_layer is None:
            return
        aid = self.win.ctl.bundle.assets.add(dlg.picture, "sketch.png", "image/png", "sketch")
        self.set_layer(aid, dlg.result_layer)
        node = {"type": "figure", "attrs": {**S.attrs_of({"type": "figure"}), "src": "asset:" + aid},
                "content": [{"type": "caption"}]}
        self.win.editor.insert(node)

    def _add_picture(self, data: bytes, name: str, mime: str) -> str:
        aid = self.win.ctl.bundle.assets.add(data, name, mime, "picture")
        self.win.ctl.dirty_extra = True
        return "asset:" + aid

    def edit_grid(self, pos: int, attrs: Dict[str, Any]) -> None:
        dlg = GridDialog(list(attrs.get("images") or []), int(attrs.get("cols") or 2), self._data, self._add_picture, self.win)
        if self.win._exec_dialog(dlg) != QDialog.DialogCode.Accepted:
            return
        images, cols = dlg.grid_result()
        self.win.editor.command("setAttrsAt", pos=pos, type="gridFigure", attrs={"images": images, "cols": cols})

    def insert_grid(self) -> None:
        dlg = GridDialog([], 2, self._data, self._add_picture, self.win)
        if self.win._exec_dialog(dlg) != QDialog.DialogCode.Accepted:
            return
        images, cols = dlg.grid_result()
        self.win.editor.insert({"type": "gridFigure", "attrs": {"id": None, "cols": cols, "images": images},
                                "content": [{"type": "caption"}]})
