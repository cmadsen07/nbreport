"""Workbooks shown as sheet figures (SPEC §9): read, address, render.

A workbook (``.pysheet`` or ``.xlsx``, embedded in the bundle) is read into a
small common model, :class:`Book`: per sheet the cells' shown text, value and
style, merges, column widths, row heights, charts and the print area.
PyReport never recalculates: ``.pysheet`` cells show PySheet's cached results
and ``.xlsx`` cells Excel's cached values; formulas without one are counted
(``Sheet.uncalculated``) so the figure can warn.

* ``.pysheet`` is read with PySheet's own headless modules (the workbook file,
  styles, number formats).
* ``.xlsx`` is read with openpyxl (values, number formats, fonts, fills,
  borders, merges, widths).  Excel charts are not drawn by openpyxl: their
  pictures come from Excel itself (``export/excel_charts.py``) and are passed
  in as ``chart_images``.

Addresses: ``Sheet!A1:F30``, ``'My sheet'!B2:C9``, ``A1:F30`` (the first
sheet), ``Sheet`` (its print area, else everything used) or nothing.
"""

from __future__ import annotations

import base64
import datetime as dt
import html
import io
import math
import os
import re
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Tuple

Region = Tuple[int, int, int, int]  # r1, c1, r2, c2 (inclusive, 0-based)

MAX_ROWS = 500           # editor render: the frame scrolls, very large sheets are cut
MAX_COLS = 60
TABLE_CELL_LIMIT = 400   # as=table exports as a Word table up to this many cells
DEFAULT_COL_PX = 80
DEFAULT_ROW_PX = 22


class SheetError(ValueError):
    pass


# ----------------------------------------------------------------------- model

@dataclass
class Cell:
    text: str = ""
    value: Any = None
    style: Dict[str, Any] = field(default_factory=dict)   # bold italic underline strike color background
    number: bool = False                                  # h_align v_align wrap font_size font_family
    error: bool = False                                   # border_top/bottom/left/right ("thin #000000")
    image: Optional[bytes] = None                         # a picture in the cell (PNG)


@dataclass
class Chart:
    key: str                     # how a figure names it: the anchor cell (PySheet) or "1", "2", ... (Excel)
    title: str
    anchor: Tuple[int, int]
    png: Optional[bytes] = None  # None: no picture available (Excel not installed)
    width: int = 480
    height: int = 300


@dataclass
class Sheet:
    name: str
    cells: Dict[Tuple[int, int], Cell] = field(default_factory=dict)
    merges: List[Region] = field(default_factory=list)
    col_widths: Dict[int, int] = field(default_factory=dict)   # px
    row_heights: Dict[int, int] = field(default_factory=dict)  # px
    charts: List[Chart] = field(default_factory=list)
    print_area: Optional[Region] = None
    uncalculated: int = 0        # formulas without a cached value

    def extent(self) -> Tuple[int, int]:
        rows = cols = 0
        for (r, c), cell in self.cells.items():
            if cell.text or cell.image or cell.style.get("background"):
                rows, cols = max(rows, r + 1), max(cols, c + 1)
        for m in self.merges:
            rows, cols = max(rows, m[2] + 1), max(cols, m[3] + 1)
        return rows, cols

    def used_region(self) -> Optional[Region]:
        rows, cols = self.extent()
        return (0, 0, rows - 1, cols - 1) if rows and cols else None

    def col_px(self, c: int) -> int:
        return self.col_widths.get(c, DEFAULT_COL_PX)

    def row_px(self, r: int) -> int:
        return self.row_heights.get(r, DEFAULT_ROW_PX)

    def chart(self, key: str) -> Optional[Chart]:
        k = str(key).strip().upper()
        return next((ch for ch in self.charts if ch.key.upper() == k or ch.title.upper() == k), None)


@dataclass
class Book:
    ext: str
    sheets: List[Sheet] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    # named ranges and Excel tables: lower-case name -> (sheet name, "A1:C9"); a sheet-scoped
    # name is stored as "sheet!name" (both lower case)
    names: Dict[str, Tuple[str, str]] = field(default_factory=dict)
    name_list: List[str] = field(default_factory=list)   # the same names as written in the workbook

    def name(self, text: str, sheet: Optional[str] = None) -> Optional[Tuple[str, str]]:
        """A named range or table (sheet, range) by name, or None.  *sheet*: look at its local names first."""
        key = text.strip().lower()
        if sheet and (sheet.lower() + "!" + key) in self.names:
            return self.names[sheet.lower() + "!" + key]
        return self.names.get(key)

    def sheet(self, name: Optional[str] = None) -> Sheet:
        if not self.sheets:
            raise SheetError("the workbook has no sheets")
        if not name:
            return self.sheets[0]
        low = name.lower()
        for s in self.sheets:
            if s.name.lower() == low:
                return s
        raise SheetError("no sheet %r in the workbook (sheets: %s)" % (name, ", ".join(s.name for s in self.sheets)))

    @property
    def uncalculated(self) -> int:
        return sum(s.uncalculated for s in self.sheets)


# ----------------------------------------------------------------------- addresses

_CELL = re.compile(r"^\$?([A-Za-z]{1,3})\$?(\d{1,7})$")


def col_letters(c: int) -> str:
    s = ""
    c += 1
    while c:
        c, rem = divmod(c - 1, 26)
        s = chr(65 + rem) + s
    return s


def parse_cell(text: str) -> Tuple[int, int]:
    m = _CELL.match(text.strip())
    if not m:
        raise SheetError("%r is not a cell address (like B4)" % text)
    col = 0
    for ch in m.group(1).upper():
        col = col * 26 + ord(ch) - 64
    row = int(m.group(2))
    if row < 1:
        raise SheetError("%r is not a cell address (rows start at 1)" % text)
    return row - 1, col - 1


def cell_name(r: int, c: int) -> str:
    return "%s%d" % (col_letters(c), r + 1)


