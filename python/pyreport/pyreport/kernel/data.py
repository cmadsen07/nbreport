"""Data for code in documents: embedded files, Touchstone, tables, the verdict.

Runs in the user's Python (standard library only; NumPy and Pandas are used
when installed).  The application sends a *context* before code runs: the
data files (written to a private folder), the document's tables and the
overall measurement verdict.
"""

from __future__ import annotations

import math
import os
import re
from typing import Any, Dict, List, Optional

_NUM = re.compile(r"^\s*([-+−]?[\d.,\s '_]*\d(?:[eE][-+]?\d+)?)")


def parse_number(text: Any) -> Optional[float]:
    """"19.6 dB" -> 19.6, "1,5" -> 1.5, "1,234.5" -> 1234.5, "-3e-3 V" -> -0.003; None if not a number."""
    if isinstance(text, (int, float)) and not isinstance(text, bool):
        return float(text)
    s = str(text or "").strip()
    if not s:
        return None
    m = _NUM.match(s)
    if not m or not re.search(r"\d", m.group(1)):
        return None
    num = m.group(1).replace("−", "-").replace(" ", "").replace(" ", "").replace("'", "").replace("_", "")
    mantissa, e, exp = re.split(r"([eE])", num, maxsplit=1) if re.search(r"[eE]", num) else [num, "", ""]
    if "," in mantissa and "." in mantissa:  # the last one is the decimal mark: 1,234.5 / 1.234,5
        thousands = "," if mantissa.rfind(".") > mantissa.rfind(",") else "."
        mantissa = mantissa.replace(thousands, "").replace(",", ".")
    elif mantissa.count(",") > 1:            # 1,000,000
        mantissa = mantissa.replace(",", "")
    elif mantissa.count(".") > 1:            # 1.000.000
        mantissa = mantissa.replace(".", "")
    else:                                    # a single comma is a decimal comma: 1,5
        mantissa = mantissa.replace(",", ".")
    try:
        return float(mantissa + e + exp)
    except ValueError:
        return None


class DataError(LookupError):
    pass


# ----------------------------------------------------------------------- Touchstone

_UNITS = {"hz": 1.0, "khz": 1e3, "mhz": 1e6, "ghz": 1e9}


class Touchstone:
    """S-parameters from a Touchstone (v1) file.

    ``f`` frequencies in Hz, ``s`` complex array [points, ports, ports]
    (NumPy arrays when NumPy is installed, else lists), ``z0`` reference
    impedance, ``nports``.  ``network`` gives a scikit-rf Network when
    scikit-rf is installed.
    """

    def __init__(self, path: str, f, s, z0: float, nports: int):
        self.path = path
        self.f = f
        self.s = s
        self.z0 = z0
        self.nports = nports

    def __repr__(self) -> str:
        return "<Touchstone %s: %d ports, %d points>" % (os.path.basename(self.path), self.nports, len(self.f))

    @property
    def network(self):
        try:
            import skrf
        except ImportError:
            raise ImportError("scikit-rf is not installed in this Python (pip install scikit-rf)") from None
        return skrf.Network(self.path)


