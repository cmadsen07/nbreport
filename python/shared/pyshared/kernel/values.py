"""Safe, allow-listed value serialization.

Used for three purposes with one format:

* native document files (e.g. PySheet cell values and cached formula results),
* the IPC protocol between the application and worker processes,
* clipboard / snapshot transfer.

A value is encoded into a JSON-compatible *tree* plus a list of binary
*blobs* (NumPy ``.npy`` payloads, raw bytes).  Decoding never unpickles:
NumPy payloads are loaded with ``allow_pickle=False`` and every tagged node
is checked against an explicit allow-list.

Values that are not supported are either rejected (``strict=True``) or turned
into an :class:`OpaqueValue` which keeps only the type name and a bounded
``repr`` so the cell can still display its last known result.
"""

from __future__ import annotations

import datetime as _dt
import decimal
import io
import math
import reprlib
import sys
from typing import Any, List, Optional

MAX_DEPTH = 64
MAX_REPR = 4000
MAX_BLOBS = 100_000


class UnsupportedValueError(TypeError):
    """Raised by strict encoding for values outside the supported set."""


class ValueDecodeError(ValueError):
    """Raised when an encoded tree is malformed or not allow-listed."""


class OpaqueValue:
    """Placeholder for a value that could not be transferred or saved.

    It remembers what the value *was* so the grid can show it, but it carries
    no behaviour of the original object.
    """

    __slots__ = ("type_name", "repr_text")

    def __init__(self, type_name: str, repr_text: str):
        self.type_name = type_name
        self.repr_text = repr_text

    def __repr__(self) -> str:
        return self.repr_text

    def __eq__(self, other: object) -> bool:
        return (
            isinstance(other, OpaqueValue)
            and other.type_name == self.type_name
            and other.repr_text == self.repr_text
        )

    def __hash__(self) -> int:
        return hash((self.type_name, self.repr_text))


class ImageValue:
    """A rendered picture (plot, image) as PNG or SVG bytes.

    ``width``/``height`` are logical pixels; ``scale`` is the ratio between
    the stored bitmap and the logical size (2 = rendered for HiDPI).
    ``meta`` carries optional JSON metadata (e.g. axes geometry and line
    data for interactive read-outs).
    """

    __slots__ = ("data", "format", "width", "height", "scale", "source", "meta")

    MAX_SIDE = 20000

    def __init__(self, data: bytes, format: str = "png", width: int = 0, height: int = 0,
                 scale: float = 1.0, source: str = "", meta: Optional[dict] = None):
        self.data = bytes(data)
        self.format = format
        self.width = int(width)
        self.height = int(height)
        self.scale = float(scale)
        self.source = source
        self.meta = meta

    def __repr__(self) -> str:
        return "<Image %s %d\u00d7%d%s>" % (self.format.upper(), self.width, self.height,
                                             (" from " + self.source) if self.source else "")

    def __eq__(self, other: object) -> bool:
        return isinstance(other, ImageValue) and other.data == self.data and other.format == self.format

    def __hash__(self) -> int:
        return hash((self.format, len(self.data)))

    def _repr_png_(self):  # pragma: no cover - convenience in notebooks/consoles
        return self.data if self.format == "png" else None


_repr = reprlib.Repr()
_repr.maxstring = 200
_repr.maxother = 200
_repr.maxlist = 20
_repr.maxdict = 20


def type_name(value: Any) -> str:
    t = type(value)
    mod = t.__module__
    return t.__qualname__ if mod == "builtins" else "%s.%s" % (mod, t.__qualname__)


def bounded_repr(value: Any, limit: int = MAX_REPR) -> str:
    try:
        text = repr(value)
    except Exception as exc:  # repr itself can fail for user objects
        text = "<%s (repr failed: %s)>" % (type_name(value), exc)
    if len(text) > limit:
        text = text[: limit - 1] + "…"
    return text


def make_opaque(value: Any) -> OpaqueValue:
    return OpaqueValue(type_name(value), bounded_repr(value))


def _module_root(value: Any) -> str:
    return type(value).__module__.partition(".")[0]


def _np():
    import numpy  # noqa: WPS433 - optional dependency

    return numpy


def _pd():
    import pandas  # noqa: WPS433 - optional dependency

    return pandas


def numpy_available() -> bool:
    return "numpy" in sys.modules or _try_import("numpy")


def pandas_available() -> bool:
    return "pandas" in sys.modules or _try_import("pandas")


def _try_import(name: str) -> bool:
    try:
        __import__(name)
        return True
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Encoding
# ---------------------------------------------------------------------------


