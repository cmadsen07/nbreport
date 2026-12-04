"""The ``.pyreport`` file: a ZIP container (SPEC §4).

Layout::

    manifest.json                format id and version, document id, timestamps
    document.md                  the document in PyReport Markdown: the single source of truth
    assets/index.json            asset id -> {kind, name, mime, size, sha256, meta}
    assets/<id>.<ext>            pictures, data files, sketches
    annotations/<asset-id>.json  vector annotation layers for pictures
    workbooks/index.json         workbook id -> {name, ext, size, sha256}
    workbooks/<id>.pysheet|xlsx  embedded workbooks for sheet figures
    workbooks/<id>.render/...    cached renders (rebuildable)
    outputs/<block>/outputs.json last outputs of a code block (+ outputs/<block>/<n>.bin blobs; rebuildable)
    cache/fields.json            last values of inline fields (rebuildable)
    refs/library.json            the document's reference list (CSL-JSON)
    refs/<name>.bib              imported BibTeX files
    settings/document.json       per-document settings

Rules:

* Loading never executes code and never unpickles: Markdown, safe YAML and
  JSON only.  Member names must be safe paths; sizes are bounded.
* Members this version does not know are kept and written back unchanged,
  so a newer version's data survives a round trip through an older one.
* Rebuildable members (outputs, caches, renders) that are damaged are
  dropped with a warning; the document still opens.
* Saving writes a temporary file, loads it back to verify it, then swaps it
  in (see :mod:`pyshared.persistence.container`).
"""

from __future__ import annotations

import hashlib
import json
import re
import time
import zipfile
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from pyshared.persistence import container as C
from pyshared.persistence.container import ContainerError, json_bytes

from pyreport import __version__
from pyreport.model import schema as S
from pyreport.model.document import ReportDocument, new_document_id
from pyreport.model.markdown_in import MarkdownError
from pyreport.model.markdown_out import SerializeError

FORMAT_ID = "pyreport-document"
FORMAT_VERSION = 1
EXTENSION = ".pyreport"

# any member below these folders, with safe path segments
_SEGMENT = r"[A-Za-z0-9_][A-Za-z0-9_.+~-]{0,127}"
_ALLOWED = [re.compile(r"^%s(/%s){0,5}$" % (_SEGMENT, _SEGMENT))]
_ID = re.compile(r"[0-9a-f]{8,64}")
_EXT = re.compile(r"[a-z0-9]{1,10}")
_BLOCK_DIR = re.compile(r"[A-Za-z_][A-Za-z0-9_+.\-]{0,99}")
_BIB = re.compile(r"refs/([A-Za-z0-9_][A-Za-z0-9_.\-]{0,99})\.bib")
WORKBOOK_EXTS = ("pysheet", "xlsx")   # read: documents from before PySheet was removed may hold .pysheet
EMBEDDABLE_EXTS = ("xlsx",)             # embedded from now on
SETTINGS_KEYS = {"python_executable": (str, type(None)), "template_profile": (str, type(None)),
                 "export": (dict,), "editor": (dict,)}


class BundleError(ContainerError):
    """The file is not a valid PyReport document."""


# ===================================================================== stores

def content_id(data: bytes) -> str:
    """The id of stored data: the first 16 hex digits of its SHA-256, so the same picture is stored once."""
    return hashlib.sha256(data).hexdigest()[:16]


def _ext_of(name: str, fallback: str = "bin") -> str:
    """A safe file extension from a name (letters/digits only), or *fallback*."""
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    return ext if _EXT.fullmatch(ext or "") else fallback


