"""Bookkeeping for running code (no Qt): which run belongs to which block, what
each block shows, stale outputs and inline field values."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from pyreport.kernel import protocol as P
from pyreport.kernel.session import code_hash
from pyreport.model import schema as S
from pyreport.model.document import PYTHON_LANGUAGES

from .outputs import Collector, outputs_html, plain_text

UNSET = "\u0001"


def field_key(expr: str, fmt: Optional[str]) -> str:
    """The same key the editor uses (expr NUL format, U+0001 for no format)."""
    return expr + "\u0000" + (UNSET if fmt is None else fmt)


class Runner:
    def __init__(self, ctl):
        self.ctl = ctl
        self.runs: Dict[str, Collector] = {}   # exec id -> collector, in the order they were sent
        self.field_exec: Optional[str] = None
        self.console: List[str] = []           # text for the console since the last read
        self._console_owner: Optional[str] = None  # block whose output the console showed last

    # ------------------------------------------------------------ the document
    def code_blocks(self) -> List[Tuple[int, str, str]]:
        """[(top-level index, block id, code)] of the Python code blocks, in document order."""
        out = []
        for i, b in enumerate(self.ctl.document.doc.get("content") or []):
            for n in S.walk(b):
                if n["type"] == "codeBlock" and S.attrs_of(n)["language"].lower() in PYTHON_LANGUAGES:
                    out.append((i, S.attrs_of(n)["id"], (n.get("content") or [{}])[0].get("text", "")))
        return out

    def code_of(self, block_id: str) -> Optional[str]:
        for _, bid, code in self.code_blocks():
            if bid == block_id:
                return code
        return None

    # ------------------------------------------------------------ runs
    def start(self, exec_id: str, block_id: Optional[str], code: str) -> None:
        self.runs[exec_id] = Collector(block_id, code)

    def active(self, block_id: str) -> Optional[Tuple[str, Collector, bool]]:
        """The latest unfinished run of a block: (exec id, collector, is it running now)."""
        first = True
        found = None
        for eid, c in self.runs.items():
            if c.status is None:
                if c.block_id == block_id:
                    found = (eid, c, first)
                first = False
        return found

    def busy(self) -> bool:
        return any(c.status is None for c in self.runs.values())

    def view(self, block_id: str) -> Optional[Dict[str, Any]]:
        """What the editor shows for a block: {html, count, status, stale, running, queued}."""
        act = self.active(block_id)
        stored = self.ctl.bundle.outputs.get(block_id)
        if act is not None:
            _, c, running = act
            if running or not stored:
                return {"html": outputs_html(c.items, c.blobs), "count": None, "status": None, "stale": False,
                        "running": running, "queued": not running}
            v = self._stored_view(block_id, stored)
            v["queued"] = True
            return v
        if stored is None:
            return None
        return self._stored_view(block_id, stored)

    def _stored_view(self, block_id: str, stored) -> Dict[str, Any]:
        data = stored.data
        code = self.code_of(block_id)
        return {"html": outputs_html(data.get("items") or [], stored.blobs), "count": data.get("count"),
                "status": data.get("status"), "running": False, "queued": False,
                "stale": code is not None and data.get("code_hash") != code_hash(code)}

    def views(self) -> Dict[str, Dict[str, Any]]:
        out = {}
        for _, bid, _ in self.code_blocks():
            v = self.view(bid)
            if v is not None:
                out[bid] = v
        return out

    def any_stale(self) -> bool:
        for _, bid, code in self.code_blocks():
            stored = self.ctl.bundle.outputs.get(bid)
            if stored is not None and stored.data.get("code_hash") != code_hash(code):
                return True
        return False

    def handle(self, header: Dict[str, Any], blobs: List[bytes]) -> List[str]:
        """Apply a kernel message; returns the block ids whose view changed."""
        t = header.get("type")
        eid = header.get("exec_id")
        if t == P.STREAM:
            c = self.runs.get(eid) if eid else self._running()
            text = str(header.get("text") or "")
            if c is None:
                self.console.append(text)
                return []
            c.stream(str(header.get("name") or "stdout"), text)
            # the console shows what every run prints, headed by the block it came from
            if c.block_id is not None and self._console_owner != c.block_id:
                self.console.append("── %s ──\n" % c.block_id)
            self._console_owner = c.block_id
            self.console.append(text)
            return [c.block_id] if c.block_id else []
        if t == P.OUTPUT:
            c = self.runs.get(eid)
            if c is None:
                return []
            c.output(header.get("item") or {}, blobs)
            if c.block_id is None:
                self.console.append(plain_text([c.items[-1]]) if c.items else "")
            return [c.block_id] if c.block_id else []
        if t == P.RUN_DONE:
            c = self.runs.pop(eid, None)
            if c is None:
                return []
            c.status = header.get("status")
            c.count = header.get("count")
            if c.block_id is None:
                return []
            if c.status != P.STATUS_CANCELLED and c.block_id in {b for _, b, _ in self.code_blocks()}:
                self.ctl.bundle.outputs[c.block_id] = c.stored()
                self.ctl.dirty_extra = True
            return [c.block_id]
        if t == P.FIELDS_DONE:
            if eid == self.field_exec:
                self.field_exec = None
            for key, v in (header.get("values") or {}).items():
                if isinstance(v, dict):
                    self.ctl.bundle.fields_cache[str(key)] = {"text": str(v.get("text", "")), "state": v.get("state"),
                                                             "error": v.get("error")}
            return []
        return []

    def _running(self) -> Optional[Collector]:
        for c in self.runs.values():
            if c.status is None:
                return c
        return None

    def abandon(self, message: str) -> List[str]:
        """The kernel is gone: finish every unfinished run with *message*."""
        changed = []
        for eid, c in list(self.runs.items()):
            c.items.append({"type": "error", "text": message})
            c.status, c.count = P.STATUS_ERROR, None
            if c.block_id:
                self.ctl.bundle.outputs[c.block_id] = c.stored()
                changed.append(c.block_id)
        self.runs.clear()
        self.field_exec = None
        return changed

    def take_console(self) -> str:
        text = "".join(self.console)
        self.console.clear()
        return text

    # ------------------------------------------------------------ fields
    def field_items(self) -> List[Dict[str, Any]]:
        seen = {}
        for n in self.ctl.document.fields():
            a = S.attrs_of(n)
            key = field_key(a["expr"], a["format"])
            seen.setdefault(key, {"key": key, "expr": a["expr"], "format": a["format"]})
        return list(seen.values())

    def field_value(self, n) -> Optional[str]:
        """The last value of a field node, or None (for measured cells and the verdict)."""
        a = S.attrs_of(n)
        v = self.ctl.bundle.fields_cache.get(field_key(a["expr"], a["format"]))
        return str(v.get("text", "")) if v and v.get("state") == "ok" else None

    def field_values(self) -> Dict[str, Dict[str, Any]]:
        """For the editor: cached values, grey ("stale") while code has changed since it ran."""
        stale = self.any_stale()
        out = {}
        for it in self.field_items():
            v = self.ctl.bundle.fields_cache.get(it["key"])
            if not v:
                continue
            state = v.get("state")
            out[it["key"]] = {"text": v.get("text", ""), "state": "stale" if stale and state == "ok" else state,
                              "error": v.get("error")}
        return out