def region_name(reg: Region) -> str:
    a, b = cell_name(reg[0], reg[1]), cell_name(reg[2], reg[3])
    return a if a == b else a + ":" + b


def split_sheet(text: str) -> Tuple[Optional[str], str]:
    """"'My sheet'!A1:B2" -> ("My sheet", "A1:B2"); "A1" -> (None, "A1"); "Data" -> ("Data", "")."""
    text = (text or "").strip()
    if text.startswith("'"):
        k = 1
        name = []
        while k < len(text):
            if text[k] == "'":
                if text[k + 1:k + 2] == "'":
                    name.append("'")
                    k += 2
                    continue
                break
            name.append(text[k])
            k += 1
        rest = text[k + 1:]
        if rest.startswith("!"):
            rest = rest[1:]
        elif rest:
            raise SheetError("%r: expected ! after the sheet name" % text)
        return "".join(name), rest.strip()
    if "!" in text:
        name, _, rest = text.rpartition("!")
        return name.strip(), rest.strip()
    if text and re.match(r"^\$?[A-Za-z]{1,3}\$?\d+(:\$?[A-Za-z]{1,3}\$?\d+)?$", text):
        return None, text
    return (text or None), ""


def parse_region(text: str) -> Region:
    a, _, b = text.partition(":")
    r1, c1 = parse_cell(a)
    r2, c2 = parse_cell(b) if b else (r1, c1)
    return min(r1, r2), min(c1, c2), max(r1, r2), max(c1, c2)


def quote_sheet(name: str) -> str:
    if re.match(r"^[A-Za-z_][A-Za-z0-9_.]*$", name) and not _CELL.match(name):
        return name
    return "'" + name.replace("'", "''") + "'"


def resolve(book: Book, address: Optional[str]) -> Tuple[Sheet, Optional[Region]]:
    """The sheet and region an address names (region None: an empty sheet).

    An address is ``"Sheet!A1:C9"``, ``"A1:C9"`` (the first sheet), ``"Sheet"``
    (its print area or everything used), or the name of a **named range** or
    **Excel table** (``"Limits"``, ``"Sheet!LocalName"``).  A sheet of the
    same name wins over a named range.
    """
    name, rng = split_sheet(address or "")
    if rng and not _is_region(rng):  # "Sheet!Name": a sheet-scoped name
        found = book.name(rng, name)
        if found is None:
            raise SheetError("%r is neither a cell range nor a named range of the workbook%s"
                             % (address, _names_hint(book)))
        return book.sheet(found[0]), parse_region(found[1])
    if name and not rng and not any(s.name.lower() == name.lower() for s in book.sheets):
        found = book.name(name)
        if found is None:
            raise SheetError("no sheet or named range %r in the workbook (sheets: %s)%s"
                             % (name, ", ".join(s.name for s in book.sheets), _names_hint(book)))
        return book.sheet(found[0]), parse_region(found[1])
    sheet = book.sheet(name)
    if rng:
        return sheet, parse_region(rng)
    return sheet, sheet.print_area or sheet.used_region()


def _is_region(text: str) -> bool:
    return bool(re.match(r"^\$?[A-Za-z]{1,3}\$?\d+(:\$?[A-Za-z]{1,3}\$?\d+)?$", text.strip()))


def _names_hint(book: Book) -> str:
    names = sorted(set(book.name_list), key=str.lower)
    if not names:
        return ""
    return " (named ranges: %s%s)" % (", ".join(names[:20]), " …" if len(names) > 20 else "")


# ----------------------------------------------------------------------- loading

def load_book(data: bytes, ext: str, chart_images: Optional[Dict[str, bytes]] = None) -> Book:
    """Read an embedded workbook.  *chart_images*: "<sheet index>-<n>" -> PNG for Excel charts."""
    ext = ext.lower().lstrip(".")
    if ext == "pysheet":
        return _load_pysheet(data)
    if ext in ("xlsx", "xlsm"):
        return _load_xlsx(data, chart_images or {})
    raise SheetError("only .pysheet and .xlsx workbooks can be shown, not .%s" % ext)


def _png_size(data: bytes) -> Tuple[int, int]:
    if data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) >= 24:
        return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
    return 0, 0


def _load_pysheet(data: bytes) -> Book:
    from pyshared.kernel.values import ImageValue
    from pysheet.core.cell import CalcState, CellType
    from pysheet.core.charts import chart_of, is_textbox
    from pysheet.core.condformat import effective_style
    from pysheet.persistence.export import _cell_output, _display, _plain
    from pysheet.persistence.workbook_file import WorkbookFileError, load_workbook

    fd, path = tempfile.mkstemp(suffix=".pysheet", prefix="pyreport-")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        try:
            wb = load_workbook(path)
        except WorkbookFileError as exc:
            raise SheetError("cannot read the PySheet workbook: %s" % exc) from None
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass
    book = Book("pysheet")
    for ws in wb.sheets:
        sheet = Sheet(ws.name)
        sheet.merges = [tuple(m) for m in ws.merges]
        sheet.col_widths = {int(c): int(w) for c, w in ws.col_widths.items()}
        sheet.row_heights = {int(r): int(h) for r, h in ws.row_heights.items()}
        floating = set()
        for (r, c), cell in sorted(ws.cells.items()):
            ch = chart_of(cell)
            if ch is not None and ch.get("placement", "sheet") != "cell":
                floating.add((r, c))
                if not is_textbox(cell) and (isinstance(cell.value, ImageValue) or cell.kind is CellType.FORMULA):
                    img = cell.value if isinstance(cell.value, ImageValue) else None  # None: not calculated
                    anchor = ch.get("anchor") or (r, c)
                    png = img.data if img is not None and img.format == "png" else None
                    w, h = _png_size(png) if png else (0, 0)
                    scale = (img.scale if img is not None else 1.0) or 1.0
                    sheet.charts.append(Chart(cell_name(r, c), str(ch.get("title") or ""), (anchor[0], anchor[1]), png,
                                              int(ch.get("width") or (img.width if img else 0) or (w / scale) or 480),
                                              int(ch.get("height") or (img.height if img else 0) or (h / scale) or 300)))
            if cell.kind is CellType.FORMULA and cell.state is CalcState.PENDING:
                sheet.uncalculated += 1
        rows, cols = ws.used_extent()
        for r in range(rows):
            for c in range(cols):
                if (r, c) in floating:
                    continue
                style = effective_style(wb, ws.id, r, c)
                st = {k: v for k, v in style.to_dict().items() if k != "number_format"}
                has, value, error = _cell_output(wb, ws, r, c)
                value = _plain(value)
                cell = ws.cells.get((r, c))
                if error:
                    sheet.cells[(r, c)] = Cell(error, None, st, error=True)
                elif has and isinstance(value, ImageValue):
                    sheet.cells[(r, c)] = Cell("[picture]", None, st,
                                               image=value.data if value.format == "png" else None)
                elif has:
                    if cell is not None and cell.kind is CellType.LATEX:
                        text = "$" + (cell.source or "") + "$"
                    elif isinstance(value, bool):
                        text = "TRUE" if value else "FALSE"
                    else:
                        text = _display(value, style)
                    num = isinstance(value, (int, float)) and not isinstance(value, bool)
                    sheet.cells[(r, c)] = Cell(text, value, st, number=num)
                elif st:
                    sheet.cells[(r, c)] = Cell("", None, st)
        book.sheets.append(sheet)
    if book.uncalculated:
        book.warnings.append("%d formula cell(s) have no calculated value: open the workbook in PySheet, "
                             "recalculate and save" % book.uncalculated)
    return book