def read_touchstone(path: str) -> Touchstone:
    m = re.search(r"\.s(\d+)p$", path, re.I)
    if not m:
        raise DataError("%s is not a Touchstone file (.s1p, .s2p, ...)" % os.path.basename(path))
    n = int(m.group(1))
    unit, fmt, z0 = 1e9, "MA", 50.0
    numbers: List[float] = []
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.split("!", 1)[0].strip()
            if not line:
                continue
            if line.startswith("#"):
                parts = line[1:].upper().split()
                for k, p in enumerate(parts):
                    if p.lower() in _UNITS:
                        unit = _UNITS[p.lower()]
                    elif p in ("MA", "DB", "RI"):
                        fmt = p
                    elif p == "R" and k + 1 < len(parts):
                        z0 = float(parts[k + 1])
                    elif p in ("Y", "Z", "H", "G"):
                        raise DataError("only S-parameter Touchstone files are supported")
                continue
            if line.startswith("["):
                raise DataError("Touchstone version 2 files are not supported yet; use .network (scikit-rf)")
            numbers.extend(float(x) for x in line.split())
    per = 1 + 2 * n * n
    if not numbers or len(numbers) % per:
        raise DataError("%s: the number of values does not match a %d-port file" % (os.path.basename(path), n))
    f, s = [], []
    for k in range(0, len(numbers), per):
        f.append(numbers[k] * unit)
        vals = numbers[k + 1:k + per]
        mat = [[0j] * n for _ in range(n)]
        for idx in range(n * n):
            a, b = vals[2 * idx], vals[2 * idx + 1]
            if fmt == "RI":
                c = complex(a, b)
            else:
                mag = 10 ** (a / 20) if fmt == "DB" else a
                c = complex(mag * math.cos(math.radians(b)), mag * math.sin(math.radians(b)))
            # 2-port files list S11 S21 S12 S22 (column-major); others row by row
            i, j = (idx % n, idx // n) if n == 2 else (idx // n, idx % n)
            mat[i][j] = c
        s.append(mat)
    try:
        import numpy as np

        return Touchstone(path, np.array(f), np.array(s, dtype=complex), z0, n)
    except ImportError:
        return Touchstone(path, f, s, z0, n)


# ----------------------------------------------------------------------- workbooks

_CELL = re.compile(r"^\$?([A-Za-z]{1,3})\$?(\d{1,7})$")


def _cell_rc(text: str):
    m = _CELL.match(text.strip())
    if not m:
        raise DataError("%r is not a cell address (like B4)" % text)
    col = 0
    for ch in m.group(1).upper():
        col = col * 26 + ord(ch) - 64
    return int(m.group(2)) - 1, col - 1


def _cell_name(r: int, c: int) -> str:
    s, c = "", c + 1
    while c:
        c, rem = divmod(c - 1, 26)
        s = chr(65 + rem) + s
    return "%s%d" % (s, r + 1)


def _split(ref: str):
    ref = ref.strip()
    if ref.startswith("'"):  # 'My sheet'!A1, a quote inside the name doubled
        m = re.match(r"^'((?:[^']|'')*)'!(.*)$", ref)
        if not m:
            raise DataError("%r: expected 'Sheet name'!A1" % ref)
        return m.group(1).replace("''", "'"), m.group(2)
    if "!" in ref:
        name, _, rest = ref.rpartition("!")
        return name, rest
    return None, ref


class Workbook:
    """Cached values of a workbook embedded as a sheet figure (PyReport never recalculates).

    ``wb["B4"]`` (the figure's sheet), ``wb["Results!B4"]``, ``wb.range("A1:C5")``
    (a DataFrame with *header*, else a list of rows), ``wb.table()`` (the
    figure's range with its first row as the header), ``wb.sheets``.
    """

    def __init__(self, name: str, info: Dict[str, Any]):
        self.name = name
        self.file = info.get("name") or name
        self.default_sheet = info.get("sheet")
        self.figure_range = info.get("range") or ""
        with open(info["path"], "r", encoding="utf-8") as fh:
            import json

            self._values: Dict[str, Dict[str, Any]] = json.load(fh) or {}

    def __repr__(self) -> str:
        return "<Workbook %s: sheets %s>" % (self.file, ", ".join(self.sheets))

    @property
    def sheets(self) -> List[str]:
        return list(self._values)

    def _sheet(self, name: Optional[str]) -> Dict[str, Any]:
        name = name or self.default_sheet or (self.sheets[0] if self.sheets else None)
        if name in self._values:
            return self._values[name]
        low = str(name).lower()
        for k, v in self._values.items():
            if k.lower() == low:
                return v
        raise DataError("no sheet %r in %s (sheets: %s)" % (name, self.file, ", ".join(self.sheets)))

    def __getitem__(self, ref: str) -> Any:
        sheet, cell = _split(ref)
        if ":" in cell:
            return self.range(ref)
        r, c = _cell_rc(cell)
        return self._sheet(sheet).get(_cell_name(r, c))

    def range(self, ref: str, header: bool = False, numbers: bool = True):
        """The values of a range: a DataFrame when Pandas is installed (*header*: first row = column names)."""
        sheet, cells = _split(ref)
        a, _, b = cells.partition(":")
        r1, c1 = _cell_rc(a)
        r2, c2 = _cell_rc(b) if b else (r1, c1)
        r1, r2, c1, c2 = min(r1, r2), max(r1, r2), min(c1, c2), max(c1, c2)
        values = self._sheet(sheet)
        rows = [[values.get(_cell_name(r, c)) for c in range(c1, c2 + 1)] for r in range(r1, r2 + 1)]
        if numbers:
            rows = [[parse_number(v) if isinstance(v, str) and parse_number(v) is not None
                     and re.fullmatch(r"[-+−]?[\d.,\s]+(?:[eE][-+]?\d+)?", v.strip()) else v for v in row] for row in rows]
        head = None
        if header and rows:
            head = [str(h) if h is not None else "column %d" % (k + 1) for k, h in enumerate(rows[0])]
            rows = rows[1:]
        try:
            import pandas as pd
        except ImportError:
            return ([head] if head else []) + rows
        return pd.DataFrame(rows, columns=head)

    def table(self, header: bool = True):
        """The figure's own range (as shown in the document)."""
        if not self.figure_range:
            raise DataError("%s: no range is chosen for this figure; use .range('A1:C5')" % self.name)
        ref = self.figure_range
        if self.default_sheet:
            ref = "'%s'!%s" % (self.default_sheet.replace("'", "''"), ref)
        return self.range(ref, header=header)


# ----------------------------------------------------------------------- the context

class DataContext:
    """What the application sent: files {name: {path, id, kind, options}}, tables, verdict, workbooks."""

    def __init__(self):
        self.files: Dict[str, Dict[str, Any]] = {}
        self.tables: Dict[str, Dict[str, Any]] = {}
        self.workbooks: Dict[str, Dict[str, Any]] = {}
        self.overall = ""
        self._books: Dict[str, Workbook] = {}

    def update(self, msg: Dict[str, Any]) -> None:
        self.files = dict(msg.get("files") or {})
        self.tables = dict(msg.get("tables") or {})
        self.workbooks = dict(msg.get("workbooks") or {})
        self.overall = str(msg.get("verdict") or "")

    def workbook(self, name: str) -> Workbook:
        """A workbook shown as a sheet figure, by the figure's label (tbl:budget) or the file name."""
        info = self.workbooks.get(name)
        if info is None:
            low = name.lower()
            info = next((v for k, v in self.workbooks.items() if k.lower() == low), None)
        if info is None:
            known = ", ".join(sorted(self.workbooks)) or "none"
            raise DataError("no workbook %r in this document (workbooks: %s)" % (name, known))
        key = name + "\0" + info["path"]
        book = self._books.get(key)
        if book is None:
            book = Workbook(name, info)
            self._books = {k: v for k, v in self._books.items() if not k.startswith(name + "\0")}
            self._books[key] = book
        return book

    def _file(self, name: str) -> Dict[str, Any]:
        f = self.files.get(name)
        if f is None:
            f = next((v for v in self.files.values() if v.get("id") == name), None)
        if f is None:
            low = name.lower()
            f = next((v for k, v in self.files.items() if k.lower() == low), None)
        if f is None:
            known = ", ".join(sorted(self.files)) or "none"
            raise DataError("no data file %r in this document (data files: %s)" % (name, known))
        return f

    def asset_path(self, name: str) -> str:
        """The path of an embedded data file (a private copy; changes are not saved back)."""
        return self._file(name)["path"]

    def data(self, name: str, **options: Any):
        """An embedded data file as a table: CSV/TXT with the import settings, Excel through Pandas."""
        f = self._file(name)
        path = f["path"]
        ext = os.path.splitext(path)[1].lower()
        if ext in (".xlsx", ".xlsm", ".xls"):
            try:
                import pandas as pd
            except ImportError:
                raise ImportError("reading Excel files needs pandas (and openpyxl) in this Python") from None
            return pd.read_excel(path, **options)
        if ext in (".csv", ".txt", ".tsv", ".dat", ".log", ""):
            from pyshared.kernel.csvio import load_table

            opts = dict(f.get("options") or {})
            opts.update(options)
            rows, eff = load_table(path, opts)
            header = rows[0] if eff.get("header") and rows else None
            body = rows[1:] if header is not None else rows
            try:
                import pandas as pd
            except ImportError:
                return rows
            cols = [str(h) if h is not None else "column %d" % (k + 1) for k, h in enumerate(header)] if header else None
            return pd.DataFrame(body, columns=cols)
        if re.search(r"\.s\d+p$", ext):
            return read_touchstone(path)
        raise DataError("%s: use asset_path(%r) to read this kind of file" % (name, name))

    def touchstone(self, name: str) -> Touchstone:
        return read_touchstone(self._file(name)["path"])

    def table(self, label: str, numbers: bool = True):
        """A table of the document by its label (tbl:...): a DataFrame when Pandas is installed.

        With *numbers*, cells that read as numbers ("19.6 dB") become numbers.
        Measurement tables carry their column roles in ``df.attrs["roles"]``.
        """
        t = self.tables.get(label)
        if t is None:
            known = ", ".join(sorted(self.tables)) or "none"
            raise DataError("no table %r (labelled tables: %s)" % (label, known))
        header = list(t.get("header") or [])
        rows = [list(r) for r in t.get("rows") or []]
        if numbers:
            roles = list(t.get("roles") or [""] * len(header))

            def convert(k: int, v: Any) -> Any:
                if k < len(roles) and roles[k] in ("label", "unit", "note", "result"):
                    return v
                if str(v).strip() == "":
                    return None  # empty: a missing value, so the column stays numeric
                n = parse_number(v)
                return n if n is not None else v

            rows = [[convert(k, v) for k, v in enumerate(r)] for r in rows]
        try:
            import pandas as pd
        except ImportError:
            return [header] + rows
        df = pd.DataFrame(rows, columns=[h or "column %d" % (k + 1) for k, h in enumerate(header)])
        if t.get("roles"):
            df.attrs["roles"] = list(t["roles"])
        return df

    def verdict(self) -> str:
        """The document's measurement verdict: "PASS", "FAIL", "INCOMPLETE" or "" (no measurements)."""
        return self.overall
