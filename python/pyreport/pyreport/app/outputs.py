"""Code block outputs: collecting them from the kernel, storing them, showing them.

Stored per block in the bundle (``outputs/<block>/``) as::

    {"items": [...], "count": 3, "status": "ok", "code_hash": "..."}  + blobs

Items are the kernel's (see :mod:`pyreport.kernel.protocol`) plus
``{"type": "stream", "name": "stdout"|"stderr", "text"}``.  The HTML shown in
the editor is generated here from that data; every piece of text is escaped,
so nothing a program prints can inject markup into the page.
"""

from __future__ import annotations

import base64
import html
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from pyreport.kernel.session import code_hash
from pyreport.persistence.bundle import Outputs

MAX_STREAM = 200_000


@dataclass
class Collector:
    """Outputs of one run while it happens."""
    block_id: Optional[str]
    code: str
    items: List[Dict[str, Any]] = field(default_factory=list)
    blobs: List[bytes] = field(default_factory=list)
    status: Optional[str] = None      # set by run_done
    count: Optional[int] = None

    def stream(self, name: str, text: str) -> None:
        name = "stderr" if name == "stderr" else "stdout"
        if self.items and self.items[-1].get("type") == "stream" and self.items[-1]["name"] == name:
            prev = self.items[-1]["text"]
            if len(prev) < MAX_STREAM:
                self.items[-1]["text"] = (prev + text)[:MAX_STREAM]
            return
        self.items.append({"type": "stream", "name": name, "text": text[:MAX_STREAM]})

    def output(self, item: Dict[str, Any], blobs: List[bytes]) -> None:
        item = dict(item)
        if item.get("type") == "image":
            k = item.get("blob")
            if not isinstance(k, int) or not 0 <= k < len(blobs):
                return
            item["blob"] = len(self.blobs)
            self.blobs.append(bytes(blobs[k]))
        self.items.append(item)

    def stored(self) -> Outputs:
        return Outputs({"items": self.items, "count": self.count, "status": self.status,
                        "code_hash": code_hash(self.code)}, list(self.blobs))


# ----------------------------------------------------------------------- HTML

def _esc(s: Any) -> str:
    return html.escape(str(s), quote=True)


def measurement_verdicts(item: Dict[str, Any]) -> List[str]:
    """PASS / FAIL per row of a table output, from its Min / Max / Measured columns."""
    from pyreport.model.measure import guess_roles, verdict_of

    roles = guess_roles(list(item.get("columns") or []))
    return [verdict_of({r: str(v) for r, v in zip(roles, row) if r != "-"}) for row in item.get("rows") or []]


def guess_roles(columns: List[str]) -> List[str]:
    from pyreport.model.measure import guess_roles as g

    return g(columns)


def item_html(item: Dict[str, Any], blobs: List[bytes], index: Optional[int] = None) -> str:
    t = item.get("type")
    cap = ('<div class="pr-out-caption">%s</div>' % _esc(item["caption"])) if item.get("caption") else ""
    if t == "stream":
        cls = "pr-out-stderr" if item.get("name") == "stderr" else "pr-out-stdout"
        return '<pre class="%s">%s</pre>' % (cls, _esc(item.get("text", "")))
    if t == "text":
        return '<pre class="pr-out-text">%s</pre>%s' % (_esc(item.get("text", "")), cap)
    if t == "error":
        return '<pre class="pr-out-error">%s</pre>' % _esc(item.get("text", ""))
    if t == "image":
        k = item.get("blob")
        if not isinstance(k, int) or not 0 <= k < len(blobs):
            return '<div class="pr-out-note">(picture missing)</div>'
        mime = "image/svg+xml" if item.get("format") == "svg" else "image/png"
        w = int(item.get("width") or 0)
        style = ' style="width:%dpx"' % w if 0 < w < 4000 else ""
        return '<img src="data:%s;base64,%s"%s alt="">%s' % (mime, base64.b64encode(blobs[k]).decode("ascii"), style, cap)
    if t == "table":
        columns = list(item.get("columns") or [])
        verdicts = measurement_verdicts(item) if item.get("style") == "measurement" else None
        roles = guess_roles(columns) if verdicts is not None else []
        head = "".join("<th>%s</th>" % _esc(c) for c in columns)
        if verdicts is not None and "result" not in roles:
            head += "<th>Result</th>"
        rows = []
        for k, (idx, row) in enumerate(zip(item.get("index") or [], item.get("rows") or [])):
            v = verdicts[k] if verdicts else ""
            cells = []
            for c, value in enumerate(row):
                role = roles[c] if c < len(roles) else "-"
                if role == "result" and v:
                    cells.append('<td class="pr-out-%s">%s</td>' % (v, v.upper()))
                else:
                    cells.append('<td%s>%s</td>' % (' class="pr-out-m%s"' % v if role == "measured" and v else "", _esc(value)))
            if verdicts is not None and "result" not in roles:
                cells.append('<td class="pr-out-%s">%s</td>' % (v, v.upper()) if v else "<td></td>")
            rows.append("<tr><th>%s</th>%s</tr>" % (_esc(idx), "".join(cells)))
        shape = item.get("shape") or [0, 0]
        note = ('<div class="pr-out-note">%d rows × %d columns (first rows shown)</div>' % (shape[0], shape[1])
                if item.get("truncated") else "")
        action = ('<button class="pr-out-action" data-action="measurement" data-index="%d">Make a measurement table</button>'
                  % index) if index is not None else ""
        return "<table><thead><tr><th></th>%s</tr></thead><tbody>%s</tbody></table>%s%s%s" % (
            head, "".join(rows), note, cap, action)
    if t == "latex":
        return '<div class="pr-out-latex" data-latex="%s">%s</div>%s' % (_esc(item.get("latex", "")),
                                                                           _esc(item.get("latex", "")), cap)
    return ""


def outputs_html(items: List[Dict[str, Any]], blobs: List[bytes]) -> str:
    return "".join(item_html(i, blobs, k) for k, i in enumerate(items))


def plain_text(items: List[Dict[str, Any]]) -> str:
    """Outputs as text, for the console."""
    out = []
    for i in items:
        t = i.get("type")
        if t in ("stream", "text", "error"):
            out.append(i.get("text", ""))
        elif t == "image":
            out.append("<picture %s×%s>\n" % (i.get("width"), i.get("height")))
        elif t == "table":
            out.append("<table %d×%d>\n" % tuple((i.get("shape") or [0, 0])[:2]))
        elif t == "latex":
            out.append("$" + i.get("latex", "") + "$\n")
    text = "".join(out)
    return text if text.endswith("\n") or not text else text + "\n"
