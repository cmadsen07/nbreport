"""Exports that need no PySheet to open: CSV, Excel (.xlsx) and HTML.

All exports write the *current* contents: formula cells contribute their last
calculated value (recalculate first for fresh numbers).  The Python code is
not lost: the Excel export adds a "PySheet code" sheet listing every formula,
script and definition, and the HTML page shows a formula's code when the
pointer rests on its cell.

The .xlsx writer uses only the standard library (no openpyxl needed).
"""

from __future__ import annotations

import base64
import csv
import datetime as dt
import html
import io
import math
import os
import re
import tempfile
import zipfile
from typing import Any, Callable, Dict, List, Optional, Tuple
from xml.sax.saxutils import escape as xml_escape

from pysheet.kernel.addressing import col_to_letters, format_cell
from pyshared.kernel.values import ImageValue

from pysheet.core.cell import CellType
from pysheet.core.controls import control_of, control_value
from pysheet.core.condformat import effective_style
from pysheet.core.formatting import compact, format_number
from pysheet.core.styles import Style
from pysheet.core.workbook import Workbook
from pysheet.core.worksheet import DEFAULT_COL_WIDTH, DEFAULT_ROW_HEIGHT, Worksheet

__all__ = ["export_csv", "export_xlsx", "export_html", "ExportError"]


class ExportError(Exception):
    pass


def _atomic_write(path: str, data: bytes) -> None:
    directory = os.path.dirname(os.path.abspath(path)) or "."
    fd, tmp = tempfile.mkstemp(prefix=".~export.", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        try:
            os.replace(tmp, path)
        except PermissionError:  # shares that forbid replacing: write in place
            with open(path, "wb") as fh:
                fh.write(data)
            os.unlink(tmp)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


# ------------------------------------------------------------------ values
def _cell_output(wb: Workbook, sheet: Worksheet, r: int, c: int) -> Tuple[bool, Any, Optional[str]]:
    """(has content, value, error text) as shown in the grid."""
    cell = sheet.cells.get((r, c))
    if cell is not None and cell.kind is CellType.FORMULA and cell.error:
        return True, None, "#ERROR: %s" % (cell.error.get("message") or cell.error.get("kind") or "error")
    if cell is not None and cell.kind is CellType.LATEX:
        return bool(cell.source), cell.source, None
    if cell is not None and cell.kind is CellType.SCRIPT:
        return False, None, None
    ctl = control_of(cell)
    if ctl is not None:
        if ctl["type"] == "button":
            return True, ctl.get("label") or "Button", None
        return True, control_value(wb, (sheet.id, r, c), ctl), None
    has, value = sheet.display_value(r, c)
    return has and value is not None, value, None


def _plain(value: Any) -> Any:
    """numpy / pandas scalars -> Python."""
    root = type(value).__module__.partition(".")[0]
    if root in ("numpy", "pandas") and hasattr(value, "item") and getattr(value, "ndim", 0) == 0:
        try:
            return value.item()
        except (ValueError, TypeError):
            return value
    if root == "pandas" and type(value).__name__ == "Timestamp":
        return value.to_pydatetime()
    return value


def _display(value: Any, style: Style) -> str:
    value = _plain(value)
    if isinstance(value, ImageValue):
        return "[picture]"
    text = format_number(value, style.number_format) if style.number_format else None
    if text is not None:
        return text
    if isinstance(value, float) and value.is_integer() and abs(value) < 1e15:
        return format(value, ".10g")
    if isinstance(value, str):
        return value
    return compact(value, None, limit=10000)


def _extent(sheet: Worksheet) -> Tuple[int, int]:
    rows, cols = sheet.used_extent()
    return rows, cols


# --------------------------------------------------------------------- CSV
def export_csv(wb: Workbook, sheet_id: str, path: str, delimiter: str = ",", decimal: str = ".",
               formatted: bool = False) -> int:
    """Write one sheet as CSV (UTF-8 with BOM so Excel detects the encoding).
    Returns the number of rows written."""
    sheet = wb.sheet(sheet_id)
    rows, cols = _extent(sheet)
    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=delimiter, lineterminator="\r\n")
    for r in range(rows):
        line = []
        for c in range(cols):
            has, value, error = _cell_output(wb, sheet, r, c)
            if error:
                line.append(error)
                continue
            if not has:
                line.append("")
                continue
            value = _plain(value)
            cell = sheet.cells.get((r, c))
            style = effective_style(wb, sheet.id, r, c)
            if formatted:
                text = _display(value, style)
            elif isinstance(value, bool):
                text = "TRUE" if value else "FALSE"
            elif isinstance(value, (int, float)):
                text = repr(value) if isinstance(value, float) else str(value)
                if isinstance(value, float) and value.is_integer() and abs(value) < 1e15:
                    text = str(int(value))
            elif isinstance(value, (dt.date, dt.datetime)):
                text = value.isoformat(sep=" ") if isinstance(value, dt.datetime) else value.isoformat()
            else:
                text = _display(value, Style())
            if decimal != "." and isinstance(value, (int, float)) and not isinstance(value, bool):
                text = text.replace(".", decimal)
            line.append(text)
        while line and line[-1] == "":
            line.pop()
        writer.writerow(line)
    _atomic_write(path, ("﻿" + buf.getvalue()).encode("utf-8"))
    return rows