# ---- xlsx

_DEFAULT_THEME = ["000000", "FFFFFF", "44546A", "E7E6E6", "4472C4", "ED7D31", "A5A5A5", "FFC000", "5B9BD5",
                  "70AD47"]  # dk1 lt1 dk2 lt2 accent1..6 (Office)


def _theme_colors(wb) -> List[str]:
    raw = getattr(wb, "loaded_theme", None)
    if not raw:
        return list(_DEFAULT_THEME)
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        return list(_DEFAULT_THEME)
    ns = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
    scheme = root.find(".//%sclrScheme" % ns)
    if scheme is None:
        return list(_DEFAULT_THEME)
    out = []
    for child in list(scheme)[:10]:
        val = None
        for el in child:
            val = el.get("lastClr") or el.get("val")
        out.append((val or "000000").upper()[-6:])
    return out + _DEFAULT_THEME[len(out):]


def _tint(hex6: str, tint: float) -> str:
    r, g, b = (int(hex6[k:k + 2], 16) for k in (0, 2, 4))
    if tint < 0:
        r, g, b = (int(v * (1 + tint)) for v in (r, g, b))
    elif tint > 0:
        r, g, b = (int(v + (255 - v) * tint) for v in (r, g, b))
    return "#%02x%02x%02x" % (max(0, min(255, r)), max(0, min(255, g)), max(0, min(255, b)))


def _color(color, theme: List[str]) -> Optional[str]:
    if color is None:
        return None
    try:
        kind = color.type
        if kind == "rgb":
            rgb = str(color.rgb or "")
            if len(rgb) == 8 and rgb[:2] == "00" and rgb != "00000000":
                rgb = "FF" + rgb[2:]  # some writers store 00 alpha for opaque colours
            if len(rgb) != 8 or rgb[:2] == "00":
                return None
            return _tint(rgb[2:], float(color.tint or 0))
        if kind == "theme":
            # Excel swaps the first pairs: 0 = lt1 (background), 1 = dk1 (text), 2 = lt2, 3 = dk2
            idx = {0: 1, 1: 0, 2: 3, 3: 2}.get(int(color.theme), int(color.theme))
            if 0 <= idx < len(theme):
                return _tint(theme[idx], float(color.tint or 0))
        if kind == "indexed":
            from openpyxl.styles.colors import COLOR_INDEX

            i = int(color.indexed)
            if i < len(COLOR_INDEX) and i not in (64, 65):
                rgb = COLOR_INDEX[i]
                return _tint(rgb[-6:], float(color.tint or 0))
    except (TypeError, ValueError, AttributeError):
        return None
    return None


_BORDER_KIND = {"thin": "thin", "hair": "thin", "dotted": "dotted", "dashed": "dashed", "mediumDashed": "dashed",
                "dashDot": "dashed", "mediumDashDot": "dashed", "dashDotDot": "dotted", "medium": "medium",
                "thick": "thick", "double": "double", "slantDashDot": "dashed", "mediumDashDotDot": "dashed"}


def _xlsx_style(cell, theme: List[str]) -> Dict[str, Any]:
    st: Dict[str, Any] = {}
    f = cell.font
    if f is not None:
        if f.b:
            st["bold"] = True
        if f.i:
            st["italic"] = True
        if f.u and f.u != "none":
            st["underline"] = True
        if f.strike:
            st["strike"] = True
        col = _color(f.color, theme)
        if col and col != "#000000":
            st["color"] = col
        if f.sz and abs(float(f.sz) - 11.0) > 0.01:
            st["font_size"] = float(f.sz)
        if f.name and f.name not in ("Calibri", "Aptos Narrow", "Aptos"):
            st["font_family"] = f.name
    fill = cell.fill
    if fill is not None and getattr(fill, "fill_type", None) == "solid":
        col = _color(fill.fgColor, theme)
        if col:
            st["background"] = col
    al = cell.alignment
    if al is not None:
        if al.horizontal in ("left", "center", "right", "justify"):
            st["h_align"] = al.horizontal
        elif al.horizontal == "centerContinuous":
            st["h_align"] = "center"
        if al.vertical in ("top", "center"):
            st["v_align"] = al.vertical
        if al.wrap_text:
            st["wrap"] = True
    b = cell.border
    if b is not None:
        for side in ("top", "bottom", "left", "right"):
            s = getattr(b, side, None)
            if s is not None and s.style:
                st["border_" + side] = "%s %s" % (_BORDER_KIND.get(s.style, "thin"), _color(s.color, theme) or "#000000")
    return st


