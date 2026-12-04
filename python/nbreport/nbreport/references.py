"""The report's reference list: the documents a report cites with ``[@key]`` or ``@key``.

Where the references come from (the first that exists):

1. ``references:`` in the front matter (the raw cell at the top), either
   a list of entries::

       references:
         - id: iec61000
           title: Electromagnetic compatibility (EMC) - Part 4-2
           organization: IEC
           number: IEC 61000-4-2
           year: 2008
         - id: ds-amp
           title: LNA-200 data sheet
           company: Acme
           revision: C
           url: https://example.com/lna200.pdf

   or a file name / a list of file names (``references: refs.yaml``);
2. a file next to the notebook named ``references.yaml``, ``references.yml``,
   ``references.json`` or ``references.bib``.

Files: YAML/JSON hold the same list of entries (or ``{references: [...]}``),
``.bib`` is BibTeX (as exported by Zotero, JabRef, Mendeley ...).

Entries use friendly names (``organization``, ``revision``, ``year``,
``docno`` ...) or CSL-JSON names directly; :func:`to_csl` maps them.
"""

from __future__ import annotations

import json
import os
import re
from typing import Any, Dict, List, Optional, Tuple

AUTO_FILES = ("references.yaml", "references.yml", "references.json", "references.bib")

_ALIASES = {
    "key": "id",
    "organization": "publisher", "organisation": "publisher", "company": "publisher", "publisher": "publisher",
    "manufacturer": "publisher", "institution": "publisher",
    "docno": "number", "doc_no": "number", "document": "number", "number": "number", "standard": "number",
    "revision": "version", "rev": "version", "version": "version", "edition": "edition",
    "link": "URL", "url": "URL", "URL": "URL",
    "journal": "container-title", "container": "container-title", "booktitle": "container-title",
    "pages": "page", "place": "publisher-place", "location": "publisher-place",
    "accessed": "accessed",
}
_TYPES = {"datasheet": "document", "data sheet": "document", "manual": "document", "report": "report",
          "standard": "standard", "article": "article-journal", "paper": "paper-conference", "book": "book",
          "web": "webpage", "website": "webpage", "webpage": "webpage", "thesis": "thesis", "document": "document",
          "note": "document", "specification": "standard", "spec": "standard"}


class ReferenceError(ValueError):
    """A reference entry or file is wrong (no id, bad id, unreadable file); export and VS Code show it as a
    warning.
    """
    pass


def _date(value: Any) -> Optional[Dict[str, Any]]:
    """A date as CSL wants it: 2008, "2008-05", a YAML date or a dict -> {"date-parts": [[2008, 5]]}; other text ->
    {"literal": text}.
    """
    if value is None or value == "":
        return None
    if isinstance(value, dict):
        return value
    if hasattr(value, "year"):  # a YAML date
        parts = [value.year] + ([value.month, value.day] if hasattr(value, "month") else [])
        return {"date-parts": [parts]}
    m = re.match(r"^\s*(\d{4})(?:-(\d{1,2}))?(?:-(\d{1,2}))?\s*$", str(value))
    if m:
        return {"date-parts": [[int(x) for x in m.groups() if x]]}
    return {"literal": str(value)}


def _names(value: Any) -> List[Dict[str, str]]:
    """Authors as CSL names: "Smith, J." -> family/given, "A and B" -> two names, other text ("IEC") -> literal,
    lists and dicts as they are.
    """
    if isinstance(value, (list, tuple)):
        out = []
        for v in value:
            out += _names(v)
        return out
    if isinstance(value, dict):
        return [value]
    text = str(value or "").strip()
    if not text:
        return []
    if " and " in text:
        return _names([t for t in text.split(" and ")])
    if "," in text and text.count(",") == 1:  # "Smith, J."
        family, given = (s.strip() for s in text.split(","))
        return [{"family": family, "given": given}]
    return [{"literal": text}]