# -------------------------------------------------------------------- XLSX
_NS = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
_NS_R = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
_EXCEL_EPOCH = dt.datetime(1899, 12, 30)
_STRFTIME = [("%Y", "yyyy"), ("%y", "yy"), ("%m", "mm"), ("%d", "dd"), ("%H", "hh"), ("%M", "mm"), ("%S", "ss"),
             ("%B", "mmmm"), ("%b", "mmm"), ("%p", "AM/PM"), ("%I", "hh"), ("%%", "%")]


def excel_number_format(spec: Optional[str]) -> Optional[str]:
    """PySheet number format -> Excel format code (None = General)."""
    if not spec:
        return None
    if spec == "eng":
        return "##0.0E+0"
    if "%" in spec and not re.fullmatch(r",?\.\d+%", spec):
        out = spec
        for a, b in _STRFTIME:
            out = out.replace(a, b)
        return out if "%" not in out else None
    m = re.fullmatch(r"(,)?\.(\d+)([fe%])", spec)
    if not m:
        return None
    digits = int(m.group(2))
    frac = ("." + "0" * digits) if digits else ""
    base = ("#,##0" if m.group(1) else "0") + frac
    if m.group(3) == "%":
        return base + "%"
    if m.group(3) == "e":
        return "0" + frac + "E+00"
    return base


def _xlsx_sheet_names(wb: Workbook) -> List[str]:
    names: List[str] = []
    for sheet in wb.sheets:
        base = re.sub(r"[\[\]:*?/\\]", "_", sheet.name)[:31] or "Sheet"
        name, i = base, 2
        while name.lower() in (n.lower() for n in names) or name.lower() == "pysheet code":
            suffix = " (%d)" % i
            name = base[:31 - len(suffix)] + suffix
            i += 1
        names.append(name)
    return names