_SECTION_LITERAL = re.compile(r'"([^"]*)"|\\(.)|_.|\*.')


def _excel_date(value: Any, fmt: str) -> str:
    if isinstance(value, dt.time):
        value = dt.datetime.combine(dt.date(1900, 1, 1), value)
    if isinstance(value, dt.date) and not isinstance(value, dt.datetime):
        value = dt.datetime(value.year, value.month, value.day)
    f = re.sub(r"\[[^\]]*\]", "", fmt)
    f = _SECTION_LITERAL.sub(lambda m: m.group(1) if m.group(1) is not None else (m.group(2) or ""), f)
    ampm = bool(re.search(r"AM/PM|A/P", f, re.I))
    out = []
    k = 0
    low = f.lower()
    last_h = False
    while k < len(f):
        rest = low[k:]
        m = re.match(r"yyyy|yy|mmmm|mmm|mm|m|dddd|ddd|dd|d|hh|h|ss|s|am/pm|a/p|\.0+", rest)
        if not m:
            out.append(f[k])
            k += 1
            continue
        tok = m.group(0)
        if tok in ("mm", "m") and (last_h or re.match(r"^m{1,2}[^a-z]*s", rest)):
            out.append(value.strftime("%M") if tok == "mm" else str(value.minute))
        elif tok == "yyyy":
            out.append("%04d" % value.year)
        elif tok == "yy":
            out.append("%02d" % (value.year % 100))
        elif tok == "mmmm":
            out.append(value.strftime("%B"))
        elif tok == "mmm":
            out.append(value.strftime("%b"))
        elif tok == "mm":
            out.append("%02d" % value.month)
        elif tok == "m":
            out.append(str(value.month))
        elif tok == "dddd":
            out.append(value.strftime("%A"))
        elif tok == "ddd":
            out.append(value.strftime("%a"))
        elif tok == "dd":
            out.append("%02d" % value.day)
        elif tok == "d":
            out.append(str(value.day))
        elif tok in ("hh", "h"):
            h = value.hour % 12 or 12 if ampm else value.hour
            out.append("%02d" % h if tok == "hh" else str(h))
        elif tok == "ss":
            out.append("%02d" % value.second)
        elif tok == "s":
            out.append(str(value.second))
        elif tok in ("am/pm", "a/p"):
            pm = value.hour >= 12
            out.append(("PM" if pm else "AM") if tok == "am/pm" else ("P" if pm else "A"))
        elif tok.startswith("."):
            out.append(("%.*f" % (len(tok) - 1, value.microsecond / 1e6))[1:])
        last_h = tok in ("hh", "h")
        k += len(tok)
    return "".join(out)


