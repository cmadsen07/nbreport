"""The data the kernel sees: embedded data files (as private copies), tables, the verdict."""

from __future__ import annotations

import os
import re
import shutil
import tempfile
from typing import Any, Callable, Dict, Optional

from pyreport.model import schema as S
from pyreport.model.attrs import is_label
from pyreport.model.measure import roles_of, table_values
from pyreport.model.structure import structure

DATA_EXTENSIONS = ("csv", "txt", "tsv", "dat", "log", "xlsx", "xlsm", "xls")
TOUCHSTONE = re.compile(r"^s\d{1,2}p$", re.I)


def is_data_file(name: str) -> bool:
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    return ext in DATA_EXTENSIONS or bool(TOUCHSTONE.match(ext))


def _safe(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.\-]", "_", name)[:80] or "data"


class DataFiles:
    """Writes the document's data files to a private folder for the kernel (removed on close)."""

    def __init__(self):
        self.dir: Optional[str] = None

    def _folder(self) -> str:
        if self.dir is None or not os.path.isdir(self.dir):
            self.dir = tempfile.mkdtemp(prefix="pyreport-data-")
        return self.dir

    def files(self, bundle) -> Dict[str, Dict[str, Any]]:
        out = {}
        for aid in bundle.assets.ids():
            a = bundle.assets.get(aid)
            if a.kind != "data":
                continue
            name = a.name or "%s.%s" % (aid, a.ext)
            path = os.path.join(self._folder(), "%s-%s" % (aid[:8], _safe(name)))
            if not os.path.exists(path) or os.path.getsize(path) != len(a.data):
                with open(path, "wb") as fh:
                    fh.write(a.data)
            out[name] = {"path": path, "id": aid, "kind": a.kind, "options": (a.meta or {}).get("import")}
        return out

    def workbooks(self, books: Dict[str, Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
        """Workbook values (app/workbooks.py kernel_workbooks) written to JSON files; the kernel reads them on use."""
        import hashlib
        import json

        out = {}
        written: Dict[int, str] = {}
        for key, entry in books.items():
            values = entry.get("values")
            path = written.get(id(values))
            if path is None:
                text = json.dumps(values, ensure_ascii=False, default=str)
                digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]
                path = os.path.join(self._folder(), "workbook-%s.json" % digest)
                if not os.path.exists(path):
                    with open(path, "w", encoding="utf-8") as fh:
                        fh.write(text)
                written[id(values)] = path
            out[key] = {"name": entry.get("name"), "sheet": entry.get("sheet"), "range": entry.get("range") or "",
                        "path": path}
        return out

    def context(self, bundle, field_value: Callable[[S.Node], Optional[str]],
                workbooks: Optional[Dict[str, Dict[str, Any]]] = None) -> Dict[str, Any]:
        tables: Dict[str, Any] = {}
        for n in bundle.document.nodes():
            if n["type"] in ("tableFigure", "measurementTable") and is_label(S.attrs_of(n).get("id")):
                header, rows = table_values(n, field_value)
                t: Dict[str, Any] = {"header": header, "rows": rows}
                if n["type"] == "measurementTable":
                    t["roles"] = roles_of(n, len(header))
                tables[S.attrs_of(n)["id"]] = t
        verdict = structure(bundle.document.doc, bundle.library, field_value=field_value)["verdict"]
        return {"type": "context", "files": self.files(bundle), "tables": tables, "verdict": verdict,
                "workbooks": self.workbooks(workbooks or {})}

    def cleanup(self) -> None:
        if self.dir:
            shutil.rmtree(self.dir, ignore_errors=True)
            self.dir = None
