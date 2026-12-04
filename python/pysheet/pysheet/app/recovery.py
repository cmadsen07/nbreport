"""Autosave snapshots and crash recovery for workbooks.

While a workbook has unsaved changes the application periodically writes a
recovery snapshot (a normal .pysheet file plus a small JSON description) to
``<user data>/recovery``.  Snapshots are deleted after a successful save and
on normal exit.  Snapshots left behind by a process that is no longer
running are offered for restoration at the next start.

The mechanics live in :mod:`pyshared.app.recovery`.
"""

from __future__ import annotations

import os
from typing import Optional

from pyshared.app import recovery as _recovery
from pyshared.app.recovery import RecoveryEntry, pid_alive  # noqa: F401  (re-exported)

from pysheet.core.workbook import Workbook
from pysheet.persistence.workbook_file import load_workbook
from pysheet.security.trust import fingerprint

from .paths import user_data_dir


def _write_members(members, path: str) -> None:
    from pysheet.persistence.workbook_file import write_members

    write_members(members, path, keep_backup=False)


class RecoveryManager(_recovery.RecoveryManager):
    def __init__(self, directory: Optional[str] = None):
        super().__init__(directory or os.path.join(user_data_dir(), "recovery"), _write_members, ".pysheet",
                         untitled="Untitled workbook", id_key="workbook_id")

    def save_snapshot(self, wb: Workbook, original_path: Optional[str], trusted: bool) -> str:
        return self.write_snapshot(self.prepare_snapshot(wb, original_path, trusted))

    def prepare_snapshot(self, wb: Workbook, original_path: Optional[str], trusted: bool) -> dict:
        """Serialise the workbook now (fast; GUI thread)."""
        from pysheet.persistence.workbook_file import build_members

        return self.prepare(build_members(wb), wb.id, original_path, trusted, fingerprint(wb))

    @staticmethod
    def load(entry: RecoveryEntry) -> Workbook:
        return load_workbook(entry.snapshot)
