"""Trusted-document store.

A document is trusted when the SHA-256 fingerprint of its *executable
content* matches a fingerprint the user has trusted.  Any change to
executable content made outside the application therefore requires trust
again; edits made by the user in a trusted session are re-trusted
automatically on save.

Documents are duck-typed (:class:`Trustable`): PySheet workbooks and PyReport
reports both provide ``id``, ``has_executable_content()`` and
``executable_items()``.

Trust is **not a sandbox**: trusted code runs with the user's OS permissions.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import threading
import time
from typing import Dict, Iterable, Optional, Tuple

try:  # Python 3.8+: typing.Protocol
    from typing import Protocol
except ImportError:  # pragma: no cover
    Protocol = object  # type: ignore


class Trustable(Protocol):
    id: str

    def has_executable_content(self) -> bool: ...

    def executable_items(self) -> Iterable[Tuple[str, Optional[str]]]: ...


def fingerprint_items(items: Iterable[Tuple[str, Optional[str]]]) -> str:
    """SHA-256 over (name, source) pairs, length-prefixed so boundaries cannot be forged."""
    h = hashlib.sha256()
    for name, src in items:
        for part in (name, src or ""):
            data = part.encode("utf-8")
            h.update(len(data).to_bytes(8, "little"))
            h.update(data)
    return h.hexdigest()


def fingerprint(doc: Trustable) -> str:
    return fingerprint_items(doc.executable_items())


class TrustStore:
    """Fingerprints the user trusted, kept in a JSON file (one per application)."""

    def __init__(self, path: str, id_key: str = "document_id"):
        self.path = path
        self.id_key = id_key  # metadata key for the document id ("workbook_id" in PySheet)
        self._lock = threading.Lock()
        self._data: Dict[str, Dict[str, object]] = self._read()

    def _read(self) -> Dict[str, Dict[str, object]]:
        try:
            with open(self.path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data, dict) and isinstance(data.get("fingerprints"), dict):
                return data["fingerprints"]
        except (OSError, ValueError):
            pass
        return {}

    def _write(self) -> None:
        directory = os.path.dirname(self.path) or "."
        os.makedirs(directory, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=directory, prefix=".trust.", suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump({"version": 1, "fingerprints": self._data}, fh, indent=1)
        os.replace(tmp, self.path)

    def is_trusted(self, doc: Trustable) -> bool:
        if not doc.has_executable_content():
            return True
        return fingerprint(doc) in self._data

    def trust(self, doc: Trustable, path: Optional[str] = None, fp: Optional[str] = None) -> str:
        """Trust *doc* (or the version with fingerprint *fp*, e.g. the one just saved)."""
        fp = fp or fingerprint(doc)
        with self._lock:
            self._data[fp] = {self.id_key: doc.id, "path": path, "trusted_at": int(time.time())}
            self._prune()
            self._write()
        return fp

    def revoke(self, doc: Trustable) -> None:
        with self._lock:
            ids = [fp for fp, meta in self._data.items() if meta.get(self.id_key) == doc.id]
            for fp in ids:
                self._data.pop(fp, None)
            self._write()

    def entries(self):
        """[(fingerprint, metadata dict)] newest first."""
        with self._lock:
            items = list(self._data.items())
        return sorted(items, key=lambda kv: -int(kv[1].get("trusted_at", 0)))

    def revoke_fingerprint(self, fp: str) -> None:
        with self._lock:
            self._data.pop(fp, None)
            self._write()

    def clear(self) -> None:
        with self._lock:
            self._data.clear()
            self._write()

    def _prune(self, keep: int = 5000) -> None:
        if len(self._data) > keep:
            items = sorted(self._data.items(), key=lambda kv: kv[1].get("trusted_at", 0))
            for fp, _ in items[: len(self._data) - keep]:
                self._data.pop(fp, None)
