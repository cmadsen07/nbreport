"""Autosave snapshots and crash recovery.

While a document has unsaved changes the application periodically writes a
recovery snapshot (a normal document file plus a small JSON description) to
a recovery folder.  Snapshots are deleted after a successful save and on
normal exit.  Snapshots left behind by a process that is no longer running
are offered for restoration at the next start.

The manager does not know the document type: the application passes the
serialised archive members and a ``write_members(members, path)`` function.
"""

from __future__ import annotations

import json
import os
import sys
import time
import uuid
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional

WriteMembers = Callable[[Dict[str, bytes], str], None]


def pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if pid == os.getpid():
        return True
    if sys.platform == "win32":
        import ctypes

        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        handle = ctypes.windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
            ok = ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
            return bool(ok) and code.value == STILL_ACTIVE
        finally:
            ctypes.windll.kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


@dataclass
class RecoveryEntry:
    snapshot: str           # path of the document snapshot
    meta_path: str
    original_path: Optional[str]
    saved_at: float
    document_id: str
    trusted: bool
    fingerprint: str
    pid: int
    untitled: str = "Untitled document"

    @property
    def workbook_id(self) -> str:  # PySheet name
        return self.document_id

    @property
    def title(self) -> str:
        return os.path.basename(self.original_path) if self.original_path else self.untitled


class RecoveryManager:
    def __init__(self, directory: str, write_members: WriteMembers, suffix: str,
                 untitled: str = "Untitled document", id_key: str = "document_id"):
        self.directory = directory
        os.makedirs(self.directory, exist_ok=True)
        self.session = uuid.uuid4().hex[:12]
        self._write_members = write_members
        self.suffix = suffix
        self.untitled = untitled
        self.id_key = id_key  # JSON key of the document id ("workbook_id" in PySheet)

    def _paths(self, document_id: str):
        base = os.path.join(self.directory, "%s-%s" % (self.session, document_id))
        return base + self.suffix, base + ".json"

    def prepare(self, members: Dict[str, bytes], document_id: str, original_path: Optional[str],
                trusted: bool, fingerprint: str) -> dict:
        """Package already serialised members as a snapshot job (fast; GUI thread)."""
        return {"members": members, "document_id": document_id, "info": {
            "original_path": original_path, "saved_at": time.time(), self.id_key: document_id,
            "trusted": bool(trusted), "fingerprint": fingerprint, "pid": os.getpid(), "session": self.session}}

    def write_snapshot(self, job: dict) -> str:
        """Write a prepared snapshot (slow part; safe on a worker thread)."""
        snap, meta = self._paths(job["document_id"])
        self._write_members(job["members"], snap)
        info = job["info"]
        tmp = meta + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(info, fh)
        os.replace(tmp, meta)
        return snap

    def discard(self, document_id: str) -> None:
        for p in self._paths(document_id):
            try:
                os.remove(p)
            except OSError:
                pass

    def discard_all_own(self) -> None:
        for name in os.listdir(self.directory):
            if name.startswith(self.session + "-"):
                try:
                    os.remove(os.path.join(self.directory, name))
                except OSError:
                    pass

    def orphans(self) -> List[RecoveryEntry]:
        """Snapshots of other sessions whose process is gone (newest first)."""
        out = []
        for name in os.listdir(self.directory):
            if not name.endswith(".json"):
                continue
            meta_path = os.path.join(self.directory, name)
            try:
                with open(meta_path, "r", encoding="utf-8") as fh:
                    info = json.load(fh)
            except (OSError, ValueError):
                continue
            if not isinstance(info, dict):
                continue
            if info.get("session") == self.session or pid_alive(int(info.get("pid", 0))):
                continue
            snap = meta_path[:-5] + self.suffix
            if not os.path.exists(snap):
                continue
            out.append(RecoveryEntry(snap, meta_path, info.get("original_path"), float(info.get("saved_at", 0)),
                                     str(info.get(self.id_key, "")), bool(info.get("trusted")),
                                     str(info.get("fingerprint", "")), int(info.get("pid", 0)), self.untitled))
        out.sort(key=lambda e: -e.saved_at)
        return out

    @staticmethod
    def delete(entry: RecoveryEntry) -> None:
        for p in (entry.snapshot, entry.meta_path):
            try:
                os.remove(p)
            except OSError:
                pass
