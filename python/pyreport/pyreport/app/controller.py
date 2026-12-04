"""The open document: bundle, file path, unsaved state, saving and recovery (no Qt here)."""

from __future__ import annotations

import copy
import os
import threading
from typing import Any, Callable, Dict, List, Optional

from pyshared.app.recovery import RecoveryEntry, RecoveryManager
from pyshared.security.trust import fingerprint

from pyreport.model import schema as S
from pyreport.model.editor_json import from_editor, to_editor
from pyreport.persistence.bundle import (
    EXTENSION, Bundle, BundleError, build_members, load_bundle, new_bundle, write_members,
)

from .logs import log
from .paths import user_data_dir

Node = Dict[str, Any]


def _write_snapshot(members: Dict[str, bytes], path: str) -> None:
    write_members(members, path, keep_backup=False)


def recovery_manager(directory: Optional[str] = None) -> RecoveryManager:
    return RecoveryManager(directory or os.path.join(user_data_dir(), "recovery"), _write_snapshot, EXTENSION,
                           untitled="Untitled report")


class SaveJob:
    """A save in progress: members are built on the GUI thread, written on a worker thread."""

    def __init__(self, members: Dict[str, bytes], path: str, keep_backup: bool, content: Node):
        self.members = members
        self.path = path
        self.keep_backup = keep_backup
        self.content = content          # the document as saved, to know when it is unsaved again
        self.meta: Dict[str, Any] = {}
        self.error: Optional[BaseException] = None
        self.done = threading.Event()


class DocumentController:
    def __init__(self, bundle: Optional[Bundle] = None, path: Optional[str] = None):
        self.bundle = bundle or new_bundle()
        self.path = path
        self._saved_content: Node = S.normalize(self.bundle.document.doc)
        self._saved_meta: Dict[str, Any] = copy.deepcopy(self.bundle.document.meta)
        self.save_job: Optional[SaveJob] = None
        self.warnings: List[str] = []
        self.dirty_extra = False   # changes outside the text (assets added, recovery restored, ...)

    # ------------------------------------------------------------ state
    @property
    def document(self):
        return self.bundle.document

    @property
    def title(self) -> str:
        return os.path.basename(self.path) if self.path else "Untitled report"

    @property
    def dirty(self) -> bool:
        return (self.dirty_extra or S.normalize(self.document.doc) != self._saved_content
                or self.document.meta != self._saved_meta)

    def editor_doc(self) -> Node:
        return to_editor(self.document.doc)

    def update_from_editor(self, editor_json: Node) -> List[str]:
        """Take the editor's document. Raises SchemaError if it is not valid (nothing changes then)."""
        doc = from_editor(editor_json)
        return self.document.set_content(doc)

    def set_markdown(self, text: str) -> List[str]:
        """Replace the document from the Source view (front matter included)."""
        from pyreport.model.document import ReportDocument

        new, warnings = ReportDocument.from_markdown(text, self.document.id)
        self.document.meta = new.meta
        self.document.doc = new.doc
        return warnings

    def markdown(self) -> str:
        return self.document.to_markdown()

    # ------------------------------------------------------------ assets
    def add_picture(self, data: bytes, name: str, mime: str) -> Node:
        """Store a picture and return the editor JSON of a figure showing it."""
        aid = self.bundle.assets.add(data, name, mime, "picture")
        self.dirty_extra = True
        return {"type": "figure", "attrs": {**S.attrs_of({"type": "figure"}), "src": "asset:" + aid},
                "content": [{"type": "caption"}]}

    def asset(self, aid: str):
        if aid in self.bundle.assets:
            a = self.bundle.assets.get(aid)
            return a.data, a.mime
        return None

    # ------------------------------------------------------------ files
    @classmethod
    def open(cls, path: str) -> "DocumentController":
        bundle, warnings = load_bundle(path)
        c = cls(bundle, os.path.abspath(path))
        c.warnings = warnings
        if warnings:
            log.warning("opened %s with warnings: %s", path, "; ".join(warnings))
        return c

    def start_save(self, path: Optional[str] = None, keep_backup: bool = True) -> SaveJob:
        """Snapshot now (fast) and write in the background; call :meth:`finish_save` when done."""
        path = path or self.path
        if not path:
            raise ValueError("no file name")
        if self.save_job is not None and not self.save_job.done.is_set():
            raise RuntimeError("a save is already running")
        members = build_members(self.bundle)  # raises BundleError if the document cannot be written
        job = SaveJob(members, os.path.abspath(path), keep_backup, S.normalize(self.document.doc))
        job.meta = copy.deepcopy(self.document.meta)
        self.save_job = job

        def run():
            try:
                write_members(job.members, job.path, job.keep_backup)
            except BaseException as exc:  # reported by finish_save
                job.error = exc
            finally:
                job.done.set()

        threading.Thread(target=run, name="pyreport-save", daemon=True).start()
        return job

    def finish_save(self, job: SaveJob) -> None:
        """Apply a finished save (GUI thread). Raises the error the save hit, if any."""
        job.done.wait()
        if self.save_job is job:
            self.save_job = None
        if job.error is not None:
            raise job.error
        self.path = job.path
        self._saved_content = job.content
        self._saved_meta = job.meta
        self.dirty_extra = False

    def save(self, path: Optional[str] = None, keep_backup: bool = True) -> None:
        """Save and wait (tests, closing)."""
        self.finish_save(self.start_save(path, keep_backup))

    def wait_for_save(self) -> None:
        job = self.save_job
        if job is not None:
            job.done.wait()

    # ------------------------------------------------------------ recovery
    def recovery_job(self, rec: RecoveryManager) -> dict:
        return rec.prepare(build_members(self.bundle), self.document.id, self.path, False,
                           fingerprint(self.document))

    @classmethod
    def from_recovery(cls, entry: RecoveryEntry) -> "DocumentController":
        bundle, warnings = load_bundle(entry.snapshot)
        c = cls(bundle, entry.original_path)
        c.warnings = warnings
        c.dirty_extra = True  # restored work is unsaved until the user saves it
        return c


__all__ = ["DocumentController", "SaveJob", "recovery_manager", "BundleError"]
