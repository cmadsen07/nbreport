"""ZIP document containers: allow-listed reading and atomic, verified writing.

Writing (:func:`write_members`): compress into a temporary file next to the
target, verify it with a caller-supplied ``validate(path)`` (normally the
application's own loader), then atomically swap it in.  Shares that allow
modifying but not replacing files get the verified content written in place.

Reading (:class:`Archive`): member names must match an allow-list, paths may
not escape the archive, and sizes and compression ratios are bounded.
Nothing here executes code or unpickles.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import tempfile
import time
import zipfile
from typing import Any, Callable, Dict, Iterable, Optional, Pattern, Type

MAX_MEMBERS = 200_000
MAX_MEMBER_SIZE = 2 * 1024 ** 3
MAX_TOTAL_SIZE = 8 * 1024 ** 3
MAX_JSON_SIZE = 512 * 1024 ** 2
MAX_RATIO = 2000  # uncompressed / compressed, for members > 1 MiB

log = logging.getLogger(__name__)


class ContainerError(Exception):
    """The file is not a valid container (corrupt, malicious or unsupported), or could not be saved."""


def json_bytes(obj: Any) -> bytes:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")


# ---------------------------------------------------------------------------
# Save
# ---------------------------------------------------------------------------


def replace_with_retry(src: str, dst: str, attempts: int = 20) -> None:
    """os.replace with retries: on Windows a virus scanner, indexer or sync
    client may briefly hold the target open (sharing violation)."""
    for i in range(attempts):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if i == attempts - 1:
                raise
            time.sleep(0.05 * (i + 1))


_NO_REPLACE: set = set()  # files whose folder refused replacing (this session)


class _KeepTemp(Exception):
    """The temporary file holds the only intact copy: do not delete it."""


def write_members(members: Dict[str, bytes], path: str, keep_backup: bool = False,
                  validate: Optional[Callable[[str], Any]] = None,
                  error_cls: Type[Exception] = ContainerError, what: str = "document") -> None:
    """Write serialised members to *path*: compress, write a temporary file,
    verify it with *validate*, swap it in.  Touches no document object, so it
    can run on a background thread while the user keeps working.

    ``manifest.json`` (if present) is written first so file sniffers find it
    quickly; large ``.bin`` members are stored uncompressed.
    """
    directory = os.path.dirname(os.path.abspath(path)) or "."
    fd, tmp = tempfile.mkstemp(prefix=".~" + os.path.basename(path) + ".", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(fd, "wb") as fh:
            with zipfile.ZipFile(fh, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
                order = (["manifest.json"] if "manifest.json" in members else []) + sorted(
                    n for n in members if n != "manifest.json")
                for name in order:
                    data = members[name]
                    method = zipfile.ZIP_STORED if name.endswith(".bin") and len(data) > (1 << 20) else zipfile.ZIP_DEFLATED
                    info = zipfile.ZipInfo(name, date_time=(2020, 1, 1, 0, 0, 0))
                    info.compress_type = method
                    info.external_attr = 0o644 << 16
                    zf.writestr(info, data)
            fh.flush()
            os.fsync(fh.fileno())
        # Validate by reading back before replacing the original.
        if validate is not None:
            validate(tmp)
        key = os.path.normcase(os.path.abspath(path))
        if key in _NO_REPLACE and os.path.exists(path):
            # known share without delete rights: skip the doomed rename retries
            _overwrite_in_place(tmp, path, keep_backup, PermissionError("replacing is not permitted here"),
                                validate, error_cls, what)
            return
        if keep_backup and os.path.exists(path):
            backup = path + ".bak"
            try:
                replace_with_retry(path, backup, attempts=3)
            except OSError:
                pass
        try:
            replace_with_retry(tmp, path, attempts=8)
        except PermissionError as exc:
            _NO_REPLACE.add(key)
            # Some network shares allow modifying files but not deleting or
            # renaming over them ("access denied" when replacing).  Write the
            # validated content into the existing file instead.
            _overwrite_in_place(tmp, path, keep_backup, exc, validate, error_cls, what)
    except _KeepTemp as exc:
        raise error_cls(str(exc)) from exc.__cause__
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _overwrite_in_place(tmp: str, path: str, keep_backup: bool, original: BaseException,
                        validate: Optional[Callable[[str], Any]], error_cls: Type[Exception], what: str) -> None:
    log.warning("replacing %s was denied (%s); writing the file in place", path, original)
    with open(tmp, "rb") as fh:
        data = fh.read()
    if keep_backup and os.path.exists(path):
        try:
            shutil.copyfile(path, path + ".bak")
        except OSError as exc:
            log.warning("could not write backup %s.bak: %s", path, exc)
    started = False
    try:
        with open(path, "r+b" if os.path.exists(path) else "wb") as fh:
            started = True
            fh.seek(0)
            fh.write(data)
            fh.truncate()
            fh.flush()
            os.fsync(fh.fileno())
    except OSError as exc:
        message = ("Could not save %s: replacing the file was denied (%s) and writing it directly failed too (%s). "
                   "Save to another folder or check your permissions on this share." % (path, original, exc))
        if started:
            raise _KeepTemp(message + " A complete copy of your %s is in %s." % (what, tmp)) from exc
        raise error_cls(message) from exc
    if validate is not None:
        validate(path)  # verify what landed on the share
    try:
        os.unlink(tmp)
    except OSError:
        # Not even our own temporary file may be deleted: empty it so it
        # does not keep a copy of the document around.
        try:
            with open(tmp, "wb"):
                pass
        except OSError:
            pass


# ---------------------------------------------------------------------------
# Load
# ---------------------------------------------------------------------------


class Archive:
    """A ZIP file whose members were checked against *allowed* name patterns and size limits."""

    def __init__(self, zf: zipfile.ZipFile, allowed: Iterable[Pattern[str]],
                 error_cls: Type[Exception] = ContainerError, max_members: int = MAX_MEMBERS,
                 max_member_size: int = MAX_MEMBER_SIZE, max_total_size: int = MAX_TOTAL_SIZE,
                 max_json_size: int = MAX_JSON_SIZE, max_ratio: float = MAX_RATIO):
        self.zf = zf
        self.error_cls = error_cls
        self.max_member_size = max_member_size
        self.max_json_size = max_json_size
        allowed = list(allowed)
        infos = zf.infolist()
        if len(infos) > max_members:
            raise error_cls("too many archive members")
        total = 0
        self.infos: Dict[str, zipfile.ZipInfo] = {}
        for info in infos:
            name = info.filename
            if info.is_dir():
                continue
            if name.startswith("/") or "\\" in name or ".." in name.split("/") or ":" in name:
                raise error_cls("unsafe member path %r" % name)
            if not any(p.match(name) for p in allowed):
                raise error_cls("unexpected member %r" % name)
            if name in self.infos:
                raise error_cls("duplicate member %r" % name)
            if info.flag_bits & 0x1:
                raise error_cls("encrypted members are not supported")
            if info.file_size > max_member_size:
                raise error_cls("member %r too large" % name)
            if info.file_size > (1 << 20) and info.compress_size and info.file_size / info.compress_size > max_ratio:
                raise error_cls("member %r has a suspicious compression ratio" % name)
            total += info.file_size
            if total > max_total_size:
                raise error_cls("archive too large")
            self.infos[name] = info

    def names(self):
        return list(self.infos)

    def has(self, name: str) -> bool:
        return name in self.infos

    def read(self, name: str, limit: Optional[int] = None) -> bytes:
        limit = self.max_member_size if limit is None else limit
        info = self.infos.get(name)
        if info is None:
            raise self.error_cls("missing member %r" % name)
        with self.zf.open(info) as fh:
            data = fh.read(limit + 1)
        if len(data) > limit or len(data) != info.file_size:
            raise self.error_cls("member %r size mismatch" % name)
        return data

    def json(self, name: str) -> Any:
        try:
            return json.loads(self.read(name, self.max_json_size).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise self.error_cls("invalid JSON in %r: %s" % (name, exc)) from None

    def text(self, name: str) -> str:
        try:
            return self.read(name).decode("utf-8")
        except UnicodeDecodeError:
            raise self.error_cls("member %r is not UTF-8 text" % name) from None
