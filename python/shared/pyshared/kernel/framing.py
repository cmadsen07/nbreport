"""Binary message framing for the worker pipe protocol.

Frame layout (all integers little-endian)::

    u32  magic   0x50534B31 ('PSK1')
    u32  header length H
    H    UTF-8 JSON header (a dict with at least a "type" key)
    u32  blob count N
    N x (u64 length L, L bytes)

JSON carries the message structure; blobs carry binary payloads referenced
from encoded values (see :mod:`pyshared.kernel.values`).  No pickle is used on
either side of the channel.
"""

from __future__ import annotations

import json
import struct
import threading
from typing import Any, BinaryIO, Dict, List, Optional, Tuple

MAGIC = 0x50534B31
MAX_HEADER = 256 * 1024 * 1024
MAX_BLOB = 4 * 1024 * 1024 * 1024
MAX_BLOBS_PER_FRAME = 1_000_000

_U32 = struct.Struct("<I")
_U64 = struct.Struct("<Q")


class FramingError(IOError):
    pass


class ChannelClosed(EOFError):
    pass


def _read_exact(stream: BinaryIO, n: int) -> bytes:
    chunks = []
    remaining = n
    while remaining:
        chunk = stream.read(remaining)
        if not chunk:
            raise ChannelClosed("channel closed")
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


def write_frame(stream: BinaryIO, header: Dict[str, Any], blobs: Optional[List[bytes]] = None) -> None:
    blobs = blobs or []
    head = json.dumps(header, separators=(",", ":"), allow_nan=False).encode("utf-8")
    parts = [_U32.pack(MAGIC), _U32.pack(len(head)), head, _U32.pack(len(blobs))]
    for b in blobs:
        parts.append(_U64.pack(len(b)))
        parts.append(b)
    stream.write(b"".join(parts))
    stream.flush()


def read_frame(stream: BinaryIO) -> Tuple[Dict[str, Any], List[bytes]]:
    (magic,) = _U32.unpack(_read_exact(stream, 4))
    if magic != MAGIC:
        raise FramingError("bad frame magic 0x%08x (stray output on protocol channel?)" % magic)
    (hlen,) = _U32.unpack(_read_exact(stream, 4))
    if hlen > MAX_HEADER:
        raise FramingError("frame header too large")
    header = json.loads(_read_exact(stream, hlen).decode("utf-8"))
    if not isinstance(header, dict) or "type" not in header:
        raise FramingError("frame header must be an object with a 'type'")
    (count,) = _U32.unpack(_read_exact(stream, 4))
    if count > MAX_BLOBS_PER_FRAME:
        raise FramingError("too many blobs in frame")
    blobs = []
    for _ in range(count):
        (blen,) = _U64.unpack(_read_exact(stream, 8))
        if blen > MAX_BLOB:
            raise FramingError("blob too large")
        blobs.append(_read_exact(stream, blen))
    return header, blobs


class FrameWriter:
    """Thread-safe frame writer."""

    def __init__(self, stream: BinaryIO):
        self._stream = stream
        self._lock = threading.Lock()

    def send(self, header: Dict[str, Any], blobs: Optional[List[bytes]] = None) -> None:
        with self._lock:
            write_frame(self._stream, header, blobs)
