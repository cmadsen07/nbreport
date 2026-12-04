"""Finding and rewriting cell references inside Python code.

PySheet formulas reference cells with string literals: ``cell("A1")``,
``cells("B2:C10")``, ``sheet["A1"]``, ``on_change("Sheet2!A1")``, keyword
arguments such as ``link="B3"``.  Structural edits (insert / delete rows and
columns), moving cells and copying formulas rewrite these literals the way a
classic spreadsheet adjusts its formulas:

* inserting / deleting rows or columns shifts every reference into the
  changed area (``$`` markers do not matter, as in Excel);
* moving cells makes references *to the moved cells* follow them;
* copying a formula shifts its relative parts by the copy offset; parts
  marked with ``$`` (``cell("$A$1")``, ``cell("A$1")``) stay fixed.

Only plain string literals are recognised; references built at run time
(f-strings, concatenation, variables) cannot be adjusted and are left alone.
A reference whose cells were deleted becomes ``"#REF!"``, which raises a
clear error when the formula runs.
"""

from __future__ import annotations

import ast
import io
import re
import tokenize
from dataclasses import dataclass
from typing import Callable, Iterator, List, Optional, Tuple

from pysheet.kernel.addressing import MAX_COLS, MAX_ROWS, AddressError, col_to_letters, letters_to_col, split_sheet

REF_ERROR = "#REF!"

# Calls whose first positional argument is a reference.
REF_CALLS = frozenset({
    "cell", "cells", "on_change", "add_button", "add_checkbox", "add_dropdown", "add_slider", "add_chart",
    "remove_control", "remove_chart",
})
# Keyword arguments holding a reference.
REF_KEYWORDS = frozenset({"link", "options_ref", "at", "anchor"})
# Names whose subscript is a reference: sheet["A1"].
REF_SUBSCRIPT_NAMES = frozenset({"sheet"})

_PART_RE = re.compile(r"^(\$?)([A-Za-z]{1,3})(\$?)([0-9]{1,7})$")


@dataclass
class CellPart:
    row: int
    col: int
    abs_row: bool = False
    abs_col: bool = False

    def text(self) -> str:
        return "%s%s%s%d" % ("$" if self.abs_col else "", col_to_letters(self.col),
                             "$" if self.abs_row else "", self.row + 1)


@dataclass
class RefText:
    """A parsed reference that remembers its ``$`` markers and sheet spelling."""

    sheet: Optional[str]
    sheet_text: str          # as written, including quotes and '!' ("" if none)
    a: CellPart
    b: Optional[CellPart]    # second corner of a range

    def text(self) -> str:
        body = self.a.text() if self.b is None else "%s:%s" % (self.a.text(), self.b.text())
        return self.sheet_text + body

    def bounds(self) -> Tuple[int, int, int, int]:
        b = self.b or self.a
        return (min(self.a.row, b.row), min(self.a.col, b.col), max(self.a.row, b.row), max(self.a.col, b.col))


def _parse_part(text: str) -> CellPart:
    m = _PART_RE.match(text.strip())
    if not m:
        raise AddressError("invalid cell reference: %r" % text)
    col = letters_to_col(m.group(2))
    row = int(m.group(4)) - 1
    if row < 0 or row >= MAX_ROWS or col >= MAX_COLS:
        raise AddressError("cell reference out of range: %r" % text)
    return CellPart(row, col, abs_row=bool(m.group(3)), abs_col=bool(m.group(1)))


def parse_ref_text(text: str) -> RefText:
    sheet, body = split_sheet(text)
    sheet_text = text.strip()[: len(text.strip()) - len(body)] if sheet is not None else ""
    if ":" in body:
        a_text, _, b_text = body.partition(":")
        return RefText(sheet, sheet_text, _parse_part(a_text), _parse_part(b_text))
    return RefText(sheet, sheet_text, _parse_part(body), None)


# ----------------------------------------------------------------- scanning
@dataclass
class RefLiteral:
    start: int              # offsets of the string token in the source
    end: int
    quote: str
    value: str              # the reference text
    ref: RefText
    chained_sheet: Optional[str] = None   # workbook["Sheet2"]["A1"]


def _line_offsets(source: str) -> List[int]:
    offsets = [0]
    for line in source.splitlines(keepends=True):
        offsets.append(offsets[-1] + len(line))
    return offsets


