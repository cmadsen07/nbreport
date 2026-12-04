"""CSV / delimited text reading with type conversion.

Standard library only (shared by the application's import wizard and the
kernel's ``import_csv`` / ``read_table`` API).

Options (all optional)::

    encoding      None = detect (BOM, UTF-8, cp1252, latin-1)
    delimiter     None = sniff among , ; TAB | space
    quotechar     '"'
    decimal       "." or ","   (None = guess from the data)
    thousands     "" (none), ".", ",", " ", "'"
    skip_rows     lines to skip before the data (e.g. instrument headers)
    header        True / False / None = detect (header row stays text)
    max_rows      limit the number of rows read
    column_types  {column index: "auto" | "text" | "number" | "date" | "skip"}
    date_format   None = ISO 8601 only, or a strftime format ("%d.%m.%Y")
    strip         strip whitespace around fields (default True)
"""

from __future__ import annotations

import codecs
import csv
import datetime as dt
import io
import re
from typing import Any, Dict, List, Optional, Tuple

DELIMITERS = [",", ";", "\t", "|", " "]
COLUMN_TYPES = ("auto", "text", "number", "date", "skip")
MAX_FILE_BYTES = 512 * 1024 * 1024

_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_ISO_DT = re.compile(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2}(\.\d+)?)?$")


class CsvError(ValueError):
    pass


def decode_bytes(data: bytes, encoding: Optional[str] = None) -> Tuple[str, str]:
    """Return (text, encoding used)."""
    if encoding:
        try:
            return data.decode(encoding), encoding
        except (LookupError, UnicodeDecodeError) as exc:
            raise CsvError("cannot decode the file as %s: %s" % (encoding, exc)) from None
    if data.startswith(codecs.BOM_UTF8):
        return data[len(codecs.BOM_UTF8):].decode("utf-8", "replace"), "utf-8-sig"
    if data.startswith(codecs.BOM_UTF16_LE) or data.startswith(codecs.BOM_UTF16_BE):
        return data.decode("utf-16"), "utf-16"
    for enc in ("utf-8", "cp1252"):
        try:
            return data.decode(enc), enc
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1"), "latin-1"