class _Encoder:
    def __init__(self, blobs: List[bytes], strict: bool, max_depth: int):
        self.blobs = blobs
        self.strict = strict
        self.max_depth = max_depth

    def blob(self, data: bytes) -> int:
        self.blobs.append(bytes(data))
        return len(self.blobs) - 1

    def unsupported(self, value: Any, reason: str = "") -> Any:
        if self.strict:
            msg = "unsupported value type %s" % type_name(value)
            if reason:
                msg += " (%s)" % reason
            raise UnsupportedValueError(msg)
        op = value if isinstance(value, OpaqueValue) else make_opaque(value)
        return {"$t": "opaque", "type": op.type_name, "repr": op.repr_text}

    def enc(self, v: Any, depth: int = 0) -> Any:
        if depth > self.max_depth:
            return self.unsupported(v, "nesting too deep")
        if v is None or isinstance(v, (bool, str)):
            return v
        t = type(v)
        if t is int:
            if -(2 ** 63) <= v < 2 ** 63:
                return v
            return {"$t": "bigint", "v": str(v)}
        if t is float:
            if math.isfinite(v):
                return v
            return {"$t": "float", "v": "nan" if math.isnan(v) else ("inf" if v > 0 else "-inf")}
        if t is list:
            return [self.enc(x, depth + 1) for x in v]
        if t is tuple:
            return {"$t": "tuple", "v": [self.enc(x, depth + 1) for x in v]}
        if t is dict:
            return {"$t": "dict", "v": [[self.enc(k, depth + 1), self.enc(x, depth + 1)] for k, x in v.items()]}
        if t in (set, frozenset):
            return {"$t": t.__name__, "v": [self.enc(x, depth + 1) for x in v]}
        if t is complex:
            return {"$t": "complex", "re": self.enc(v.real), "im": self.enc(v.imag)}
        if t is _dt.datetime:
            node = {"$t": "datetime", "v": v.isoformat()}
            key = getattr(v.tzinfo, "key", None)
            if isinstance(key, str):
                node["zone"] = key
            return node
        if t is _dt.date:
            return {"$t": "date", "v": v.isoformat()}
        if t is _dt.time:
            if v.tzinfo is not None:
                return self.unsupported(v, "timezone-aware time")
            return {"$t": "time", "v": v.isoformat()}
        if t is _dt.timedelta:
            return {"$t": "timedelta", "d": v.days, "s": v.seconds, "us": v.microseconds}
        if t is decimal.Decimal:
            return {"$t": "decimal", "v": str(v)}
        if t in (bytes, bytearray):
            return {"$t": t.__name__, "blob": self.blob(v)}
        if t is OpaqueValue:
            return self.unsupported(v)
        if t is ImageValue:
            return {"$t": "image", "fmt": v.format, "w": v.width, "h": v.height, "scale": v.scale,
                    "src": v.source, "meta": v.meta, "blob": self.blob(v.data)}
        root = _module_root(v)
        if root == "numpy":
            return self.enc_numpy(v, depth)
        if root == "pandas":
            return self.enc_pandas(v, depth)
        return self.unsupported(v)

    # -- numpy -------------------------------------------------------------
    def npy(self, arr: Any) -> int:
        np = _np()
        buf = io.BytesIO()
        np.save(buf, arr, allow_pickle=False)
        return self.blob(buf.getvalue())

    def enc_numpy(self, v: Any, depth: int) -> Any:
        np = _np()
        if isinstance(v, np.ndarray):
            if type(v) is not np.ndarray:  # subclasses (matrix, masked, ...)
                if isinstance(v, np.ma.MaskedArray):
                    return {
                        "$t": "masked",
                        "data": self.enc_numpy(np.asarray(v.data), depth + 1),
                        "mask": self.enc_numpy(np.ma.getmaskarray(v), depth + 1),
                    }
                return self.unsupported(v, "ndarray subclass")
            if v.dtype.hasobject:
                if v.dtype.fields is not None:
                    return self.unsupported(v, "structured array with object fields")
                flat = [self.enc(x, depth + 1) for x in v.ravel(order="C").tolist()]
                return {"$t": "ndarray_obj", "shape": list(v.shape), "v": flat}
            return {"$t": "ndarray", "blob": self.npy(np.ascontiguousarray(v))}
        if isinstance(v, np.generic):
            if isinstance(v, np.object_):
                return self.unsupported(v)
            return {"$t": "npscalar", "blob": self.npy(np.asarray(v))}
        return self.unsupported(v)

    # -- pandas ------------------------------------------------------------
    def enc_pandas(self, v: Any, depth: int) -> Any:
        pd = _pd()
        if isinstance(v, pd.DataFrame):
            return {
                "$t": "dataframe",
                "index": self.enc_index(v.index, depth + 1),
                "columns": self.enc_index(v.columns, depth + 1),
                "data": [self.enc_array(v.iloc[:, i].array, depth + 1) for i in range(v.shape[1])],
            }
        if isinstance(v, pd.Series):
            return {
                "$t": "series",
                "name": self.enc(v.name, depth + 1),
                "index": self.enc_index(v.index, depth + 1),
                "data": self.enc_array(v.array, depth + 1),
            }
        if isinstance(v, pd.Index):
            return {"$t": "pdindex", "v": self.enc_index(v, depth + 1)}
        if isinstance(v, pd.Timestamp):
            if v is pd.NaT:
                return {"$t": "nat"}
            node = {"$t": "timestamp", "v": v.isoformat()}
            if v.tz is not None:
                node["tz"] = str(v.tz)
            return node
        if v is pd.NaT:
            return {"$t": "nat"}
        if v is pd.NA:
            return {"$t": "pdna"}
        if isinstance(v, pd.Timedelta):
            return {"$t": "pdtimedelta", "ns": int(v.value)}
        return self.unsupported(v)

    def enc_index(self, idx: Any, depth: int) -> Any:
        pd = _pd()
        np = _np()
        if isinstance(idx, pd.RangeIndex):
            return {
                "kind": "range",
                "start": int(idx.start),
                "stop": int(idx.stop),
                "step": int(idx.step),
                "name": self.enc(idx.name, depth + 1),
            }
        if isinstance(idx, pd.MultiIndex):
            return {
                "kind": "multi",
                "names": [self.enc(n, depth + 1) for n in idx.names],
                "levels": [self.enc_index(level, depth + 1) for level in idx.levels],
                "codes": [self.npy(np.asarray(c, dtype=np.int64)) for c in idx.codes],
            }
        return {"kind": "index", "name": self.enc(idx.name, depth + 1), "data": self.enc_array(idx.array, depth + 1)}

    def enc_array(self, arr: Any, depth: int) -> Any:
        """Encode a pandas ExtensionArray / NumpyExtensionArray column."""
        pd = _pd()
        np = _np()
        dtype = arr.dtype
        if isinstance(dtype, pd.CategoricalDtype):
            return {
                "dtype": "category",
                "ordered": bool(dtype.ordered),
                "categories": self.enc_index(dtype.categories, depth + 1),
                "codes": self.npy(np.asarray(arr.codes)),
            }
        if isinstance(dtype, pd.DatetimeTZDtype):
            naive = np.asarray(arr.tz_convert("UTC").tz_localize(None), dtype="datetime64[%s]" % dtype.unit)
            return {"dtype": "datetimetz", "tz": str(dtype.tz), "unit": dtype.unit, "npy": self.npy(naive)}
        if isinstance(dtype, np.dtype):
            np_arr = np.asarray(arr)
            if np_arr.dtype.hasobject:
                return {"dtype": "object", "values": [self.enc(x, depth + 1) for x in np_arr.tolist()]}
            return {"dtype": "numpy", "npy": self.npy(np.ascontiguousarray(np_arr))}
        # Any other extension dtype (Int64, boolean, string/str, Float64, ...)
        values = []
        for x in np.asarray(arr.astype(object)).tolist():
            if x is pd.NA:
                values.append({"$t": "pdna"})
            else:
                values.append(self.enc(x, depth + 1))
        return {"dtype": "ext", "name": str(dtype), "values": values}