def to_csl(entry: Dict[str, Any]) -> Dict[str, Any]:
    """A friendly entry as a CSL-JSON item."""
    if not isinstance(entry, dict):
        raise ReferenceError("a reference must be a mapping with at least an id, not %r" % (entry,))
    item: Dict[str, Any] = {}
    for key, value in entry.items():
        k = str(key)
        low = k.lower()
        if value is None:
            continue
        if low in ("id", "key"):
            item["id"] = str(value).strip()
        elif low in ("author", "authors", "editor"):
            item["editor" if low == "editor" else "author"] = _names(value)
        elif low in ("year", "date", "issued"):
            d = _date(value)
            if d:
                item["issued"] = d
        elif low == "accessed":
            d = _date(value)
            if d:
                item["accessed"] = d
        elif low == "type":
            item["type"] = _TYPES.get(str(value).lower(), str(value))
        elif low in _ALIASES:
            item[_ALIASES[low]] = str(value)
        else:
            item[k] = value
    if not item.get("id"):
        raise ReferenceError("a reference has no id: %s" % (entry.get("title") or entry))
    if not re.match(r"^[A-Za-z0-9_][A-Za-z0-9_:.\-]*$", item["id"]) or item["id"][-1] in ".:-":
        raise ReferenceError("the reference id %r has characters a citation cannot use (letters, digits, - _ : ., "
                             "not at the end: . : -)" % item["id"])
    if item["id"].split(":")[0] in ("sec", "fig", "tbl", "eq", "code") and ":" in item["id"]:
        raise ReferenceError("the reference id %r looks like a cross-reference label; choose another id" % item["id"])
    item.setdefault("type", "standard" if str(item.get("number", "")).upper().startswith(
        ("IEC", "ISO", "EN ", "IEEE", "ETSI", "MIL", "ANSI", "DIN", "CISPR", "UL ")) else "document")
    return item


def _read_yaml(text: str) -> Any:
    """Parse YAML with PyYAML (a clear error if PyYAML is missing)."""
    try:
        import yaml
    except ImportError:
        raise ReferenceError("reading YAML references needs PyYAML (pip install pyyaml)") from None
    return yaml.safe_load(text)


def load_file(path: str) -> List[Dict[str, Any]]:
    """CSL items from a .yaml/.yml/.json/.bib file."""
    ext = os.path.splitext(path)[1].lower()
    try:
        with open(path, encoding="utf-8-sig") as fh:
            text = fh.read()
    except OSError as exc:
        raise ReferenceError("cannot read the reference file %s: %s" % (path, exc.strerror or exc)) from None
    if ext == ".bib":
        from pyreport.model.bibtex import bibtex_to_csl

        return [to_csl(i) for i in bibtex_to_csl(text)]
    try:
        data = json.loads(text) if ext == ".json" else _read_yaml(text)
    except ReferenceError:
        raise
    except Exception as exc:
        raise ReferenceError("%s is not valid %s: %s" % (os.path.basename(path), ext[1:].upper(), exc)) from None
    if isinstance(data, dict):
        data = data.get("references", data.get("items", [data] if "id" in data else []))
    if not isinstance(data, list):
        raise ReferenceError("%s should hold a list of references" % os.path.basename(path))
    return [to_csl(e) for e in data]


def load(meta: Dict[str, Any], folder: str) -> Tuple[List[Dict[str, Any]], List[str], List[str]]:
    """(CSL items, warnings, files read) for a notebook's front matter and folder."""
    spec = meta.get("references", meta.get("bibliography"))
    warnings: List[str] = []
    items: List[Dict[str, Any]] = []
    sources: List[str] = []
    if spec is None:
        for name in AUTO_FILES:
            if os.path.isfile(os.path.join(folder, name)):
                spec = name
                break
    if spec is None:
        return [], [], []
    entries = spec if isinstance(spec, list) else [spec]
    for e in entries:
        try:
            if isinstance(e, str):
                path = e if os.path.isabs(e) else os.path.join(folder, e)
                sources.append(path)
                items += load_file(path)
            else:
                items.append(to_csl(e))
        except ReferenceError as exc:
            warnings.append(str(exc))
    seen: Dict[str, int] = {}
    unique = []
    for it in items:
        key = it["id"]
        if key in seen:
            warnings.append("the reference id %r is defined twice; the first one is used" % key)
            continue
        seen[key] = 1
        unique.append(it)
    return unique, warnings, sources


def notebook_references(nb_path: str, front_text: Optional[str] = None) -> Dict[str, Any]:
    """The reference list of a notebook as JSON-friendly data (for the VS Code extension).

    *front_text*: the front matter as it is in the editor (may be unsaved); else it is read from the file."""
    from pyreport.model.structure import reference_text, short_author, short_reference

    from .convert import front_matter, read_notebook

    if front_text is not None:
        meta = front_matter({"cells": [{"cell_type": "raw", "source": front_text}]})
    else:
        meta = front_matter(read_notebook(nb_path)) if os.path.isfile(nb_path) else {}
    items, warnings, sources = load(meta, os.path.dirname(os.path.abspath(nb_path)))
    from .export import numbering_of

    return {"references": [{"key": it["id"], "text": reference_text(it), "short": short_reference(it),
                            "author": short_author(it)} for it in items],
            "warnings": warnings, "files": [os.path.abspath(f) for f in sources], "numbering": numbering_of(meta)}
