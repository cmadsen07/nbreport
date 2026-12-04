"""Application log file (user data folder / logs / pyreport.log)."""

from __future__ import annotations

import logging

from pyshared.app import logs as _logs

from .paths import user_data_dir


def setup_logging() -> str:
    return _logs.setup_logging(user_data_dir(), "pyreport")


log = logging.getLogger("pyreport")