class _XlsxStyles:
    BORDER_MAP = {"thin": "thin", "medium": "medium", "thick": "thick", "dashed": "dashed", "dotted": "dotted",
                  "double": "double"}

    def __init__(self) -> None:
        self.fonts = ['<font><sz val="11"/><name val="Calibri"/></font>']
        self.fills = ['<fill><patternFill patternType="none"/></fill>', '<fill><patternFill patternType="gray125"/></fill>']
        self.borders = ["<border><left/><right/><top/><bottom/><diagonal/></border>"]
        self.numfmts: Dict[str, int] = {}
        self.xfs = ['<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>']
        self._xf_index: Dict[tuple, int] = {}
        self._index: Dict[Tuple[str, str], int] = {}

    def _intern(self, table: List[str], kind: str, xml: str) -> int:
        key = (kind, xml)
        if key not in self._index:
            table.append(xml)
            self._index[key] = len(table) - 1
        return self._index[key]

    @staticmethod
    def _rgb(color: Optional[str]) -> Optional[str]:
        if not color or not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
            return None
        return "FF" + color[1:].upper()

    def xf(self, style: Style, is_date: bool = False, is_datetime: bool = False) -> int:
        key = (style, is_date, is_datetime)
        if key in self._xf_index:
            return self._xf_index[key]
        # font
        parts = []
        if style.bold:
            parts.append("<b/>")
        if style.italic:
            parts.append("<i/>")
        if style.underline:
            parts.append("<u/>")
        parts.append('<sz val="%s"/>' % (style.font_size or 11))
        rgb = self._rgb(style.color)
        if rgb:
            parts.append('<color rgb="%s"/>' % rgb)
        parts.append('<name val="%s"/>' % xml_escape(style.font_family or "Calibri", {'"': "&quot;"}))
        font_id = self._intern(self.fonts, "font", "<font>%s</font>" % "".join(parts))
        fill_id = 0
        rgb = self._rgb(style.background)
        if rgb:
            fill_id = self._intern(self.fills, "fill", '<fill><patternFill patternType="solid"><fgColor rgb="%s"/>'
                                   '<bgColor indexed="64"/></patternFill></fill>' % rgb)
        border_parts = []
        for side in ("left", "right", "top", "bottom"):
            spec = getattr(style, "border_" + side)
            if spec:
                kind, _, color = spec.partition(" ")
                rgb = self._rgb(color) or "FF000000"
                border_parts.append('<%s style="%s"><color rgb="%s"/></%s>' % (
                    side, self.BORDER_MAP.get(kind, "thin"), rgb, side))
            else:
                border_parts.append("<%s/>" % side)
        border_id = 0
        if any("style=" in p for p in border_parts):
            border_id = self._intern(self.borders, "border", "<border>%s<diagonal/></border>" % "".join(border_parts))
        code = excel_number_format(style.number_format)
        if code is None and is_datetime:
            code = "yyyy-mm-dd hh:mm:ss"
        elif code is None and is_date:
            code = "yyyy-mm-dd"
        numfmt_id = 0
        if code:
            if code not in self.numfmts:
                self.numfmts[code] = 164 + len(self.numfmts)
            numfmt_id = self.numfmts[code]
        align = []
        if style.h_align and style.h_align != "general":
            align.append('horizontal="%s"' % style.h_align)
        if style.v_align:
            align.append('vertical="%s"' % style.v_align)
        if style.wrap:
            align.append('wrapText="1"')
        attrs = 'numFmtId="%d" fontId="%d" fillId="%d" borderId="%d" xfId="0"' % (numfmt_id, font_id, fill_id, border_id)
        for flag, value in (("applyNumberFormat", numfmt_id), ("applyFont", font_id), ("applyFill", fill_id),
                            ("applyBorder", border_id)):
            if value:
                attrs += ' %s="1"' % flag
        if align:
            xml = '<xf %s applyAlignment="1"><alignment %s/></xf>' % (attrs, " ".join(align))
        else:
            xml = "<xf %s/>" % attrs
        self.xfs.append(xml)
        self._xf_index[key] = len(self.xfs) - 1
        return self._xf_index[key]

    def xml(self) -> str:
        numfmts = "".join('<numFmt numFmtId="%d" formatCode="%s"/>' % (i, xml_escape(code, {'"': "&quot;"}))
                          for code, i in self.numfmts.items())
        return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<styleSheet %s>%s'
                '<fonts count="%d">%s</fonts><fills count="%d">%s</fills><borders count="%d">%s</borders>'
                '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
                '<cellXfs count="%d">%s</cellXfs>'
                '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>') % (
            _NS, ('<numFmts count="%d">%s</numFmts>' % (len(self.numfmts), numfmts)) if self.numfmts else "",
            len(self.fonts), "".join(self.fonts), len(self.fills), "".join(self.fills),
            len(self.borders), "".join(self.borders), len(self.xfs), "".join(self.xfs))


