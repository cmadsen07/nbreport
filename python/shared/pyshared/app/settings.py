"""Per-user application settings stored as JSON.

Subclasses declare ``DEFAULTS``; only those keys are read and written, so a
settings file written by another version never injects unknown keys.
"""

from __future__ import annotations

import json
import os
import tempfile
from typing import Any, Dict, List

MAX_RECENT = 12


class JsonSettings:
    DEFAULTS: Dict[str, Any] = {"recent_files": []}
    MAX_RECENT = MAX_RECENT

    def __init__(self, path: str):
        self.path = path
        self.data: Dict[str, Any] = dict(self.DEFAULTS)
        self.load()

    def load(self) -> None:
        try:
            with open(self.path, "r", encoding="utf-8") as fh:
                stored = json.load(fh)
            if isinstance(stored, dict):
                for k, v in stored.items():
                    if k in self.DEFAULTS:
                        self.data[k] = v
        except (OSError, ValueError):
            pass

    def save(self) -> None:
        directory = os.path.dirname(self.path) or "."
        os.makedirs(directory, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=directory, prefix=".settings.", suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(self.data, fh, indent=2)
        os.replace(tmp, self.path)

    def get(self, key: str) -> Any:
        return self.data.get(key, self.DEFAULTS.get(key))

    def set(self, key: str, value: Any) -> None:
        if key not in self.DEFAULTS:
            raise KeyError(key)
        self.data[key] = value
        self.save()

    def add_recent(self, path: str) -> None:
        path = os.path.abspath(path)
        recent: List[str] = [p for p in self.get("recent_files") or [] if p != path]
        recent.insert(0, path)
        self.set("recent_files", recent[: self.MAX_RECENT])
