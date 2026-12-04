"""Global (per-user) application settings stored as JSON."""

from __future__ import annotations

import os
from typing import Any, Dict, Optional

from pyshared.app.settings import JsonSettings

from .paths import user_data_dir

DEFAULTS: Dict[str, Any] = {
    "python_executable": None,      # global default environment (None = bundled)
    "recent_files": [],
    "shortcuts": {},                # action id -> key sequence (overrides)
    "font_family": None,
    "font_size": None,
    "keep_backup_on_save": True,
    "autosave_minutes": 2,          # recovery snapshots of unsaved work (0 = off)
    "prompt_trust_on_open": True,   # ask when opening a workbook with untrusted code
    "cancel_grace_seconds": 5.0,
    # Copying / filling formulas: adjust relative cell("A1") references
    # ("ask", "always" or "never"); $ parts (cell("$A$1")) never move.
    "adjust_references_on_copy": "ask",
    # Formula bar height for multi-line code: "always" grow to fit (up to 8
    # lines), "editing" grow only while editing in it, "never" stay one line.
    "formula_bar_expand": "editing",
    # Pasting a picture into the grid floats it over the sheet (else: in the cell).
    "paste_images_floating": True,
    "window_geometry": None,
    "window_state": None,
}
MAX_RECENT = 12


class AppSettings(JsonSettings):
    DEFAULTS = DEFAULTS
    MAX_RECENT = MAX_RECENT

    def __init__(self, path: Optional[str] = None):
        super().__init__(path or os.path.join(user_data_dir(), "settings.json"))