@dataclass
class Asset:
    """A file stored in the bundle: id (content hash), bytes, kind (picture, data, sketch, file), original name,
    MIME type, metadata and extension.
    """
    id: str
    data: bytes
    kind: str = "file"            # picture | data | sketch | file
    name: str = ""
    mime: str = "application/octet-stream"
    meta: Dict[str, Any] = field(default_factory=dict)
    ext: str = "bin"              # file extension inside the archive

    def index_entry(self) -> Dict[str, Any]:
        """The asset's entry in assets/index.json (kind, name, mime, ext, size, sha256, meta)."""
        return {"kind": self.kind, "name": self.name, "mime": self.mime, "ext": self.ext, "size": len(self.data),
                "sha256": hashlib.sha256(self.data).hexdigest(), "meta": self.meta}


class AssetStore:
    """Embedded files, keyed by a content id (the same bytes are stored once)."""

    def __init__(self):
        """An empty store."""
        self._assets: Dict[str, Asset] = {}

    def add(self, data: bytes, name: str = "", mime: str = "application/octet-stream", kind: str = "file",
            meta: Optional[Dict[str, Any]] = None) -> str:
        """Store *data* (once per content) and return its id; documents refer to it as asset:<id>."""
        aid = content_id(data)
        if aid not in self._assets:
            self._assets[aid] = Asset(aid, bytes(data), kind, name, mime, dict(meta or {}), _ext_of(name))
        return aid

    def get(self, aid: str) -> Asset:
        """The Asset with this id (KeyError if missing)."""
        return self._assets[aid]

    def __contains__(self, aid: str) -> bool:
        """True if an asset with this id is stored."""
        return aid in self._assets

    def __len__(self) -> int:
        """The number of stored assets."""
        return len(self._assets)

    def ids(self) -> List[str]:
        """The stored ids, sorted."""
        return sorted(self._assets)

    def remove(self, aid: str) -> None:
        """Forget an asset (no error if it isn't there)."""
        self._assets.pop(aid, None)

    def _put(self, asset: Asset) -> None:
        """Store an Asset as it is (when loading a file)."""
        self._assets[asset.id] = asset


@dataclass
class Workbook:
    """An embedded workbook (.xlsx; .pysheet in older documents) for sheet figures: id, bytes, name, extension (out of scope)."""
    id: str
    data: bytes
    name: str
    ext: str  # pysheet | xlsx


@dataclass
class Outputs:
    """Stored outputs of one code block: a JSON description and binary blobs it refers to by index."""
    data: Dict[str, Any] = field(default_factory=dict)
    blobs: List[bytes] = field(default_factory=list)


@dataclass
class Bundle:
    """Everything a report consists of, in memory: the document, the assets (pictures, data), annotation layers per
    picture, workbooks and their renders, the last outputs of each code block, the last field values, the
    reference library (CSL items), BibTeX files, settings and members kept for newer versions. nbreport builds
    one per export (convert.py); PyReport saves it as a .pyreport file.
    """
    document: ReportDocument = field(default_factory=ReportDocument)
    assets: AssetStore = field(default_factory=AssetStore)
    annotations: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    workbooks: Dict[str, Workbook] = field(default_factory=dict)
    renders: Dict[str, bytes] = field(default_factory=dict)       # "workbooks/<id>.render/..." -> bytes
    outputs: Dict[str, Outputs] = field(default_factory=dict)     # block id -> outputs
    fields_cache: Dict[str, Any] = field(default_factory=dict)
    library: List[Dict[str, Any]] = field(default_factory=list)   # CSL-JSON items
    bib_files: Dict[str, str] = field(default_factory=dict)       # name -> BibTeX text
    settings: Dict[str, Any] = field(default_factory=dict)
    extra: Dict[str, bytes] = field(default_factory=dict)         # members this version does not know
    created: float = field(default_factory=time.time)
    modified: float = field(default_factory=time.time)

    def add_workbook(self, data: bytes, name: str) -> str:
        """Embed a workbook and return its id; BundleError for other file types."""
        ext = _ext_of(name, "")
        if ext not in EMBEDDABLE_EXTS:
            raise BundleError("only .xlsx workbooks can be embedded, not %r" % name)
        wid = content_id(data)
        self.workbooks[wid] = Workbook(wid, bytes(data), name, ext)
        return wid

    def unreferenced_assets(self) -> List[str]:
        """Ids of assets nothing in the document (or an annotation layer) uses."""
        used = self.document.asset_refs() | set(self.annotations)
        return [a for a in self.assets.ids() if a not in used]


