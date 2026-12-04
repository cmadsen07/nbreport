"""Locations of PySheet's per-user data.

Portable mode: if a file named ``portable.txt`` exists next to the
application (or ``PYSHEET_PORTABLE_DIR`` is set), settings and the trust
store live in a ``userdata`` folder beside it.  Otherwise the platform's
per-user configuration directory is used.  See :mod:`pyshared.app.paths`.
"""

from __future__ import annotations

import os

from pyshared.app import paths as _paths

IDENTITY = _paths.AppIdentity(
    name="PySheet",
    slug="pysheet",
    env_prefix="PYSHEET",
    source_root=os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
)


def app_dir() -> str:
    return _paths.app_dir(IDENTITY)


def user_data_dir() -> str:
    return _paths.user_data_dir(IDENTITY)
