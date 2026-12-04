"""Background pictures: images drawn *behind* the cells of a sheet.

A background picture belongs to the sheet, not to a cell, so every cell it
covers stays an ordinary cell: it can be selected, typed into and formatted
while the picture shows through (empty cells and cells without a fill are
transparent).  Typical uses: a measured plot to read values off, a board
layout or schematic to annotate, a form to fill in.

The picture is positioned like a floating chart: anchored to the top-left
corner of a cell plus an offset in pixels, with a size in pixels at 100 %
zoom.  It moves with its anchor cell when rows or columns are inserted or
deleted above or left of it; it does not stretch when rows or columns are
resized.

Pictures are immutable values; a sheet's list is replaced as a whole by
:class:`SetBackgrounds`, which makes undo exact.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any, Dict, List, Optional, Sequence

from pyshared.kernel.values import ImageValue

from .commands import Command
from .workbook import Workbook

__all__ = ["BackgroundPicture", "BackgroundError", "MAX_BACKGROUNDS", "MIN_SIZE", "MAX_SIZE",
           "normalize_background", "SetBackgrounds", "natural_size", "replace"]

MAX_BACKGROUNDS = 50          # per sheet
MIN_SIZE, MAX_SIZE = 8, 8000  # logical pixels at 100 % zoom
MAX_OFFSET = 4000
OPACITIES = (1.0, 0.75, 0.5, 0.25)


class BackgroundError(ValueError):
    pass


@dataclass(frozen=True)
class BackgroundPicture:
    image: ImageValue
    row: int = 0             # anchor cell (zero-based)
    col: int = 0
    dx: int = 0              # offset from the anchor cell's top-left corner, pixels
    dy: int = 0
    width: int = 100         # pixels at 100 % zoom
    height: int = 100
    opacity: float = 1.0     # 0.1 .. 1.0
    name: str = ""           # shown in menus; the file name when inserted

    @property
    def aspect(self) -> float:
        """Height / width of the image itself (not of the current size)."""
        w, h = natural_size(self.image)
        return h / w

    def label(self) -> str:
        return self.name or "background picture"


def natural_size(image: ImageValue) -> tuple:
    return max(1, int(image.width) or 1), max(1, int(image.height) or 1)


def _int(value: Any, what: str, lo: int, hi: int) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value:
        raise BackgroundError("%s must be a number" % what)
    v = int(round(value))
    if not lo <= v <= hi:
        raise BackgroundError("%s must be between %d and %d" % (what, lo, hi))
    return v


def normalize_background(pic: Any) -> BackgroundPicture:
    """Validate a picture (from the GUI, a file or a script): clamps nothing,
    raises :class:`BackgroundError` with a readable message instead."""
    if not isinstance(pic, BackgroundPicture):
        raise BackgroundError("not a background picture")
    if not isinstance(pic.image, ImageValue) or pic.image.format not in ("png", "svg"):
        raise BackgroundError("a background picture must be a PNG or SVG image")
    opacity = pic.opacity
    if isinstance(opacity, bool) or not isinstance(opacity, (int, float)) or not 0.1 <= float(opacity) <= 1.0:
        raise BackgroundError("opacity must be between 0.1 and 1")
    name = pic.name if isinstance(pic.name, str) else ""
    return replace(
        pic,
        row=_int(pic.row, "row", 0, 1_048_575), col=_int(pic.col, "column", 0, 16_383),
        dx=_int(pic.dx, "horizontal offset", -MAX_OFFSET, MAX_OFFSET),
        dy=_int(pic.dy, "vertical offset", -MAX_OFFSET, MAX_OFFSET),
        width=_int(pic.width, "width", MIN_SIZE, MAX_SIZE), height=_int(pic.height, "height", MIN_SIZE, MAX_SIZE),
        opacity=round(float(opacity), 3), name=name[:200])


def to_record(pic: BackgroundPicture, encoded_image: Any) -> Dict[str, Any]:
    """The JSON record saved in sheets/<id>.json (the image is encoded by the caller)."""
    rec = {"v": encoded_image, "anchor": [pic.row, pic.col], "offset": [pic.dx, pic.dy],
           "width": pic.width, "height": pic.height}
    if pic.opacity != 1.0:
        rec["opacity"] = pic.opacity
    if pic.name:
        rec["name"] = pic.name
    return rec


def from_record(rec: Any, image: Any) -> BackgroundPicture:
    if not isinstance(rec, dict):
        raise BackgroundError("invalid background picture record")
    anchor, offset = rec.get("anchor"), rec.get("offset", [0, 0])
    if not (isinstance(anchor, list) and len(anchor) == 2 and isinstance(offset, list) and len(offset) == 2):
        raise BackgroundError("invalid background picture position")
    if not isinstance(image, ImageValue):
        raise BackgroundError("a background picture must contain an image")
    return normalize_background(BackgroundPicture(
        image, anchor[0], anchor[1], offset[0], offset[1], rec.get("width"), rec.get("height"),
        rec.get("opacity", 1.0), rec.get("name", "")))


class SetBackgrounds(Command):
    """Replace a sheet's background pictures (one undo step)."""

    def __init__(self, sheet_id: str, pictures: Sequence[BackgroundPicture], label: str = "Background picture"):
        self.sheet_id = sheet_id
        self.pictures = [normalize_background(p) for p in pictures]
        if len(self.pictures) > MAX_BACKGROUNDS:
            raise BackgroundError("a sheet can have at most %d background pictures" % MAX_BACKGROUNDS)
        self.label = label
        self.old: Optional[List[BackgroundPicture]] = None

    def do(self, wb: Workbook) -> None:
        self.old = wb.put_backgrounds(self.sheet_id, self.pictures)

    def undo(self, wb: Workbook) -> None:
        wb.put_backgrounds(self.sheet_id, self.old or [])
