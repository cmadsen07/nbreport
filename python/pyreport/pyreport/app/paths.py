"""Locations of PyReport's per-user data (portable mode as in PySheet; see pyshared.app.paths)."""

from __future__ import annotations

import os

from pyshared.app import paths as _paths

IDENTITY = _paths.AppIdentity(
    name="PyReport",
    slug="pyreport",
    env_prefix="PYREPORT",
    source_root=os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
)


def app_dir() -> str:
    return _paths.app_dir(IDENTITY)


def user_data_dir() -> str:
    return _paths.user_data_dir(IDENTITY)


def docs_dir() -> str:
    """The user guide: ``docs/`` in the project folder, next to the portable build or inside it."""
    import sys

    candidates = [os.path.join(app_dir(), "docs")]
    if getattr(sys, "_MEIPASS", None):
        candidates.append(os.path.join(sys._MEIPASS, "docs"))
    for path in candidates:
        if os.path.isdir(path):
            return path
    return candidates[0]