def _string_value(token: str) -> Optional[Tuple[str, str]]:
    """(value, quote) of a simple single-line string literal, else None."""
    m = re.match(r"^([rRuU]?)('|\")", token)
    if not m or token.startswith(("'''", '"""')) or token[len(m.group(1)):].startswith(("'''", '"""')):
        return None
    try:
        value = ast.literal_eval(token)
    except (ValueError, SyntaxError):
        return None
    return (value, m.group(2)) if isinstance(value, str) else None


def find_references(source: str) -> List[RefLiteral]:
    """Reference literals in *source* (empty if the code does not tokenize)."""
    if not source or not any(ch.isdigit() for ch in source):
        return []
    try:
        tokens = [t for t in tokenize.generate_tokens(io.StringIO(source).readline)
                  if t.type not in (tokenize.NL, tokenize.COMMENT, tokenize.INDENT, tokenize.DEDENT)]
    except (tokenize.TokenError, IndentationError, SyntaxError):
        return []
    offsets = _line_offsets(source)
    out: List[RefLiteral] = []
    for i, tok in enumerate(tokens):
        if tok.type != tokenize.STRING:
            continue
        prev = tokens[i - 1] if i >= 1 else None
        prev2 = tokens[i - 2] if i >= 2 else None
        nxt = tokens[i + 1] if i + 1 < len(tokens) else None
        if prev is None or nxt is None:
            continue
        is_ref = False
        chained = None
        if prev.string == "(" and prev2 is not None and prev2.type == tokenize.NAME and prev2.string in REF_CALLS \
                and nxt.string in (")", ","):
            is_ref = True
        elif prev.string == "=" and prev2 is not None and prev2.type == tokenize.NAME and prev2.string in REF_KEYWORDS \
                and nxt.string in (")", ","):
            # keyword inside a call: name= "..." (not an assignment statement)
            is_ref = _inside_call(tokens, i)
        elif prev.string == "[" and nxt.string == "]" and prev2 is not None:
            if prev2.type == tokenize.NAME and prev2.string in REF_SUBSCRIPT_NAMES:
                is_ref = True
            elif prev2.string == "]" and i >= 4 and tokens[i - 3].type == tokenize.STRING and tokens[i - 4].string == "[":
                sv = _string_value(tokens[i - 3].string)
                if sv is not None:
                    is_ref = True
                    chained = sv[0]
        if not is_ref:
            continue
        sv = _string_value(tok.string)
        if sv is None:
            continue
        value, quote = sv
        try:
            ref = parse_ref_text(value)
        except AddressError:
            continue
        start = offsets[tok.start[0] - 1] + tok.start[1]
        end = offsets[tok.end[0] - 1] + tok.end[1]
        out.append(RefLiteral(start, end, quote, value, ref, chained))
    return out


def _inside_call(tokens, i) -> bool:
    depth = 0
    for j in range(i - 1, -1, -1):
        s = tokens[j].string
        if s in (")", "]", "}"):
            depth += 1
        elif s in ("(", "[", "{"):
            if depth == 0:
                return s == "("
            depth -= 1
        elif tokens[j].type == tokenize.NEWLINE and depth == 0:
            return False
    return False


def _literal(text: str, quote: str) -> str:
    if quote in text:
        quote = '"' if quote == "'" else "'"
    if quote in text:
        return repr(text)
    return quote + text.replace("\\", "\\\\") + quote


Transform = Callable[[RefLiteral], Optional[str]]


def rewrite_source(source: str, transform: Transform) -> Tuple[str, int]:
    """Apply *transform* (literal -> new reference text or None) to every
    reference literal; returns (new source, number of literals changed)."""
    refs = find_references(source)
    if not refs:
        return source, 0
    pieces = []
    pos = 0
    changed = 0
    for lit in refs:
        new = transform(lit)
        if new is None or new == lit.value:
            continue
        pieces.append(source[pos:lit.start])
        pieces.append(_literal(new, lit.quote))
        pos = lit.end
        changed += 1
    if not changed:
        return source, 0
    pieces.append(source[pos:])
    return "".join(pieces), changed


# --------------------------------------------------------------- transforms
def _targets(lit: RefLiteral, sheet_name: str, context_sheet: str) -> bool:
    """Does the literal point at *sheet_name* (code runs on *context_sheet*)?"""
    name = lit.ref.sheet or lit.chained_sheet or context_sheet
    return name.lower() == sheet_name.lower()