def format_excel(value: Any, fmt: Optional[str]) -> str:
    """A cell value as Excel shows it with number format *fmt* (the common formats)."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    fmt = fmt or "General"
    if isinstance(value, (dt.datetime, dt.date, dt.time)):
        if fmt == "General":
            if isinstance(value, dt.datetime):
                return value.strftime("%Y-%m-%d %H:%M" if (value.hour or value.minute or value.second) else "%Y-%m-%d")
            return value.isoformat()
        try:
            return _excel_date(value, fmt.split(";")[0])
        except (ValueError, AttributeError):
            return str(value)
    if isinstance(value, dt.timedelta):
        return str(value)
    if not isinstance(value, (int, float)):
        text = str(value)
        sections = fmt.split(";")
        if len(sections) >= 4 and "@" in sections[3]:
            return _SECTION_LITERAL.sub(lambda m: m.group(1) or m.group(2) or "", sections[3]).replace("@", text)
        return text
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        return "#NUM!"
    sections = fmt.split(";")
    sec = sections[0]
    neg_section = False
    if value < 0 and len(sections) > 1 and sections[1].strip():
        sec, neg_section = sections[1], True
    elif value == 0 and len(sections) > 2 and sections[2].strip():
        sec = sections[2]
    sec = re.sub(r"\[(?:Red|Black|Blue|Green|White|Yellow|Magenta|Cyan|Color\s*\d+)\]", "", sec, flags=re.I)
    sec = re.sub(r"\[[<>=][^\]]*\]", "", sec)
    sec = re.sub(r"\[\$([^\]-]*)(?:-[^\]]*)?\]", lambda m: '"%s"' % m.group(1), sec)
    if sec.strip().lower() in ("general", "") or "/" in sec:  # fractions: shown as General
        v = float(value)
        if v.is_integer() and abs(v) < 1e15:
            return str(int(v))
        text = "%.10g" % v
        if "e" in text:
            mant, _, exp = text.partition("e")
            text = "%sE%s%02d" % (mant, exp[0], abs(int(exp)))
        return text
    if sec.strip() == "@":
        return str(value)
    # the literal parts before and after the number
    lits: List[str] = []

    def lit(m):
        lits.append(m.group(1) if m.group(1) is not None else (m.group(2) or " "))
        return chr(0xE000 + len(lits) - 1)  # a private-use character: no digit the number pattern could match

    work = _SECTION_LITERAL.sub(lit, sec)
    m = re.search(r"[0#?,.%Ee+\-]*[0#?][0#?,.%Ee+\-]*", work)
    if not m:
        return _restore(work, lits)
    pattern = m.group(0)
    prefix, suffix = work[:m.start()], work[m.end():]
    percent = (work.count("%"))
    v = abs(float(value)) if (neg_section or value < 0) else float(value)
    v *= 100 ** percent
    sign = "-" if value < 0 and not neg_section and round(v, 10) != 0 else ""
    sci = re.search(r"[Ee][+\-]", pattern)
    if sci:
        mant_pat, exp_pat = pattern[:sci.start()], pattern[sci.end():]
        decimals = len(mant_pat.split(".")[1]) if "." in mant_pat else 0
        if v == 0:
            exp = 0
        else:
            exp = int(math.floor(math.log10(abs(v))))
        mant = v / (10 ** exp) if v else 0.0
        if round(mant, decimals) >= 10:
            mant /= 10
            exp += 1
        exp_digits = max(1, exp_pat.count("0"))
        body = "%sE%s%0*d" % (_fixed(mant, decimals), "-" if exp < 0 else "+", exp_digits, abs(exp))
    else:
        core = pattern.replace("%", "")
        thousands = "," in core.split(".")[0] and not core.split(".")[0].endswith(",")
        scale_commas = len(core.split(".")[0]) - len(core.split(".")[0].rstrip(","))
        v /= 1000 ** scale_commas
        int_pat, _, dec_pat = core.partition(".")
        decimals = len(dec_pat.replace(",", ""))
        mandatory = len(dec_pat.rstrip("#?"))
        text = _fixed(v, decimals)
        whole, _, frac = text.partition(".")
        if decimals > mandatory:
            frac = frac.rstrip("0")
            frac = frac + "0" * max(0, mandatory - len(frac))
        min_int = int_pat.replace(",", "").count("0")
        if whole == "0" and min_int == 0:
            whole = ""
        whole = whole.rjust(min_int, "0")
        if thousands and whole:
            whole = "{:,}".format(int(whole))
        body = whole + ("." + frac if frac or (decimals and mandatory) else ("." if dec_pat == "" and "." in core else ""))
        if body.endswith(".") and not core.endswith("."):
            body = body[:-1]
    return sign + _restore(prefix, lits) + body + "%" * percent + _restore(suffix.replace("%", ""), lits)


def _fixed(v: float, decimals: int) -> str:
    """Fixed-point text rounded half away from zero, as Excel rounds (Python rounds half to even)."""
    from decimal import ROUND_HALF_UP, Decimal

    q = Decimal(1).scaleb(-decimals)
    return str(Decimal(repr(float(v))).quantize(q, rounding=ROUND_HALF_UP))


def _restore(text: str, lits: List[str]) -> str:
    return re.sub("[\ue000-\uefff]", lambda m: lits[ord(m.group(0)) - 0xE000], text)


def _col_px(width: Optional[float]) -> int:
    """Excel column width (characters) -> pixels at 96 dpi (Calibri 11)."""
    if not width:
        return 64
    return int(width * 7 + 5)


def _load_xlsx(data: bytes, chart_images: Dict[str, bytes]) -> Book:
    try:
        import openpyxl
        from openpyxl.utils.cell import range_boundaries
    except ImportError:
        raise SheetError("reading .xlsx needs openpyxl") from None
    import warnings

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            wbv = openpyxl.load_workbook(io.BytesIO(data), data_only=True)
            wbf = openpyxl.load_workbook(io.BytesIO(data), data_only=False)
        except Exception as exc:  # openpyxl raises many kinds for damaged files
            raise SheetError("cannot read the Excel workbook: %s" % exc) from None
    theme = _theme_colors(wbv)
    book = Book("xlsx")
    for si, ws in enumerate(wbv.worksheets):
        wf = wbf.worksheets[si]
        sheet = Sheet(ws.title)
        for rng in ws.merged_cells.ranges:
            c1, r1, c2, r2 = rng.bounds
            sheet.merges.append((r1 - 1, c1 - 1, r2 - 1, c2 - 1))
        default_w = ws.sheet_format.defaultColWidth or ((ws.sheet_format.baseColWidth or 8) + 0.71)
        for letter, dim in ws.column_dimensions.items():
            if dim.width or dim.hidden:
                lo, hi = (dim.min or 0), (dim.max or 0)
                if not lo:
                    try:
                        lo = hi = range_boundaries(letter + "1")[0]
                    except ValueError:
                        continue
                px = 0 if dim.hidden else _col_px(dim.width or default_w)
                for c in range(lo, min(hi, lo + 200) + 1):
                    sheet.col_widths[c - 1] = px
        for c in range(MAX_COLS):
            sheet.col_widths.setdefault(c, _col_px(default_w))
        for r, dim in ws.row_dimensions.items():
            if dim.hidden:
                sheet.row_heights[r - 1] = 0
            elif dim.ht:
                sheet.row_heights[r - 1] = int(round(float(dim.ht) * 96 / 72))
        try:
            pa = ws.print_area
        except Exception:
            pa = None
        if pa:
            first = str(pa).split(",")[0]
            _, ref = split_sheet(first)
            try:
                sheet.print_area = parse_region(ref.replace("$", ""))
            except SheetError:
                pass
        for row in ws.iter_rows():
            for cell in row:
                r, c = cell.row - 1, cell.column - 1
                value = cell.value
                formula = wf.cell(row=cell.row, column=cell.column).value
                is_formula = isinstance(formula, str) and formula.startswith("=") or \
                    type(formula).__name__ in ("ArrayFormula", "DataTableFormula")
                if is_formula and value is None:
                    sheet.uncalculated += 1
                st = _xlsx_style(cell, theme) if cell.has_style else {}
                if value is None and not st:
                    continue
                error = isinstance(value, str) and value.startswith("#") and value.rstrip("!?/0A").upper() in (
                    "#DIV", "#N", "#NAME", "#NULL", "#NUM", "#REF", "#VALUE", "#SPILL", "#CALC") or \
                    (isinstance(value, str) and value in ("#DIV/0!", "#N/A", "#NAME?", "#NULL!", "#NUM!", "#REF!",
                                                          "#VALUE!", "#SPILL!", "#CALC!"))
                text = format_excel(value, cell.number_format) if value is not None else ""
                num = isinstance(value, (int, float)) and not isinstance(value, bool)
                sheet.cells[(r, c)] = Cell(text, value, st, number=num or isinstance(value, (dt.date, dt.time)),
                                           error=error)
        for k, ch in enumerate(getattr(ws, "_charts", []) or [], start=1):
            try:
                fr = ch.anchor._from
                anchor = (int(fr.row), int(fr.col))
            except AttributeError:
                anchor = (0, 0)
            png = chart_images.get("%d-%d" % (si + 1, k))
            w, h = int((ch.width or 15) * 96 / 2.54), int((ch.height or 7.5) * 96 / 2.54)
            if png:
                pw, ph = _png_size(png)
                if pw and ph:
                    w, h = pw, ph
            sheet.charts.append(Chart(str(k), _chart_title(ch) or "Chart %d" % k, anchor, png, w, h))
        book.sheets.append(sheet)
    _xlsx_names(wbv, book)
    if book.uncalculated:
        book.warnings.append("%d formula cell(s) have no cached value (the workbook was saved without "
                             "calculating): open it in Excel and save it" % book.uncalculated)
    return book


def _xlsx_names(wb, book: Book) -> None:
    """Named ranges (workbook and sheet scope) and Excel tables into ``book.names``.

    Only names that point at one rectangular range are kept (not formulas,
    constants or ranges spread over several areas).
    """
    def add(key: str, dests) -> None:
        dests = list(dests)
        if len(dests) != 1:
            return
        sheet_name, ref = dests[0]
        ref = str(ref).replace("$", "")
        if _is_region(ref) and key.lower() not in book.names:
            book.names[key.lower()] = (sheet_name, ref)
            book.name_list.append(key.split("!")[-1])

    try:
        for name, dn in dict(wb.defined_names).items():
            if not name.startswith("_xlnm."):  # print areas, filters ...
                try:
                    add(name, dn.destinations)
                except Exception:  # a formula or a constant
                    pass
        for ws in wb.worksheets:
            for name, dn in dict(getattr(ws, "defined_names", {}) or {}).items():
                if name.startswith("_xlnm."):
                    continue
                try:
                    add(ws.title + "!" + name, [(sheet or ws.title, ref) for sheet, ref in dn.destinations])
                except Exception:
                    pass
            for name, table in dict(getattr(ws, "tables", {}) or {}).items():
                ref = getattr(table, "ref", table)
                add(name, [(ws.title, ref)])
    except Exception as exc:  # never fail a whole workbook over its names
        book.warnings.append("the named ranges could not be read: %s" % exc)


def _chart_title(ch) -> str:
    try:
        t = ch.title
        if t is None:
            return ""
        if isinstance(t, str):
            return t
        rich = t.tx.rich
        return "".join(r.t for p in rich.p for r in (p.r or []) if getattr(r, "t", None))
    except AttributeError:
        return ""


def xlsx_has_charts(data: bytes) -> bool:
    import zipfile

    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            return any(n.startswith("xl/charts/chart") for n in zf.namelist())
    except zipfile.BadZipFile:
        return False


# ----------------------------------------------------------------------- values for code

def values(book: Book) -> Dict[str, Any]:
    """Cached values per sheet for the kernel: {sheet: {"A1": value}} (JSON-able)."""
    out: Dict[str, Any] = {}
    for s in book.sheets:
        cells = {}
        for (r, c), cell in s.cells.items():
            v = cell.value
            if v is None and not cell.text:
                continue
            if isinstance(v, (dt.datetime, dt.date, dt.time)):
                v = v.isoformat()
            elif not isinstance(v, (int, float, str, bool)) or (isinstance(v, float) and not math.isfinite(v)):
                v = cell.text
            cells[cell_name(r, c)] = v
        out[s.name] = cells
    return out


# ----------------------------------------------------------------------- HTML render

_ALIGN = {"left": "left", "center": "center", "right": "right", "justify": "justify"}


def cell_css(cell: Optional[Cell]) -> str:
    if cell is None:
        return ""
    st = cell.style
    parts = []
    if st.get("bold"):
        parts.append("font-weight:bold")
    if st.get("italic"):
        parts.append("font-style:italic")
    deco = [d for d, k in (("underline", "underline"), ("line-through", "strike")) if st.get(k)]
    if deco:
        parts.append("text-decoration:" + " ".join(deco))
    if st.get("color"):
        parts.append("color:%s" % st["color"])
    if st.get("background"):
        parts.append("background:%s" % st["background"])
    if st.get("font_size"):
        parts.append("font-size:%gpt" % float(st["font_size"]))
    if st.get("font_family"):
        parts.append("font-family:'%s'" % str(st["font_family"]).replace("'", ""))
    align = st.get("h_align")
    if align in _ALIGN:
        parts.append("text-align:" + _ALIGN[align])
    elif cell.number:
        parts.append("text-align:right")
    elif cell.error:
        parts.append("text-align:center")
    if st.get("v_align"):
        parts.append("vertical-align:%s" % {"center": "middle"}.get(st["v_align"], st["v_align"]))
    if st.get("wrap"):
        parts.append("white-space:pre-wrap")
    for side in ("top", "bottom", "left", "right"):
        spec = st.get("border_" + side)
        if spec:
            kind, _, color = str(spec).partition(" ")
            width = {"medium": 2, "thick": 3, "double": 3}.get(kind, 1)
            line = {"dashed": "dashed", "dotted": "dotted", "double": "double"}.get(kind, "solid")
            parts.append("border-%s:%dpx %s %s" % (side, width, line, color or "#000"))
    return ";".join(parts)


def _spans(sheet: Sheet) -> Tuple[Dict[Tuple[int, int], Tuple[int, int]], set]:
    spans, covered = {}, set()
    for m in sheet.merges:
        spans[(m[0], m[1])] = (m[2] - m[0] + 1, m[3] - m[1] + 1)
        for r in range(m[0], m[2] + 1):
            for c in range(m[1], m[3] + 1):
                if (r, c) != (m[0], m[1]):
                    covered.add((r, c))
    return spans, covered


def missing_chart_reason(book: Book) -> str:
    if book.ext == "pysheet":
        return "the chart was not calculated; open the workbook in PySheet, recalculate and save"
    return "Excel draws Excel charts, and it is not installed or could not export the chart"


def render_html(book: Book, address: Optional[str] = None, chart: Optional[str] = None) -> Dict[str, Any]:
    """The editor's view of a sheet figure: {html, warnings, scroll: [row, col] of the range}.

    The whole sheet (up to MAX_ROWS x MAX_COLS) is drawn with row and column
    headers; the figure's range is outlined and the rest dimmed.
    """
    esc = html.escape
    warnings = list(book.warnings)
    sheet, region = resolve(book, address)
    if chart:
        ch = sheet.chart(chart)
        if ch is None:
            raise SheetError("no chart %r on sheet %s" % (chart, sheet.name))
        if ch.png:
            src = "data:image/png;base64," + base64.b64encode(ch.png).decode("ascii")
            body = "<img class='pr-sheet-chart' src='%s' style='width:%dpx' alt='%s'>" % (src, ch.width, esc(ch.title, True))
        else:
            why = missing_chart_reason(book)
            body = "<div class='pr-placeholder'>Chart “%s” (no picture: %s)</div>" % (esc(ch.title or ch.key), esc(why))
            warnings.append("chart %r has no picture: %s" % (ch.title or ch.key, why))
        return {"html": body, "warnings": warnings, "scroll": None, "sheet": sheet.name}
    rows, cols = sheet.extent()
    if region:
        rows, cols = max(rows, region[2] + 1), max(cols, region[3] + 1)
    cut = rows > MAX_ROWS or cols > MAX_COLS
    rows, cols = min(rows, MAX_ROWS), min(cols, MAX_COLS)
    if cut:
        warnings.append("the sheet is large: the editor shows the first %d rows and %d columns" % (rows, cols))
    if not rows or not cols:
        return {"html": "<div class='pr-placeholder'>Sheet %s is empty</div>" % esc(sheet.name), "warnings": warnings,
                "scroll": None, "sheet": sheet.name}
    spans, covered = _spans(sheet)
    out = ["<table class='pr-sheet-grid'><colgroup><col style='width:34px'>"]
    out.extend("<col style='width:%dpx'>" % sheet.col_px(c) for c in range(cols))
    out.append("</colgroup><tr class='pr-sheet-cols'><th></th>")
    out.extend("<th>%s</th>" % col_letters(c) for c in range(cols))
    out.append("</tr>")
    accent = "#1a73e8"
    for r in range(rows):
        h = sheet.row_px(r)
        out.append("<tr style='height:%dpx%s'><th>%d</th>" % (h, ";display:none" if h == 0 else "", r + 1))
        for c in range(cols):
            if (r, c) in covered:
                continue
            cell = sheet.cells.get((r, c))
            span = spans.get((r, c), (1, 1))
            attrs = []
            if span[0] > 1:
                attrs.append("rowspan='%d'" % span[0])
            if span[1] > 1:
                attrs.append("colspan='%d'" % span[1])
            css = cell_css(cell)
            r2, c2 = r + span[0] - 1, c + span[1] - 1
            inside = region is not None and region[0] <= r and r2 <= region[2] and region[1] <= c and c2 <= region[3]
            if region is not None and not inside:
                attrs.append("class='pr-out'")
            elif region is not None:
                shadow = []
                if r == region[0]:
                    shadow.append("inset 0 2px 0 %s" % accent)
                if r2 == region[2]:
                    shadow.append("inset 0 -2px 0 %s" % accent)
                if c == region[1]:
                    shadow.append("inset 2px 0 0 %s" % accent)
                if c2 == region[3]:
                    shadow.append("inset -2px 0 0 %s" % accent)
                if shadow:
                    css = (css + ";" if css else "") + "box-shadow:" + ",".join(shadow)
                if (r, c) == (region[0], region[1]):
                    attrs.append("data-anchor='1'")
            if css:
                attrs.append("style=\"%s\"" % esc(css, True))
            content = ""
            if cell is not None:
                if cell.image:
                    content = "<img src='data:image/png;base64,%s'>" % base64.b64encode(cell.image).decode()
                else:
                    content = esc(cell.text)
                if cell.error:
                    attrs.append("title='%s'" % esc(cell.text, True))
            out.append("<td%s>%s</td>" % ((" " + " ".join(attrs)) if attrs else "", content))
        out.append("</tr>")
    out.append("</table>")
    charts = [ch for ch in sheet.charts]
    if charts:
        out.append("<div class='pr-sheet-charts'>")
        for ch in charts:
            label = "%s (at %s)" % (ch.title or "Chart", cell_name(*ch.anchor))
            if ch.png:
                out.append("<figure><img src='data:image/png;base64,%s' style='width:%dpx'><figcaption>%s</figcaption></figure>"
                           % (base64.b64encode(ch.png).decode(), min(ch.width, 360), esc(label)))
            else:
                out.append("<figure><div class='pr-placeholder'>%s: no picture</div></figure>" % esc(label))
        out.append("</div>")
    return {"html": "".join(out), "warnings": warnings, "sheet": sheet.name,
            "scroll": [region[0], region[1]] if region else None}


# ----------------------------------------------------------------------- range table (export)

def range_table(sheet: Sheet, region: Region) -> Dict[str, Any]:
    """The cells of a region for a Word table: {rows: [[Cell|None]], merges: [(r1,c1,r2,c2)] relative,
    widths: [px], heights: [px]}.  Hidden rows and columns are left out."""
    r1, c1, r2, c2 = region
    rows_ix = [r for r in range(r1, r2 + 1) if sheet.row_px(r) > 0]
    cols_ix = [c for c in range(c1, c2 + 1) if sheet.col_px(c) > 0]
    rpos = {r: k for k, r in enumerate(rows_ix)}
    cpos = {c: k for k, c in enumerate(cols_ix)}
    merges = []
    for m in sheet.merges:
        a, b, c, d = max(m[0], r1), max(m[1], c1), min(m[2], r2), min(m[3], c2)
        if a > c or b > d:
            continue
        ra = [rpos[r] for r in range(a, c + 1) if r in rpos]
        ca = [cpos[x] for x in range(b, d + 1) if x in cpos]
        if ra and ca and (len(ra) > 1 or len(ca) > 1):
            merges.append((ra[0], ca[0], ra[-1], ca[-1]))
    return {"rows": [[sheet.cells.get((r, c)) for c in cols_ix] for r in rows_ix], "merges": merges,
            "widths": [sheet.col_px(c) for c in cols_ix], "heights": [sheet.row_px(r) for r in rows_ix]}


# ----------------------------------------------------------------------- PNG render (export as=image)

def render_png(sheet: Sheet, region: Region, scale: float = 300 / 96) -> bytes:
    """A region drawn as a picture (at *scale* x 96 dpi), as Excel prints it: no grid, cell borders."""
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QRectF, Qt
    from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen

    from .pictures import _app

    _app()
    tbl = range_table(sheet, region)
    widths, heights = tbl["widths"], tbl["heights"]
    xs = [0]
    for w in widths:
        xs.append(xs[-1] + w)
    ys = [0]
    for h in heights:
        ys.append(ys[-1] + h)
    W, H = max(1, xs[-1]), max(1, ys[-1])
    img = QImage(int(W * scale) + 2, int(H * scale) + 2, QImage.Format_ARGB32)
    img.setDotsPerMeterX(int(96 * scale / 0.0254))
    img.setDotsPerMeterY(int(96 * scale / 0.0254))
    img.fill(QColor("white"))
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing, False)
    p.setRenderHint(QPainter.TextAntialiasing, True)
    p.scale(scale, scale)
    p.translate(0.5 / scale, 0.5 / scale)
    span = {}
    covered = set()
    for m in tbl["merges"]:
        span[(m[0], m[1])] = m
        for r in range(m[0], m[2] + 1):
            for c in range(m[1], m[3] + 1):
                if (r, c) != (m[0], m[1]):
                    covered.add((r, c))
    pending_borders = []
    for ri, row in enumerate(tbl["rows"]):
        for ci, cell in enumerate(row):
            if (ri, ci) in covered:
                continue
            m = span.get((ri, ci), (ri, ci, ri, ci))
            rect = QRectF(xs[m[1]], ys[m[0]], xs[m[3] + 1] - xs[m[1]], ys[m[2] + 1] - ys[m[0]])
            st = cell.style if cell else {}
            if st.get("background"):
                p.fillRect(rect, QColor(st["background"]))
            if cell is not None and cell.text and not cell.image:
                f = QFont(st.get("font_family") or "Calibri")
                f.setPixelSize(max(1, round(float(st.get("font_size") or 11) * 96 / 72)))  # logical px (painter is scaled)
                f.setBold(bool(st.get("bold")))
                f.setItalic(bool(st.get("italic")))
                f.setUnderline(bool(st.get("underline")))
                f.setStrikeOut(bool(st.get("strike")))
                p.setFont(f)
                p.setPen(QColor(st.get("color") or ("#c00000" if cell.error else "#000000")))
                ha = st.get("h_align") or ("right" if cell.number else "center" if cell.error else "left")
                flags = {"left": Qt.AlignLeft, "center": Qt.AlignHCenter, "right": Qt.AlignRight,
                         "justify": Qt.AlignJustify}.get(ha, Qt.AlignLeft)
                flags |= {"top": Qt.AlignTop, "center": Qt.AlignVCenter}.get(st.get("v_align"), Qt.AlignBottom)
                if st.get("wrap"):
                    flags |= Qt.TextWordWrap
                p.drawText(rect.adjusted(3, 1, -3, -1), int(flags), cell.text)
            elif cell is not None and cell.image:
                pic = QImage.fromData(cell.image)
                if not pic.isNull():
                    target = QRectF(rect.x(), rect.y(), min(rect.width(), pic.width()), min(rect.height(), pic.height()))
                    p.drawImage(target, pic)
            for side in ("top", "bottom", "left", "right"):
                spec = st.get("border_" + side)
                if spec:
                    pending_borders.append((rect, side, spec))
    for rect, side, spec in pending_borders:
        kind, _, color = str(spec).partition(" ")
        pen = QPen(QColor(color or "#000000"))
        pen.setWidthF({"medium": 2.0, "thick": 3.0, "double": 2.5}.get(kind, 1.0))
        pen.setStyle({"dashed": Qt.DashLine, "dotted": Qt.DotLine}.get(kind, Qt.SolidLine))
        p.setPen(pen)
        line = {"top": (rect.topLeft(), rect.topRight()), "bottom": (rect.bottomLeft(), rect.bottomRight()),
                "left": (rect.topLeft(), rect.bottomLeft()), "right": (rect.topRight(), rect.bottomRight())}[side]
        p.drawLine(*line)
    p.end()
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "PNG")
    buf.close()
    return bytes(ba)


# ----------------------------------------------------------------------- figure helpers

def figure_spec(attrs: Dict[str, Any]) -> Tuple[str, Optional[str], Optional[str]]:
    """(workbook id, range, chart) of a sheetFigure's attributes."""
    src = str(attrs.get("src") or "")
    wid = src[len("workbook:"):] if src.startswith("workbook:") else src
    return wid, attrs.get("range"), (attrs.get("extra") or {}).get("chart")


def describe(book: Book) -> List[Dict[str, Any]]:
    """Sheets for the insert dialog: [{name, used, print_area, charts: [{key, title}]}]."""
    out = []
    for s in book.sheets:
        used = s.used_region()
        out.append({"name": s.name, "used": region_name(used) if used else "",
                    "print_area": region_name(s.print_area) if s.print_area else "",
                    "charts": [{"key": ch.key, "title": ch.title or "Chart " + ch.key} for ch in s.charts]})
    return out