# ===================================================================== save

def block_dir(block_id: str) -> str:
    """Block ids contain ':'; member names may not."""
    return block_id.replace(":", "+")


def block_id_of(dirname: str) -> str:
    """A block id from its outputs/ folder name ("+" stands for ":", which isn't allowed in file names)."""
    return dirname.replace("+", ":")


def build_members(b: Bundle) -> Dict[str, bytes]:
    """Serialise *b* into archive members (fast; no compression)."""
    try:
        md = b.document.to_markdown()
    except (S.SchemaError, SerializeError) as exc:
        raise BundleError("the document cannot be saved: %s" % exc) from exc
    members: Dict[str, bytes] = dict(b.extra)
    members["manifest.json"] = json_bytes({
        "format": FORMAT_ID, "format_version": FORMAT_VERSION, "min_reader_version": 1,
        "app_version": __version__, "document_id": b.document.id,
        "created": b.created, "modified": time.time(),
    })
    members["document.md"] = md.encode("utf-8")
    index = {}
    for aid in b.assets.ids():
        a = b.assets.get(aid)
        index[aid] = a.index_entry()
        members["assets/%s.%s" % (aid, a.ext)] = a.data
    members["assets/index.json"] = json_bytes({"version": 1, "assets": index})
    for aid, layer in b.annotations.items():
        members["annotations/%s.json" % aid] = json_bytes(layer)
    wb_index = {}
    for wid, w in sorted(b.workbooks.items()):
        wb_index[wid] = {"name": w.name, "ext": w.ext, "size": len(w.data), "sha256": hashlib.sha256(w.data).hexdigest()}
        members["workbooks/%s.%s" % (wid, w.ext)] = w.data
    if wb_index:
        members["workbooks/index.json"] = json_bytes({"version": 1, "workbooks": wb_index})
    for name, data in b.renders.items():
        members[name] = data
    for bid, out in b.outputs.items():
        d = block_dir(bid)
        members["outputs/%s/outputs.json" % d] = json_bytes({"version": 1, "data": out.data, "blobs": len(out.blobs)})
        for k, blob in enumerate(out.blobs):
            members["outputs/%s/%d.bin" % (d, k)] = blob
    if b.fields_cache:
        members["cache/fields.json"] = json_bytes({"version": 1, "fields": b.fields_cache})
    if b.library:
        members["refs/library.json"] = json_bytes({"version": 1, "items": b.library})
    for name, text in b.bib_files.items():
        members["refs/%s.bib" % name] = text.encode("utf-8")
    if b.settings:
        members["settings/document.json"] = json_bytes(b.settings)
    for name in members:
        if not any(p.match(name) for p in _ALLOWED):
            raise BundleError("invalid member name %r" % name)
    return members


def save_bundle(b: Bundle, path: str, keep_backup: bool = False) -> None:
    """Save a bundle as a .pyreport file (written to a temporary file, verified, then swapped in)."""
    write_members(build_members(b), path, keep_backup)


def write_members(members: Dict[str, bytes], path: str, keep_backup: bool = False) -> None:
    """Compress, write, verify by loading, swap in (safe on a background thread)."""
    C.write_members(members, path, keep_backup, validate=lambda p: load_bundle(p),
                    error_cls=BundleError, what="report")


# ===================================================================== load

def _expect(cond: bool, message: str) -> None:
    """BundleError(*message*) unless *cond*."""
    if not cond:
        raise BundleError(message)


def _json(ar: C.Archive, name: str) -> Any:
    """A JSON member of the archive."""
    return ar.json(name)