_ILLEGAL_XML = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _xml_text(text: str) -> str:
    text = _ILLEGAL_XML.sub("", text)
    if len(text) > 32767:
        text = text[:32760] + "…"
    return xml_escape(text)


def _inline(ref: str, s: int, text: str) -> str:
    space = ' xml:space="preserve"' if text != text.strip() or "\n" in text else ""
    return '<c r="%s"%s t="inlineStr"><is><t%s>%s</t></is></c>' % (ref, (' s="%d"' % s) if s else "", space, _xml_text(text))


def _sheet_xml(wb: Workbook, sheet: Worksheet, styles: _XlsxStyles) -> str:
    rows, cols = _extent(sheet)
    out = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<worksheet %s %s>' % (_NS, _NS_R)]
    out.append('<sheetFormatPr defaultRowHeight="%.2f" customHeight="1"/>' % (DEFAULT_ROW_HEIGHT * 0.75))
    widths = []
    for c in range(cols):
        px = sheet.col_widths.get(c, DEFAULT_COL_WIDTH)
        widths.append('<col min="%d" max="%d" width="%.2f" customWidth="1"/>' % (c + 1, c + 1, max(1.0, (px - 5) / 7.0)))
    if widths:
        out.append("<cols>%s</cols>" % "".join(widths))
    out.append("<sheetData>")
    for r in range(rows):
        cells_xml = []
        for c in range(cols):
            cell = sheet.cells.get((r, c))
            style = effective_style(wb, sheet.id, r, c)
            has, value, error = _cell_output(wb, sheet, r, c)
            ref = format_cell(r, c)
            value = _plain(value)
            if error:
                cells_xml.append(_inline(ref, styles.xf(style), error))
                continue
            if not has:
                if (cell is not None and cell.style_id) or (r, c) in sheet.cf_styles:
                    cells_xml.append('<c r="%s" s="%d"/>' % (ref, styles.xf(style)))
                continue
            if isinstance(value, bool):
                cells_xml.append('<c r="%s" s="%d" t="b"><v>%d</v></c>' % (ref, styles.xf(style), int(value)))
            elif isinstance(value, (int, float)) and math.isfinite(float(value)):
                cells_xml.append('<c r="%s" s="%d"><v>%s</v></c>' % (ref, styles.xf(style), repr(float(value)) if
                                                                     isinstance(value, float) else str(value)))
            elif isinstance(value, (dt.datetime, dt.date)):
                is_dt = isinstance(value, dt.datetime)
                moment = value if is_dt else dt.datetime(value.year, value.month, value.day)
                if moment.tzinfo is not None:
                    moment = moment.replace(tzinfo=None)
                serial = (moment - _EXCEL_EPOCH).total_seconds() / 86400.0
                cells_xml.append('<c r="%s" s="%d"><v>%r</v></c>' % (ref, styles.xf(style, not is_dt, is_dt), serial))
            else:
                cells_xml.append(_inline(ref, styles.xf(style), _display(value, style)))
        height = sheet.row_heights.get(r)
        attrs = ' ht="%.2f" customHeight="1"' % (height * 0.75) if height else ""
        if cells_xml or height:
            out.append('<row r="%d"%s>%s</row>' % (r + 1, attrs, "".join(cells_xml)))
    out.append("</sheetData>")
    merges = [m for m in sheet.merges if m[0] < max(rows, 1) + 1]
    if merges:
        out.append('<mergeCells count="%d">%s</mergeCells>' % (len(merges), "".join(
            '<mergeCell ref="%s:%s"/>' % (format_cell(m[0], m[1]), format_cell(m[2], m[3])) for m in merges)))
    out.append("</worksheet>")
    return "".join(out)