def encode_value(value: Any, blobs: List[bytes], strict: bool = False, max_depth: int = MAX_DEPTH) -> Any:
    """Encode *value*; binary payloads are appended to *blobs*."""
    return _Encoder(blobs, strict, max_depth).enc(value)


def is_supported_value(value: Any) -> bool:
    try:
        encode_value(value, [], strict=True)
        return True
    except UnsupportedValueError:
        return False
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Decoding
# ---------------------------------------------------------------------------


class _Decoder:
    def __init__(self, blobs: List[bytes], max_depth: int):
        self.blobs = blobs
        self.max_depth = max_depth

    def blob(self, idx: Any) -> bytes:
        if not isinstance(idx, int) or isinstance(idx, bool) or not 0 <= idx < len(self.blobs):
            raise ValueDecodeError("invalid blob reference %r" % (idx,))
        return self.blobs[idx]

    def npy(self, idx: Any) -> Any:
        np = _np()
        arr = np.load(io.BytesIO(self.blob(idx)), allow_pickle=False)
        return arr

    def dec(self, node: Any, depth: int = 0) -> Any:
        if depth > self.max_depth:
            raise ValueDecodeError("value nesting too deep")
        if node is None or isinstance(node, (bool, str, int, float)):
            return node
        if isinstance(node, list):
            return [self.dec(x, depth + 1) for x in node]
        if not isinstance(node, dict):
            raise ValueDecodeError("unexpected node type %s" % type(node).__name__)
        tag = node.get("$t")
        handler = _DECODERS.get(tag)
        if handler is None:
            raise ValueDecodeError("unknown value tag %r" % (tag,))
        return handler(self, node, depth)

    # pandas helpers --------------------------------------------------------
    def index(self, node: Any, depth: int) -> Any:
        pd = _pd()
        kind = node.get("kind")
        if kind == "range":
            return pd.RangeIndex(int(node["start"]), int(node["stop"]), int(node["step"]), name=self.dec(node.get("name"), depth + 1))
        if kind == "multi":
            levels = [self.index(level, depth + 1) for level in node["levels"]]
            codes = [self.npy(c) for c in node["codes"]]
            names = [self.dec(n, depth + 1) for n in node["names"]]
            return pd.MultiIndex(levels=levels, codes=codes, names=names, verify_integrity=True)
        if kind == "index":
            data = self.array(node["data"], depth + 1)
            return pd.Index(data, name=self.dec(node.get("name"), depth + 1), tupleize_cols=False)
        raise ValueDecodeError("unknown index kind %r" % (kind,))

    def array(self, node: Any, depth: int) -> Any:
        pd = _pd()
        np = _np()
        kind = node.get("dtype")
        if kind == "numpy":
            return self.npy(node["npy"])
        if kind == "object":
            values = [self.dec(x, depth + 1) for x in node["values"]]
            out = np.empty(len(values), dtype=object)
            for i, x in enumerate(values):
                out[i] = x
            return out
        if kind == "category":
            cats = self.index(node["categories"], depth + 1)
            codes = self.npy(node["codes"])
            return pd.Categorical.from_codes(codes, categories=cats, ordered=bool(node["ordered"]))
        if kind == "datetimetz":
            naive = self.npy(node["npy"])
            return pd.DatetimeIndex(naive).tz_localize("UTC").tz_convert(str(node["tz"])).array
        if kind == "ext":
            values = [self.dec(x, depth + 1) for x in node["values"]]
            values = [None if v is pd.NA else v for v in values]
            return pd.array(values, dtype=str(node["name"]))
        raise ValueDecodeError("unknown column dtype kind %r" % (kind,))


