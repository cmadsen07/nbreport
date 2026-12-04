"""Embedded workbooks: reading them once, chart pictures, figure renders, values for code.

Qt-free; the window part is ``gui/sheets_ui.py``.  Excel chart pictures are
stored with the bundle's rebuildable renders, named after the workbook's
content (``workbooks/<id>.render/<sha12>-<sheet>-<n>.png``), so a workbook
edited in Excel gets fresh pictures and stale ones are dropped.
"""

from __future__ import annotations

import hashlib
from collections import OrderedDict
from typing import Any, Dict, Iterable, List, Optional, Tuple

from pyreport import sheets as SH
from pyreport.model import schema as S
from pyreport.model.attrs import is_label


def content_hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:12]


def _render_prefix(wid: str, data: bytes) -> str:
    return "workbooks/%s.render/%s-" % (wid, content_hash(data))


def chart_images(bundle, wid: str) -> Dict[str, bytes]:
    w = bundle.workbooks.get(wid)
    if w is None:
        return {}
    prefix = _render_prefix(wid, w.data)
    return {name[len(prefix):-4]: data for name, data in bundle.renders.items()
            if name.startswith(prefix) and name.endswith(".png")}


def has_chart_images(bundle, wid: str) -> bool:
    w = bundle.workbooks.get(wid)
    if w is None:
        return False
    marker = _render_prefix(wid, w.data) + "done"
    return marker in bundle.renders


def store_chart_images(bundle, wid: str, data: bytes, pictures: Dict[str, bytes]) -> bool:
    """Keep Excel's chart pictures for the workbook content *data* (False: the workbook changed meanwhile)."""
    w = bundle.workbooks.get(wid)
    if w is None or w.data != data:
        return False
    drop_renders(bundle, wid)
    prefix = _render_prefix(wid, data)
    for key, png in pictures.items():
        bundle.renders[prefix + key + ".png"] = png
    bundle.renders[prefix + "done"] = b"1"  # asked Excel once for this content, even if it found no charts
    return True


def drop_renders(bundle, wid: str) -> None:
    for name in [n for n in bundle.renders if n.startswith("workbooks/%s.render/" % wid)]:
        del bundle.renders[name]


class BookCache:
    """Books read from workbook bytes, the few most recent kept (reading an xlsx takes a moment)."""

    def __init__(self, size: int = 8):
        self.size = size
        self._items: "OrderedDict[Tuple[str, str, Tuple[str, ...]], SH.Book]" = OrderedDict()

    def get(self, bundle, wid: str) -> SH.Book:
        w = bundle.workbooks.get(wid)
        if w is None:
            raise SH.SheetError("the workbook is not stored in this document (%s)" % wid)
        charts = chart_images(bundle, wid) if w.ext != "pysheet" else {}
        key = (w.ext, content_hash(w.data), tuple(sorted(charts)))
        book = self._items.get(key)
        if book is None:
            book = SH.load_book(w.data, w.ext, charts)
            self._items[key] = book
            while len(self._items) > self.size:
                self._items.popitem(last=False)
        else:
            self._items.move_to_end(key)
        return book

    def clear(self) -> None:
        self._items.clear()


def sheet_figures(doc) -> Iterable[S.Node]:
    for n in doc.nodes():
        if n["type"] == "sheetFigure":
            yield n


def figure_render(bundle, cache: BookCache, attrs: Dict[str, Any]) -> Dict[str, Any]:
    """The editor's view of one sheet figure: {html, warnings, title, chart} or {error}."""
    wid, address, chart = SH.figure_spec(attrs)
    w = bundle.workbooks.get(wid)
    title = w.name if w is not None else "Sheet"
    try:
        book = cache.get(bundle, wid)
        r = SH.render_html(book, address, chart)
    except SH.SheetError as exc:
        return {"error": str(exc), "title": title}
    sheet = r.get("sheet")
    if sheet and len(book.sheets) > 1:
        title += " · " + sheet
    r["title"] = title
    r["chart"] = bool(chart)
    if not chart and attrs.get("as") == "table":
        try:
            _, region = SH.resolve(book, address)
        except SH.SheetError:
            region = None
        if region is not None:
            cells = (region[2] - region[0] + 1) * (region[3] - region[1] + 1)
            if cells > SH.TABLE_CELL_LIMIT:
                r["warnings"] = list(r["warnings"]) + [
                    "%d cells: too many for a Word table, the export uses a picture" % cells]
    return r


def renders(bundle, cache: BookCache) -> Dict[str, Dict[str, Any]]:
    out = {}
    for n in sheet_figures(bundle.document):
        a = S.attrs_of(n)
        if a.get("id"):
            out[a["id"]] = figure_render(bundle, cache, a)
    return out


def signature(bundle) -> Tuple:
    """What the renders depend on (figures' attributes, workbook contents, chart pictures)."""
    figs = tuple((S.attrs_of(n).get("id"), S.attrs_of(n).get("src"), S.attrs_of(n).get("range"),
                  S.attrs_of(n).get("as"), tuple(sorted((S.attrs_of(n).get("extra") or {}).items())))
                 for n in sheet_figures(bundle.document))
    books = tuple((wid, content_hash(w.data), len(chart_images(bundle, wid))) for wid, w in sorted(bundle.workbooks.items()))
    return figs, books


def kernel_workbooks(bundle, cache: BookCache) -> Dict[str, Dict[str, Any]]:
    """What ``workbook(name)`` reads: {key: {name, sheet, range, values}} for each figure's workbook.

    Keys: the figure's label (``tbl:budget``) and the workbook's file name
    with and without its extension.  ``values`` is {sheet: {"B4": value}}.
    """
    out: Dict[str, Dict[str, Any]] = {}
    values_of: Dict[str, Any] = {}

    def values(wid: str):
        if wid not in values_of:
            try:
                values_of[wid] = SH.values(cache.get(bundle, wid))
            except SH.SheetError:
                values_of[wid] = None
        return values_of[wid]

    for n in sheet_figures(bundle.document):
        a = S.attrs_of(n)
        wid, address, _chart = SH.figure_spec(a)
        w = bundle.workbooks.get(wid)
        v = values(wid) if w is not None else None
        if v is None:
            continue
        try:
            sheet_name, rng = SH.split_sheet(address or "")
        except SH.SheetError:
            sheet_name, rng = None, ""
        entry = {"name": w.name, "sheet": sheet_name or next(iter(v), None), "range": rng, "values": v}
        if is_label(a.get("id")):
            out[a["id"]] = entry
        stem = w.name.rsplit(".", 1)[0] if "." in w.name else w.name
        for key in (w.name, stem):
            out.setdefault(key, {**entry, "range": ""} if key not in out else out[key])
    return out


def workbook_labels(doc) -> List[str]:
    return [S.attrs_of(n)["id"] for n in sheet_figures(doc) if is_label(S.attrs_of(n).get("id"))]