def structural_transform(sheet_name: str, context_sheet: str, axis: str, at: int, count: int) -> Transform:
    """Insert (*count* > 0) or delete (*count* < 0) rows/columns at index *at*."""

    def shift_index(i: int) -> Optional[int]:
        if count > 0:
            return i + count if i >= at else i
        if i < at:
            return i
        if i < at - count:
            return None  # deleted
        return i + count

    def transform(lit: RefLiteral) -> Optional[str]:
        if not _targets(lit, sheet_name, context_sheet):
            return None
        ref = lit.ref
        get = (lambda p: p.row) if axis == "row" else (lambda p: p.col)

        def put(p: CellPart, v: int) -> CellPart:
            return CellPart(v, p.col, p.abs_row, p.abs_col) if axis == "row" else CellPart(p.row, v, p.abs_row, p.abs_col)

        if ref.b is None:
            v = shift_index(get(ref.a))
            if v is None:
                return REF_ERROR
            return RefText(ref.sheet, ref.sheet_text, put(ref.a, v), None).text()
        lo_part, hi_part = (ref.a, ref.b) if get(ref.a) <= get(ref.b) else (ref.b, ref.a)
        lo, hi = get(lo_part), get(hi_part)
        if count < 0:
            gone_lo, gone_hi = at, at - count - 1
            if gone_lo <= lo and hi <= gone_hi:
                return REF_ERROR  # the whole range was deleted
            new_lo = lo if lo < gone_lo else (gone_lo if lo <= gone_hi else lo + count)
            new_hi = hi + count if hi > gone_hi else (gone_lo - 1 if hi >= gone_lo else hi)
        else:
            new_lo = shift_index(lo)
            new_hi = hi + count if hi >= at else hi  # inserting inside a range grows it
        new_a, new_b = put(lo_part, new_lo), put(hi_part, new_hi)
        if lo_part is ref.b:
            new_a, new_b = new_b, new_a
        return RefText(ref.sheet, ref.sheet_text, new_a, new_b).text()

    return transform


def move_transform(sheet_name: str, context_sheet: str, region: Tuple[int, int, int, int], dr: int, dc: int) -> Transform:
    """References lying entirely inside the moved *region* follow it."""
    r1, c1, r2, c2 = region

    def transform(lit: RefLiteral) -> Optional[str]:
        if not _targets(lit, sheet_name, context_sheet):
            return None
        b = lit.ref.bounds()
        if not (r1 <= b[0] and b[2] <= r2 and c1 <= b[1] and b[3] <= c2):
            return None
        ref = lit.ref
        a = CellPart(ref.a.row + dr, ref.a.col + dc, ref.a.abs_row, ref.a.abs_col)
        bb = None if ref.b is None else CellPart(ref.b.row + dr, ref.b.col + dc, ref.b.abs_row, ref.b.abs_col)
        return RefText(ref.sheet, ref.sheet_text, a, bb).text()

    return transform


def offset_transform(dr: int, dc: int) -> Transform:
    """Copying a formula by (dr, dc): relative parts shift, ``$`` parts stay."""

    def move_part(p: CellPart) -> Optional[CellPart]:
        row = p.row if p.abs_row else p.row + dr
        col = p.col if p.abs_col else p.col + dc
        if not (0 <= row < MAX_ROWS and 0 <= col < MAX_COLS):
            return None
        return CellPart(row, col, p.abs_row, p.abs_col)

    def transform(lit: RefLiteral) -> Optional[str]:
        ref = lit.ref
        a = move_part(ref.a)
        b = None if ref.b is None else move_part(ref.b)
        if a is None or (ref.b is not None and b is None):
            return REF_ERROR
        return RefText(ref.sheet, ref.sheet_text, a, b).text()

    return transform


def has_relative_references(source: str) -> bool:
    for lit in find_references(source):
        parts = [lit.ref.a] + ([lit.ref.b] if lit.ref.b else [])
        if any(not (p.abs_row and p.abs_col) for p in parts):
            return True
    return False


def iter_targets(source: str, context_sheet: str) -> Iterator[Tuple[str, Tuple[int, int, int, int]]]:
    """(sheet name, bounds) of each reference in *source* (for highlighting)."""
    for lit in find_references(source):
        yield (lit.ref.sheet or lit.chained_sheet or context_sheet), lit.ref.bounds()