def read_file(path: str, encoding: Optional[str] = None) -> Tuple[str, str]:
    with open(path, "rb") as fh:
        data = fh.read(MAX_FILE_BYTES + 1)
    if len(data) > MAX_FILE_BYTES:
        raise CsvError("file larger than %d MB" % (MAX_FILE_BYTES // (1024 * 1024)))
    return decode_bytes(data, encoding)


def _lines(text: str, skip_rows: int) -> List[str]:
    lines = text.splitlines(True)
    return lines[skip_rows:] if skip_rows else lines


def sniff_delimiter(sample: str) -> str:
    lines = [l for l in sample.splitlines()[:50] if l.strip()]
    if not lines:
        return ","
    try:
        dialect = csv.Sniffer().sniff("\n".join(lines[:20]), delimiters="".join(DELIMITERS))
        if dialect.delimiter in DELIMITERS:
            # Sniffer likes spaces too much; prefer a "real" delimiter if consistent
            if dialect.delimiter != " ":
                return dialect.delimiter
    except csv.Error:
        pass
    best, best_score = ",", -1.0
    for d in DELIMITERS:
        counts = [l.count(d) for l in lines]
        if not counts or max(counts) == 0:
            continue
        mean = sum(counts) / len(counts)
        consistent = sum(1 for c in counts if c == counts[0]) / len(counts)
        score = consistent * 10 + min(mean, 50) / 50 - (2 if d == " " else 0)
        if score > best_score:
            best, best_score = d, score
    return best


def read_rows(text: str, options: Optional[Dict[str, Any]] = None) -> List[List[str]]:
    opts = dict(options or {})
    lines = _lines(text, int(opts.get("skip_rows") or 0))
    body = "".join(lines)
    delimiter = opts.get("delimiter") or sniff_delimiter(body[:65536])
    if len(delimiter) != 1:
        raise CsvError("the delimiter must be a single character")
    quotechar = opts.get("quotechar", '"') or None
    max_rows = opts.get("max_rows")
    reader = csv.reader(io.StringIO(body), delimiter=delimiter, quotechar=quotechar,
                        skipinitialspace=delimiter != " ", strict=False)
    rows = []
    strip = opts.get("strip", True)
    try:
        for row in reader:
            if delimiter == " ":
                row = [f for f in row if f != ""]
            if strip:
                row = [f.strip() for f in row]
            rows.append(row)
            if max_rows is not None and len(rows) >= max_rows:
                break
    except csv.Error as exc:
        raise CsvError("line %d: %s" % (reader.line_num, exc)) from None
    while rows and not any(rows[-1]):
        rows.pop()
    return rows


# ---------------------------------------------------------------- conversion
def _number(text: str, decimal: str, thousands: str) -> Optional[float]:
    s = text.strip().replace(" ", " ")
    if not s:
        return None
    if thousands:
        s = s.replace(thousands, "")
    if decimal == ",":
        if "." in s and not thousands:
            return None  # "1.5" in a decimal-comma file is not a number
        s = s.replace(",", ".")
    elif "," in s:
        return None
    low = s.lower()
    if low in ("nan", "inf", "+inf", "-inf", "infinity", "-infinity"):
        return float(low.replace("infinity", "inf"))
    if not re.match(r"^[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?$", s):
        return None
    if re.match(r"^[+-]?\d+$", s):
        try:
            return int(s)
        except ValueError:
            return None
    return float(s)


def _date(text: str, date_format: Optional[str]) -> Any:
    s = text.strip()
    if date_format:
        try:
            value = dt.datetime.strptime(s, date_format)
        except ValueError:
            return None
        if not any(code in date_format for code in ("%H", "%I", "%M", "%S")):
            return value.date()
        return value
    if _ISO_DATE.match(s):
        try:
            return dt.date.fromisoformat(s)
        except ValueError:
            return None
    if _ISO_DT.match(s):
        try:
            return dt.datetime.fromisoformat(s.replace(" ", "T"))
        except ValueError:
            return None
    return None


def convert_value(text: str, col_type: str = "auto", decimal: str = ".", thousands: str = "",
                  date_format: Optional[str] = None) -> Any:
    if col_type == "text":
        return text if text != "" else None
    if text == "":
        return None
    if col_type == "number":
        v = _number(text, decimal, thousands)
        return v if v is not None else text
    if col_type == "date":
        v = _date(text, date_format)
        return v if v is not None else text
    v = _number(text, decimal, thousands)
    if v is not None:
        return v
    low = text.lower()
    if low in ("true", "false"):
        return low == "true"
    d = _date(text, date_format)
    if d is not None:
        return d
    return text


def guess_decimal(rows: List[List[str]], delimiter: str) -> str:
    comma = dot = 0
    for row in rows[:200]:
        for f in row:
            if re.match(r"^[+-]?\d+,\d+$", f):
                comma += 1
            elif re.match(r"^[+-]?\d+\.\d+$", f):
                dot += 1
    if comma > dot and delimiter != ",":
        return ","
    return "."


def detect_header(rows: List[List[str]], decimal: str = ".") -> bool:
    if len(rows) < 2:
        return False
    first, second = rows[0], rows[1]
    if not first or not any(first):
        return False
    first_numeric = sum(1 for f in first if _number(f, decimal, "") is not None)
    second_numeric = sum(1 for f in second if _number(f, decimal, "") is not None)
    return first_numeric == 0 and second_numeric > 0


def sniff(text: str, options: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Suggested options (delimiter, decimal, header) for *text*."""
    opts = dict(options or {})
    body = "".join(_lines(text, int(opts.get("skip_rows") or 0)))
    delimiter = opts.get("delimiter") or sniff_delimiter(body[:65536])
    rows = read_rows(text, dict(opts, delimiter=delimiter, max_rows=200))
    decimal = opts.get("decimal") or guess_decimal(rows, delimiter)
    header = opts.get("header")
    if header is None:
        header = detect_header(rows, decimal)
    return {"delimiter": delimiter, "decimal": decimal, "header": header}


def convert_rows(rows: List[List[str]], options: Optional[Dict[str, Any]] = None) -> List[List[Any]]:
    """Typed grid.  Columns typed 'skip' are removed; a header row stays text."""
    opts = dict(options or {})
    decimal = opts.get("decimal") or "."
    thousands = opts.get("thousands") or ""
    date_format = opts.get("date_format") or None
    types: Dict[int, str] = {int(k): v for k, v in (opts.get("column_types") or {}).items()}
    for v in types.values():
        if v not in COLUMN_TYPES:
            raise CsvError("unknown column type %r" % v)
    header = bool(opts.get("header"))
    width = max((len(r) for r in rows), default=0)
    keep = [c for c in range(width) if types.get(c, "auto") != "skip"]
    out = []
    for i, row in enumerate(rows):
        values = []
        for c in keep:
            text = row[c] if c < len(row) else ""
            if header and i == 0:
                values.append(text if text != "" else None)
            else:
                values.append(convert_value(text, types.get(c, "auto"), decimal, thousands, date_format))
        out.append(values)
    return out


def load_table(path: str, options: Optional[Dict[str, Any]] = None) -> Tuple[List[List[Any]], Dict[str, Any]]:
    """Read and convert a delimited file; returns (rows, effective options)."""
    opts = dict(options or {})
    text, encoding = read_file(path, opts.get("encoding"))
    suggested = sniff(text, opts)
    eff = dict(opts)
    eff.update({k: v for k, v in suggested.items() if opts.get(k) is None})
    eff["encoding"] = encoding
    rows = read_rows(text, eff)
    return convert_rows(rows, eff), eff