def _need_pandas(fn):
    def wrapper(self, node, depth):
        if not pandas_available():
            return OpaqueValue("pandas." + node["$t"], "<%s: pandas is not available in this environment>" % node["$t"])
        return fn(self, node, depth)

    return wrapper


def _need_numpy(fn):
    def wrapper(self, node, depth):
        if not numpy_available():
            return OpaqueValue("numpy." + node["$t"], "<%s: numpy is not available in this environment>" % node["$t"])
        return fn(self, node, depth)

    return wrapper


def _dec_datetime(d, n, depth):
    value = _dt.datetime.fromisoformat(n["v"])
    zone = n.get("zone")
    if zone:
        try:
            from zoneinfo import ZoneInfo

            value = value.astimezone(ZoneInfo(zone))
        except Exception:
            pass
    return value


def _dec_float(d, n, depth):
    v = n["v"]
    if v not in ("nan", "inf", "-inf"):
        raise ValueDecodeError("invalid special float %r" % (v,))
    return float(v)


def _dec_ndarray_obj(d, n, depth):
    np = _np()
    shape = tuple(int(x) for x in n["shape"])
    flat = [d.dec(x, depth + 1) for x in n["v"]]
    size = 1
    for s in shape:
        size *= s
    if size != len(flat):
        raise ValueDecodeError("object array shape mismatch")
    out = np.empty(size, dtype=object)
    for i, x in enumerate(flat):
        out[i] = x
    return out.reshape(shape)


def _dec_npscalar(d, n, depth):
    arr = d.npy(n["blob"])
    return arr[()]


def _dec_masked(d, n, depth):
    np = _np()
    return np.ma.MaskedArray(d.dec(n["data"], depth + 1), mask=d.dec(n["mask"], depth + 1))


def _dec_dataframe(d, n, depth):
    pd = _pd()
    index = d.index(n["index"], depth + 1)
    columns = d.index(n["columns"], depth + 1)
    data = [d.array(c, depth + 1) for c in n["data"]]
    if len(data) != len(columns):
        raise ValueDecodeError("dataframe column count mismatch")
    frame = pd.DataFrame({i: col for i, col in enumerate(data)}, index=index) if data else pd.DataFrame(index=index)
    frame.columns = columns
    return frame


