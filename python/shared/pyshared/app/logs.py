"""Application log file (``<user data>/logs/<slug>.log``), rotating."""

from __future__ import annotations

import logging
import logging.handlers
import os
from typing import Set

_configured: Set[str] = set()


def setup_logging(user_data: str, slug: str) -> str:
    """Attach a rotating file handler to the ``slug`` logger once; return the log path."""
    directory = os.path.join(user_data, "logs")
    os.makedirs(directory, exist_ok=True)
    path = os.path.join(directory, slug + ".log")
    if slug not in _configured:
        handler = logging.handlers.RotatingFileHandler(path, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        root = logging.getLogger(slug)
        root.setLevel(logging.INFO)
        root.addHandler(handler)
        _configured.add(slug)
    return path