def _code_sheet_xml(wb: Workbook, names: List[str], styles: _XlsxStyles) -> Optional[str]:
    header = styles.xf(Style(bold=True, background="#e8eaed"))
    wrap = styles.xf(Style(wrap=True, v_align="top", font_family="Consolas"))
    top = styles.xf(Style(v_align="top"))
    rows: List[List[Tuple[str, int]]] = []
    if wb.global_code.strip():
        rows.append([("Workbook", top), ("", top), ("Definitions", top), (wb.global_code, wrap)])
    for name, src in wb.modules.items():
        rows.append([("Module", top), (name, top), ("Module", top), (src, wrap)])
    for sheet, xname in zip(wb.sheets, names):
        if sheet.code.strip():
            rows.append([(xname, top), ("", top), ("Sheet definitions", top), (sheet.code, wrap)])
        for (r, c), cell in sorted(sheet.cells.items()):
            if cell.kind in (CellType.FORMULA, CellType.SCRIPT, CellType.LATEX) and cell.source:
                rows.append([(xname, top), (format_cell(r, c), top), (cell.kind.value.capitalize(), top),
                             (cell.source, wrap)])
            if cell.flags and "textbox" in cell.flags and isinstance(cell.value, str):
                rows.append([(xname, top), (format_cell(r, c), top), ("Text box (Markdown)", top), (cell.value, wrap)])
            note = (cell.flags or {}).get("comment")
            if isinstance(note, dict) and note.get("text"):
                rows.append([(xname, top), (format_cell(r, c), top), ("Comment", top), (note["text"], wrap)])
    if not rows:
        return None
    out = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<worksheet %s %s>' % (_NS, _NS_R),
           '<cols><col min="1" max="1" width="18" customWidth="1"/><col min="2" max="2" width="8" customWidth="1"/>'
           '<col min="3" max="3" width="16" customWidth="1"/><col min="4" max="4" width="100" customWidth="1"/></cols>',
           "<sheetData>"]
    titles = ["Sheet", "Cell", "Type", "Python code"]
    out.append('<row r="1">%s</row>' % "".join(_inline("%s1" % col_to_letters(i), header, t) for i, t in enumerate(titles)))
    for i, row in enumerate(rows, start=2):
        out.append('<row r="%d">%s</row>' % (i, "".join(
            _inline("%s%d" % (col_to_letters(j), i), s, text) for j, (text, s) in enumerate(row))))
    out.append("</sheetData></worksheet>")
    return "".join(out)


def export_xlsx(wb: Workbook, path: str, include_code: bool = True) -> None:
    styles = _XlsxStyles()
    names = _xlsx_sheet_names(wb)
    sheets_xml = [_sheet_xml(wb, sheet, styles) for sheet in wb.sheets]
    code_xml = _code_sheet_xml(wb, names, styles) if include_code else None
    if code_xml is not None:
        sheets_xml.append(code_xml)
        names = names + ["PySheet code"]
    n = len(sheets_xml)
    content_types = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                     '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                     '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                     '<Default Extension="xml" ContentType="application/xml"/>'
                     '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                     '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
                     '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>'
                     '<Override PartName="/docProps/app.xml" ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/>'
                     + "".join('<Override PartName="/xl/worksheets/sheet%d.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>' % (i + 1) for i in range(n))
                     + "</Types>")
    rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
            '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>'
            '<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties" Target="docProps/app.xml"/>'
            "</Relationships>")
    workbook_xml = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<workbook %s %s><bookViews><workbookView/></bookViews><sheets>%s</sheets></workbook>' % (
        _NS, _NS_R, "".join('<sheet name="%s" sheetId="%d" r:id="rId%d"/>' % (xml_escape(name, {'"': "&quot;"}), i + 1, i + 1)
                            for i, name in enumerate(names))))
    wb_rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
               '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
               + "".join('<Relationship Id="rId%d" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet%d.xml"/>' % (i + 1, i + 1) for i in range(n))
               + '<Relationship Id="rId%d" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>' % (n + 1)
               + "</Relationships>")
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    core = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" '
            'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
            '<dc:creator>PySheet</dc:creator><dcterms:created xsi:type="dcterms:W3CDTF">%s</dcterms:created>'
            '<dcterms:modified xsi:type="dcterms:W3CDTF">%s</dcterms:modified></cp:coreProperties>' % (now, now))
    app = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
           '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties">'
           "<Application>PySheet</Application></Properties>")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", rels)
        zf.writestr("docProps/core.xml", core)
        zf.writestr("docProps/app.xml", app)
        zf.writestr("xl/workbook.xml", workbook_xml)
        zf.writestr("xl/_rels/workbook.xml.rels", wb_rels)
        zf.writestr("xl/styles.xml", styles.xml())
        for i, xml in enumerate(sheets_xml):
            zf.writestr("xl/worksheets/sheet%d.xml" % (i + 1), xml)
    _atomic_write(path, buf.getvalue())