def _dec_series(d, n, depth):
    pd = _pd()
    return pd.Series(d.array(n["data"], depth + 1), index=d.index(n["index"], depth + 1), name=d.dec(n.get("name"), depth + 1))


def _dec_timestamp(d, n, depth):
    pd = _pd()
    ts = pd.Timestamp(n["v"])
    tz = n.get("tz")
    if tz:
        ts = ts.tz_convert(tz)
    return ts


def _dec_image(d, n, depth):
    fmt = n.get("fmt")
    if fmt not in ("png", "svg"):
        raise ValueDecodeError("unsupported image format %r" % (fmt,))
    w, h = int(n.get("w", 0)), int(n.get("h", 0))
    if not (0 <= w <= ImageValue.MAX_SIDE and 0 <= h <= ImageValue.MAX_SIDE):
        raise ValueDecodeError("image too large")
    meta = n.get("meta")
    if meta is not None and not isinstance(meta, dict):
        raise ValueDecodeError("invalid image metadata")
    scale = float(n.get("scale", 1.0))
    if not 0.1 <= scale <= 8:
        raise ValueDecodeError("invalid image scale")
    return ImageValue(d.blob(n["blob"]), fmt, w, h, scale, str(n.get("src", ""))[:100], meta)


_DECODERS = {
    "image": _dec_image,
    "bigint": lambda d, n, depth: int(n["v"]),
    "float": _dec_float,
    "tuple": lambda d, n, depth: tuple(d.dec(x, depth + 1) for x in n["v"]),
    "dict": lambda d, n, depth: {d.dec(k, depth + 1): d.dec(v, depth + 1) for k, v in n["v"]},
    "set": lambda d, n, depth: {d.dec(x, depth + 1) for x in n["v"]},
    "frozenset": lambda d, n, depth: frozenset(d.dec(x, depth + 1) for x in n["v"]),
    "complex": lambda d, n, depth: complex(d.dec(n["re"], depth + 1), d.dec(n["im"], depth + 1)),
    "datetime": _dec_datetime,
    "date": lambda d, n, depth: _dt.date.fromisoformat(n["v"]),
    "time": lambda d, n, depth: _dt.time.fromisoformat(n["v"]),
    "timedelta": lambda d, n, depth: _dt.timedelta(days=int(n["d"]), seconds=int(n["s"]), microseconds=int(n["us"])),
    "decimal": lambda d, n, depth: decimal.Decimal(str(n["v"])),
    "bytes": lambda d, n, depth: bytes(d.blob(n["blob"])),
    "bytearray": lambda d, n, depth: bytearray(d.blob(n["blob"])),
    "opaque": lambda d, n, depth: OpaqueValue(str(n["type"]), str(n["repr"])[:MAX_REPR]),
    "ndarray": _need_numpy(lambda d, n, depth: d.npy(n["blob"])),
    "ndarray_obj": _need_numpy(_dec_ndarray_obj),
    "npscalar": _need_numpy(_dec_npscalar),
    "masked": _need_numpy(_dec_masked),
    "dataframe": _need_pandas(_dec_dataframe),
    "series": _need_pandas(_dec_series),
    "pdindex": _need_pandas(lambda d, n, depth: d.index(n["v"], depth + 1)),
    "timestamp": _need_pandas(_dec_timestamp),
    "nat": _need_pandas(lambda d, n, depth: _pd().NaT),
    "pdna": _need_pandas(lambda d, n, depth: _pd().NA),
    "pdtimedelta": _need_pandas(lambda d, n, depth: _pd().Timedelta(int(n["ns"]), unit="ns")),
}


def decode_value(node: Any, blobs: Optional[List[bytes]] = None, max_depth: int = MAX_DEPTH) -> Any:
    """Decode a tree produced by :func:`encode_value`.

    Raises :class:`ValueDecodeError` for malformed input.  Any lower-level
    exception from NumPy/Pandas reconstruction is wrapped as well so callers
    can treat decoding failures uniformly.
    """
    try:
        return _Decoder(blobs or [], max_depth).dec(node)
    except ValueDecodeError:
        raise
    except Exception as exc:
        raise ValueDecodeError("cannot decode value: %s: %s" % (type(exc).__name__, exc)) from exc


def roundtrip(value: Any) -> Any:
    """Encode and decode (testing / defensive copies)."""
    blobs: List[bytes] = []
    return decode_value(encode_value(value, blobs), blobs)
