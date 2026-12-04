"""Per-user settings (``<user data>/settings.json``)."""

from __future__ import annotations

import os
from typing import Any, Dict, Optional

from pyshared.app.settings import JsonSettings

from .paths import user_data_dir

DEFAULTS: Dict[str, Any] = {
    "python_executable": None,      # the user's own Python for code blocks (M3)
    "recent_files": [],
    "keep_backup_on_save": True,
    "autosave_minutes": 2,          # recovery snapshots of unsaved work (0 = off)
    "window_geometry": None,
    "window_state": None,
    "show_outline": True,
    "pysheet_executable": None,     # PySheet.exe for editing embedded .pysheet workbooks (M8; else python -m pysheet)
}


class AppSettings(JsonSettings):
    DEFAULTS = DEFAULTS

    def __init__(self, path: Optional[str] = None):
        super().__init__(path or os.path.join(user_data_dir(), "settings.json"))