# -------------------------------------------------------------------- HTML
LatexRenderer = Callable[[str], Optional[Tuple[str, bytes]]]   # source -> (mime, data)


def mathtext_renderer(source: str) -> Optional[Tuple[str, bytes]]:
    """Render LaTeX with Matplotlib MathText to SVG (None if unavailable)."""
    try:
        from matplotlib import mathtext
    except Exception:  # pragma: no cover - matplotlib missing
        return None
    text = (source or "").strip()
    if not text:
        return None
    if "$" not in text:
        text = "$" + text.replace("\n", " ") + "$"
    buf = io.BytesIO()
    try:
        mathtext.math_to_image(text, buf, dpi=100, format="svg")
    except Exception:
        return None
    return "image/svg+xml", buf.getvalue()


def _img_tag(value: ImageValue, max_width: Optional[int] = None, extra: str = "") -> str:
    mime = "image/svg+xml" if value.format == "svg" else "image/png"
    width = value.width or None
    style = ""
    if width:
        style = "width:%dpx;" % (min(width, max_width) if max_width else width)
    return '<img src="data:%s;base64,%s" style="%smax-width:100%%;" alt="picture"%s>' % (
        mime, base64.b64encode(value.data).decode("ascii"), style, extra)


_HTML_CSS = """
body { font-family: Segoe UI, Calibri, Arial, sans-serif; font-size: 14px; color: #202124; margin: 24px; }
h1 { font-size: 20px; margin: 0 0 4px 0; }
.meta { color: #5f6368; font-size: 12px; margin-bottom: 18px; }
nav a { margin-right: 12px; }
section { margin: 28px 0; }
h2 { font-size: 16px; border-bottom: 1px solid #dadce0; padding-bottom: 4px; }
.wrap { overflow-x: auto; }
table.sheet { border-collapse: collapse; table-layout: fixed; }
table.sheet td, table.sheet th { border: 1px solid #e0e0e0; padding: 2px 5px; overflow: hidden;
  white-space: nowrap; vertical-align: bottom; text-overflow: ellipsis; }
table.sheet th { background: #f1f3f4; color: #5f6368; font-weight: normal; font-size: 12px; text-align: center; }
td.num { text-align: right; }
td.err { color: #d93025; }
td.formula { cursor: help; }
td img { display: block; }
.charts { display: flex; flex-wrap: wrap; gap: 16px; margin-top: 16px; }
.charts figure { margin: 0; }
.charts figcaption { font-size: 12px; color: #5f6368; }
.charts figure.textbox { border: 1px solid #dadce0; padding: 8px; box-sizing: border-box; }
.charts figure.textbox img { max-width: 100%; }
td.note { background-image: linear-gradient(225deg, #d93025 6px, transparent 6px); }
"""