def load_bundle(path: str) -> Tuple[Bundle, List[str]]:
    """Read a ``.pyreport`` file.  Returns the bundle and warnings (damaged caches, id fixes)."""
    try:
        with zipfile.ZipFile(path, "r") as zf:
            return _load(C.Archive(zf, _ALLOWED, BundleError))
    except zipfile.BadZipFile as exc:
        raise BundleError("not a PyReport document (bad archive): %s" % exc) from None
    except BundleError:
        raise
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise BundleError("invalid document content: %s: %s" % (type(exc).__name__, exc)) from None


def _load(ar: C.Archive) -> Tuple[Bundle, List[str]]:
    """Build a Bundle from an opened archive, checking every member (format version, ids, sizes, JSON shapes);
    damaged rebuildable members are dropped with a warning. Returns (bundle, warnings).
    """
    warnings: List[str] = []
    manifest = _json(ar, "manifest.json")
    _expect(isinstance(manifest, dict) and manifest.get("format") == FORMAT_ID, "not a PyReport document")
    _expect(isinstance(manifest.get("format_version"), int), "invalid format version")
    min_reader = manifest.get("min_reader_version", 1)
    _expect(isinstance(min_reader, int) and min_reader <= FORMAT_VERSION,
            "this document needs a newer PyReport (file format %s)" % manifest.get("format_version"))
    doc_id = manifest.get("document_id")
    _expect(isinstance(doc_id, str) and re.fullmatch(r"[0-9a-f]{8,64}", doc_id or "") is not None, "invalid document id")

    try:
        doc, parse_warnings = ReportDocument.from_markdown(ar.text("document.md"), doc_id)
    except (MarkdownError, S.SchemaError) as exc:
        raise BundleError("document.md: %s" % exc) from None
    warnings += parse_warnings
    b = Bundle(document=doc)
    b.created = float(manifest.get("created") or time.time())
    b.modified = float(manifest.get("modified") or b.created)
    known = {"manifest.json", "document.md"}

    # ---- assets
    if ar.has("assets/index.json"):
        known.add("assets/index.json")
        index = _json(ar, "assets/index.json")
        _expect(isinstance(index, dict) and isinstance(index.get("assets"), dict), "invalid assets/index.json")
        for aid, e in index["assets"].items():
            _expect(isinstance(aid, str) and _ID.fullmatch(aid) is not None, "invalid asset id %r" % aid)
            _expect(isinstance(e, dict), "invalid asset entry")
            ext = e.get("ext") or "bin"
            _expect(isinstance(ext, str) and _EXT.fullmatch(ext) is not None, "invalid asset extension")
            member = "assets/%s.%s" % (aid, ext)
            if not ar.has(member):
                warnings.append("asset %s is missing from the file" % aid)
                continue
            known.add(member)
            data = ar.read(member)
            if hashlib.sha256(data).hexdigest() != e.get("sha256"):
                warnings.append("asset %s is damaged (checksum mismatch)" % aid)
            meta = e.get("meta") or {}
            _expect(isinstance(meta, dict), "invalid asset metadata")
            for key in ("kind", "name", "mime"):
                _expect(isinstance(e.get(key, ""), str), "invalid asset %s" % key)
            b.assets._put(Asset(aid, data, e.get("kind") or "file", e.get("name") or "", e.get("mime") or
                                "application/octet-stream", meta, ext))

    # ---- workbooks
    if ar.has("workbooks/index.json"):
        known.add("workbooks/index.json")
        index = _json(ar, "workbooks/index.json")
        _expect(isinstance(index, dict) and isinstance(index.get("workbooks"), dict), "invalid workbooks/index.json")
        for wid, e in index["workbooks"].items():
            _expect(isinstance(wid, str) and _ID.fullmatch(wid) is not None, "invalid workbook id %r" % wid)
            _expect(isinstance(e, dict) and e.get("ext") in WORKBOOK_EXTS and isinstance(e.get("name", ""), str),
                    "invalid workbook entry")
            member = "workbooks/%s.%s" % (wid, e["ext"])
            if not ar.has(member):
                warnings.append("workbook %s is missing from the file" % wid)
                continue
            known.add(member)
            data = ar.read(member)
            if hashlib.sha256(data).hexdigest() != e.get("sha256"):
                warnings.append("workbook %s is damaged (checksum mismatch)" % wid)
            b.workbooks[wid] = Workbook(wid, data, e.get("name") or "", e["ext"])

    for name in ar.names():
        if name in known:
            continue
        parts = name.split("/")
        try:
            if parts[0] == "annotations" and len(parts) == 2 and name.endswith(".json"):
                aid = parts[1][:-5]
                if _ID.fullmatch(aid):
                    layer = _json(ar, name)
                    _expect(isinstance(layer, dict), "invalid annotation layer %s" % name)
                    b.annotations[aid] = layer
                    known.add(name)
            elif parts[0] == "workbooks" and len(parts) >= 3 and parts[1].endswith(".render"):
                b.renders[name] = ar.read(name)
                known.add(name)
            elif parts[0] == "outputs" and len(parts) == 3 and _BLOCK_DIR.fullmatch(parts[1]):
                if parts[2] == "outputs.json":
                    _load_outputs(ar, parts[1], b)
                    known.add(name)
                elif re.fullmatch(r"\d{1,6}\.bin", parts[2]):
                    known.add(name)  # read with its outputs.json
            elif name == "cache/fields.json":
                data = _json(ar, name)
                _expect(isinstance(data, dict) and isinstance(data.get("fields"), dict), "invalid field cache")
                b.fields_cache = data["fields"]
                known.add(name)
            elif name == "refs/library.json":
                data = _json(ar, name)
                _expect(isinstance(data, dict) and isinstance(data.get("items"), list)
                        and all(isinstance(i, dict) for i in data["items"]), "invalid refs/library.json")
                b.library = data["items"]
                known.add(name)
            elif _BIB.fullmatch(name):
                b.bib_files[_BIB.fullmatch(name).group(1)] = ar.text(name)
                known.add(name)
            elif name == "settings/document.json":
                data = _json(ar, name)
                _expect(isinstance(data, dict), "invalid settings/document.json")
                for k, v in data.items():
                    if k in SETTINGS_KEYS and not isinstance(v, SETTINGS_KEYS[k]):
                        raise BundleError("invalid setting %s" % k)
                b.settings = data
                known.add(name)
        except BundleError as exc:
            if parts[0] in ("outputs", "cache") or (parts[0] == "workbooks" and ".render" in name):
                warnings.append("dropped damaged %s: %s" % (name, exc))  # rebuildable
                known.add(name)
            else:
                raise
    for name in ar.names():
        if name not in known:
            b.extra[name] = ar.read(name)
    return b, warnings


def _load_outputs(ar: C.Archive, dirname: str, b: Bundle) -> None:
    """Load one code block's stored outputs (outputs.json and its binary blobs) into the bundle."""
    data = ar.json("outputs/%s/outputs.json" % dirname)
    _expect(isinstance(data, dict) and isinstance(data.get("data"), dict) and isinstance(data.get("blobs"), int)
            and 0 <= data["blobs"] <= 100_000, "invalid outputs.json")
    blobs = []
    for k in range(data["blobs"]):
        member = "outputs/%s/%d.bin" % (dirname, k)
        _expect(ar.has(member), "missing output blob %s" % member)
        blobs.append(ar.read(member))
    b.outputs[block_id_of(dirname)] = Outputs(data["data"], blobs)


def new_bundle(meta: Optional[Dict[str, Any]] = None) -> Bundle:
    """An empty bundle with a new document holding *meta* as its front matter."""
    return Bundle(document=ReportDocument(dict(meta or {}), {"type": "doc", "content": []}, new_document_id()))
