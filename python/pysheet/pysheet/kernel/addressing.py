"""A1-style cell addressing.

Internally rows and columns are 0-based integers.  User-facing references use
Excel-like ``A1`` notation, optionally qualified with a sheet name:
``A1``, ``B2:C10``, ``Sheet2!A1``, ``'My sheet'!A1:B3``.
"""

from __future__ import annotations

import re
from typing import NamedTuple, Optional, Tuple

MAX_ROWS = 1_048_576
MAX_COLS = 16_384

_CELL_RE = re.compile(r"^\$?([A-Za-z]{1,3})\$?([0-9]{1,7})$")


class AddressError(ValueError):
    """Raised for malformed or out-of-range cell references."""


def col_to_letters(col: int) -> str:
    """0 -> 'A', 25 -> 'Z', 26 -> 'AA'."""
    if col < 0:
        raise AddressError("negative column index: %d" % col)
    letters = []
    n = col + 1
    while n:
        n, rem = divmod(n - 1, 26)
        letters.append(chr(65 + rem))
    return "".join(reversed(letters))


def letters_to_col(letters: str) -> int:
    n = 0
    for ch in letters.upper():
        if not "A" <= ch <= "Z":
            raise AddressError("invalid column letters: %r" % letters)
        n = n * 26 + (ord(ch) - 64)
    return n - 1


def format_cell(row: int, col: int) -> str:
    return "%s%d" % (col_to_letters(col), row + 1)


def format_range(r1: int, c1: int, r2: int, c2: int) -> str:
    if (r1, c1) == (r2, c2):
        return format_cell(r1, c1)
    return "%s:%s" % (format_cell(r1, c1), format_cell(r2, c2))


def quote_sheet_name(name: str) -> str:
    if re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", name):
        return name
    return "'" + name.replace("'", "''") + "'"


def parse_cell(text: str) -> Tuple[int, int]:
    m = _CELL_RE.match(text.strip())
    if not m:
        raise AddressError("invalid cell reference: %r" % text)
    col = letters_to_col(m.group(1))
    row = int(m.group(2)) - 1
    if row < 0 or row >= MAX_ROWS or col >= MAX_COLS:
        raise AddressError("cell reference out of range: %r" % text)
    return row, col


class Ref(NamedTuple):
    """A parsed reference.  ``sheet`` is None for unqualified references."""

    sheet: Optional[str]
    r1: int
    c1: int
    r2: int
    c2: int

    @property
    def is_single(self) -> bool:
        return self.r1 == self.r2 and self.c1 == self.c2

    @property
    def shape(self) -> Tuple[int, int]:
        return (self.r2 - self.r1 + 1, self.c2 - self.c1 + 1)

    def __str__(self) -> str:  # pragma: no cover - trivial
        body = format_range(self.r1, self.c1, self.r2, self.c2)
        return body if self.sheet is None else quote_sheet_name(self.sheet) + "!" + body


def split_sheet(text: str) -> Tuple[Optional[str], str]:
    text = text.strip()
    if text.startswith("'"):
        i = 1
        out = []
        while i < len(text):
            ch = text[i]
            if ch == "'":
                if i + 1 < len(text) and text[i + 1] == "'":
                    out.append("'")
                    i += 2
                    continue
                break
            out.append(ch)
            i += 1
        else:
            raise AddressError("unterminated sheet name in %r" % text)
        rest = text[i + 1:]
        if not rest.startswith("!"):
            raise AddressError("expected '!' after sheet name in %r" % text)
        return "".join(out), rest[1:]
    if "!" in text:
        sheet, _, rest = text.rpartition("!")
        if not sheet:
            raise AddressError("empty sheet name in %r" % text)
        return sheet, rest
    return None, text


def parse_ref(text: str) -> Ref:
    """Parse ``A1``, ``A1:B2`` or sheet-qualified variants (normalised order)."""
    if not isinstance(text, str):
        raise AddressError("reference must be a string, got %r" % type(text).__name__)
    sheet, body = split_sheet(text)
    if ":" in body:
        a, _, b = body.partition(":")
        r1, c1 = parse_cell(a)
        r2, c2 = parse_cell(b)
    else:
        r1, c1 = parse_cell(body)
        r2, c2 = r1, c1
    if r1 > r2:
        r1, r2 = r2, r1
    if c1 > c2:
        c1, c2 = c2, c1
    return Ref(sheet, r1, c1, r2, c2)


def ranges_intersect(a: Tuple[int, int, int, int], b: Tuple[int, int, int, int]) -> bool:
    return not (a[2] < b[0] or b[2] < a[0] or a[3] < b[1] or b[3] < a[1])


def range_contains(rng: Tuple[int, int, int, int], row: int, col: int) -> bool:
    return rng[0] <= row <= rng[2] and rng[1] <= col <= rng[3]