def _css_style(style: Style) -> str:
    parts = []
    if style.bold:
        parts.append("font-weight:bold")
    if style.italic:
        parts.append("font-style:italic")
    if style.underline:
        parts.append("text-decoration:underline")
    if style.color:
        parts.append("color:%s" % style.color)
    if style.background:
        parts.append("background:%s" % style.background)
    if style.font_family:
        parts.append("font-family:'%s'" % style.font_family.replace("'", ""))
    if style.font_size:
        parts.append("font-size:%spt" % style.font_size)
    if style.h_align and style.h_align != "general":
        parts.append("text-align:%s" % style.h_align)
    if style.v_align:
        parts.append("vertical-align:%s" % {"center": "middle"}.get(style.v_align, style.v_align))
    if style.wrap:
        parts.append("white-space:pre-wrap")
    for side in ("top", "bottom", "left", "right"):
        spec = getattr(style, "border_" + side)
        if spec:
            kind, _, color = spec.partition(" ")
            width = {"medium": 2, "thick": 3}.get(kind, 1)
            line = {"dashed": "dashed", "dotted": "dotted", "double": "double"}.get(kind, "solid")
            parts.append("border-%s:%dpx %s %s" % (side, width if line != "double" else 3, line, color or "#000"))
    return ";".join(parts)


TextboxRenderer = Callable[[str, Dict[str, str], int], str]   # markdown, images, width -> HTML


