"""Locations of per-user application data.

Each application describes itself with an :class:`AppIdentity`.

Portable mode: if a file named ``portable.txt`` exists next to the
application (or ``<PREFIX>_PORTABLE_DIR`` is set), settings and the trust
store live in a ``userdata`` folder beside it.  Otherwise the platform's
per-user configuration directory is used.  ``<PREFIX>_DATA_DIR`` overrides
both (tests use it).
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass


@dataclass(frozen=True)
class AppIdentity:
    name: str          # "PySheet": folder name on Windows and macOS
    slug: str          # "pysheet": folder name on Linux, log file name
    env_prefix: str    # "PYSHEET": environment variable prefix
    source_root: str   # source checkouts: folder treated as the application folder


def app_dir(identity: AppIdentity) -> str:
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return identity.source_root


def user_data_dir(identity: AppIdentity) -> str:
    override = os.environ.get(identity.env_prefix + "_DATA_DIR")
    portable = os.environ.get(identity.env_prefix + "_PORTABLE_DIR")
    if override:
        path = override
    elif portable:
        path = os.path.join(portable, "userdata")
    elif os.path.exists(os.path.join(app_dir(identity), "portable.txt")):
        path = os.path.join(app_dir(identity), "userdata")
    elif sys.platform == "win32":
        path = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), identity.name)
    elif sys.platform == "darwin":
        path = os.path.expanduser("~/Library/Application Support/" + identity.name)
    else:
        path = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), identity.slug)
    os.makedirs(path, exist_ok=True)
    return path