def export_html(wb: Workbook, path: str, title: str = "Workbook",
                latex_renderer: Optional[LatexRenderer] = mathtext_renderer, headers: bool = True,
                textbox_renderer: Optional[TextboxRenderer] = None) -> None:
    """A single self-contained HTML file: every sheet as a table, pictures,
    charts and LaTeX embedded; hover a calculated cell to see its code."""
    from pysheet.core.charts import chart_anchor, chart_of, comment_of, is_textbox

    esc = html.escape
    out = ["<!DOCTYPE html><html><head><meta charset='utf-8'><title>%s</title><style>%s</style></head><body>"
           % (esc(title), _HTML_CSS)]
    out.append("<h1>%s</h1><div class='meta'>Exported from PySheet on %s. Values as last calculated.</div>"
               % (esc(title), dt.datetime.now().strftime("%Y-%m-%d %H:%M")))
    if len(wb.sheets) > 1:
        out.append("<nav>%s</nav>" % "".join("<a href='#s%d'>%s</a>" % (i, esc(s.name)) for i, s in enumerate(wb.sheets)))
    for si, sheet in enumerate(wb.sheets):
        rows, cols = _extent(sheet)
        floating = []
        hidden = set()
        for (r, c), cell in sheet.cells.items():
            ch = chart_of(cell)
            if ch is not None and ch.get("placement", "sheet") != "cell" and (
                    isinstance(cell.value, ImageValue) or is_textbox(cell)):
                floating.append(((r, c), ch, cell))
                hidden.add((r, c))
        out.append("<section id='s%d'><h2>%s</h2>" % (si, esc(sheet.name)))
        if rows and cols:
            covered = set()
            spans = {}
            for m in sheet.merges:
                spans[(m[0], m[1])] = (m[2] - m[0] + 1, m[3] - m[1] + 1)
                for r in range(m[0], m[2] + 1):
                    for c in range(m[1], m[3] + 1):
                        if (r, c) != (m[0], m[1]):
                            covered.add((r, c))
            out.append("<div class='wrap'><table class='sheet'><colgroup>%s%s</colgroup>" % (
                "<col style='width:40px'>" if headers else "",
                "".join("<col style='width:%dpx'>" % sheet.col_widths.get(c, DEFAULT_COL_WIDTH) for c in range(cols))))
            if headers:
                out.append("<tr><th></th>%s</tr>" % "".join("<th>%s</th>" % col_to_letters(c) for c in range(cols)))
            for r in range(rows):
                height = sheet.row_heights.get(r, DEFAULT_ROW_HEIGHT)
                out.append("<tr style='height:%dpx'>%s" % (height, "<th>%d</th>" % (r + 1) if headers else ""))
                for c in range(cols):
                    if (r, c) in covered:
                        continue
                    cell = sheet.cells.get((r, c))
                    style = effective_style(wb, sheet.id, r, c)
                    attrs = []
                    span = spans.get((r, c))
                    if span:
                        if span[0] > 1:
                            attrs.append("rowspan='%d'" % span[0])
                        if span[1] > 1:
                            attrs.append("colspan='%d'" % span[1])
                    classes = []
                    css = _css_style(style)
                    content = ""
                    if (r, c) not in hidden:
                        has, value, error = _cell_output(wb, sheet, r, c)
                        value = _plain(value)
                        if error:
                            classes.append("err")
                            content = esc(error)
                        elif has and cell is not None and cell.kind is CellType.LATEX:
                            rendered = latex_renderer(cell.source) if latex_renderer else None
                            if rendered:
                                content = "<img src='data:%s;base64,%s' alt='%s'>" % (
                                    rendered[0], base64.b64encode(rendered[1]).decode("ascii"), esc(cell.source, quote=True))
                            else:
                                content = "<code>%s</code>" % esc(cell.source)
                        elif has and isinstance(value, ImageValue):
                            content = _img_tag(value, sheet.col_widths.get(c, DEFAULT_COL_WIDTH) * (span[1] if span else 1))
                        elif has:
                            ctl = control_of(cell)
                            if ctl is not None and ctl["type"] == "checkbox":
                                content = "☑" if value else "☐"
                            else:
                                content = esc(_display(value, style))
                            if isinstance(value, (int, float)) and not isinstance(value, bool) and not style.h_align:
                                classes.append("num")
                        tip = []
                        if cell is not None and cell.kind is CellType.FORMULA and cell.source:
                            classes.append("formula")
                            tip.append("=" + cell.source)
                        note = comment_of(cell)
                        if note:
                            classes.append("note")
                            tip.insert(0, "Comment: " + note)
                        if tip:
                            attrs.append("title='%s'" % esc("\n\n".join(tip), quote=True))
                    if classes:
                        attrs.append("class='%s'" % " ".join(classes))
                    if css:
                        attrs.append("style=\"%s\"" % esc(css, quote=True))
                    out.append("<td%s>%s</td>" % ((" " + " ".join(attrs)) if attrs else "", content))
                out.append("</tr>")
            out.append("</table></div>")
        else:
            out.append("<p class='meta'>(empty sheet)</p>")
        if sheet.backgrounds:
            # Positions in a browser table don't match the grid's pixels, so
            # pictures behind the cells are listed with the cell they start at.
            out.append("<div class='charts'>")
            for pic in sheet.backgrounds:
                out.append("<figure style='opacity:%s'>%s<figcaption>Picture behind the cells from %s%s</figcaption></figure>" % (
                    "%g" % pic.opacity, _img_tag(pic.image, pic.width), format_cell(pic.row, pic.col),
                    (": " + esc(pic.name)) if pic.name else ""))
            out.append("</div>")
        if floating:
            out.append("<div class='charts'>")
            for (r, c), ch, cell in sorted(floating, key=lambda item: chart_anchor((sheet.id,) + item[0], item[1])):
                note = comment_of(cell)
                note_html = "<div class='meta'>Comment: %s</div>" % esc(note) if note else ""
                if is_textbox(cell):
                    opts = cell.flags.get("textbox") or {}
                    bg = opts.get("background", "#ffffff")
                    markdown = cell.value if isinstance(cell.value, str) else ""
                    body = (textbox_renderer(markdown, opts.get("images") or {}, ch.get("width", 320) - 16)
                            if textbox_renderer else "<pre style='white-space:pre-wrap'>%s</pre>" % esc(markdown))
                    out.append("<figure class='textbox' style='width:%dpx;background:%s'>%s%s</figure>" % (
                        ch.get("width", 320), "transparent" if bg == "none" else bg, body, note_html))
                    continue
                caption = ch.get("title") or ("Chart at %s" % format_cell(r, c))
                out.append("<figure>%s<figcaption title='%s'>%s</figcaption>%s</figure>" % (
                    _img_tag(cell.value, ch.get("width")), esc("=" + (cell.source or ""), quote=True), esc(caption),
                    note_html))
            out.append("</div>")
        out.append("</section>")
    out.append("</body></html>")
    _atomic_write(path, "".join(out).encode("utf-8"))
