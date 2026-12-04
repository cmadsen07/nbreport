"""A small BibTeX reader: entries -> CSL-JSON items (no dependencies).

Covers what reference managers export: ``@type{key, field = {value}, ...}``
with braces or quotes, ``#`` concatenation, ``@string`` macros, months,
and the common LaTeX accents.  ``@comment`` and ``@preamble`` are skipped.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Tuple

TYPES = {
    "article": "article-journal", "book": "book", "inbook": "chapter", "incollection": "chapter",
    "inproceedings": "paper-conference", "conference": "paper-conference", "proceedings": "book",
    "phdthesis": "thesis", "mastersthesis": "thesis", "techreport": "report", "manual": "book",
    "misc": "document", "online": "webpage", "standard": "standard", "patent": "patent", "unpublished": "manuscript",
}
MONTHS = {m: str(i + 1) for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split())}
_ACCENTS = {
    '"': {"a": "ä", "o": "ö", "u": "ü", "A": "Ä", "O": "Ö", "U": "Ü", "e": "ë", "i": "ï"},
    "'": {"a": "á", "e": "é", "i": "í", "o": "ó", "u": "ú", "E": "É", "y": "ý"},
    "`": {"a": "à", "e": "è", "i": "ì", "o": "ò", "u": "ù"},
    "^": {"a": "â", "e": "ê", "i": "î", "o": "ô", "u": "û"},
    "~": {"n": "ñ", "a": "ã", "o": "õ", "N": "Ñ"},
    "c": {"c": "ç", "C": "Ç"},
    "r": {"a": "å", "A": "Å"},
}
_LETTERS = {"o": "ø", "O": "Ø", "aa": "å", "AA": "Å", "ae": "æ", "AE": "Æ", "ss": "ß", "l": "ł", "L": "Ł"}


class BibtexError(ValueError):
    """The BibTeX text can't be parsed (unbalanced braces, unexpected end ...)."""
    pass


def latex_to_text(s: str) -> str:
    r"""BibTeX/LaTeX text as plain Unicode: accents (\"o -> ö), special letters (\o, \ss), escaped characters, -- ->
    en dash, ~ -> no-break space; other commands are dropped, their argument text kept.
    """
    def accent(m):
        """One accent command and letter as the accented character."""
        cmd, letter = m.group(1), m.group(2)
        return _ACCENTS.get(cmd, {}).get(letter, letter)

    s = re.sub(r"\{?\\([\"'`^~cr])\s*\{?([A-Za-z])\}?\}?", accent, s)
    s = re.sub(r"\{?\\(aa|AA|ae|AE|ss|o|O|l|L)\b\s*\}?", lambda m: _LETTERS[m.group(1)], s)
    s = s.replace("\\&", "&").replace("\\%", "%").replace("\\_", "_").replace("\\$", "$").replace("--", "\u2013")
    s = s.replace("~", "\u00a0")
    s = re.sub(r"\\[a-zA-Z]+\s*", "", s)  # other commands: keep their argument text
    return " ".join(s.replace("{", "").replace("}", "").split())


def _skip_ws(src: str, i: int) -> int:
    """The index of the next non-whitespace character from *i*."""
    while i < len(src) and src[i] in " \t\r\n":
        i += 1
    return i


def _braced(src: str, i: int) -> Tuple[str, int]:
    """The text inside the {...} group starting at *i* (nested braces kept) and the index after it."""
    depth, start = 0, i
    while i < len(src):
        c = src[i]
        if c == "\\":
            i += 2
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return src[start + 1:i], i + 1
        i += 1
    raise BibtexError("unbalanced braces")


def _value(src: str, i: int, strings: Dict[str, str]) -> Tuple[str, int]:
    """One field value: {braced}, "quoted", a number or a @string name, joined with # ; returns (text, index after
    it).
    """
    parts = []
    while True:
        i = _skip_ws(src, i)
        if i >= len(src):
            raise BibtexError("unexpected end")
        c = src[i]
        if c == "{":
            v, i = _braced(src, i)
        elif c == '"':
            j = i + 1
            depth = 0
            while j < len(src) and not (src[j] == '"' and depth == 0):
                if src[j] == "{":
                    depth += 1
                elif src[j] == "}":
                    depth -= 1
                j += 1
            v, i = src[i + 1:j], j + 1
        else:
            m = re.compile(r"[A-Za-z0-9_\-:.]+").match(src, i)
            if not m:
                raise BibtexError("bad value at %d" % i)
            word = m.group(0)
            v = strings.get(word.lower(), MONTHS.get(word.lower()[:3], word) if not word.isdigit() else word)
            i = m.end()
        parts.append(v)
        i = _skip_ws(src, i)
        if i < len(src) and src[i] == "#":
            i += 1
            continue
        return "".join(parts), i


def parse_bibtex(src: str) -> List[Tuple[str, str, Dict[str, str]]]:
    """[(type, key, {field: raw value})]"""
    out = []
    strings: Dict[str, str] = {}
    i = 0
    while True:
        at = src.find("@", i)
        if at < 0:
            return out
        m = re.compile(r"@\s*([A-Za-z]+)\s*([{(])").match(src, at)
        if not m:
            i = at + 1
            continue
        kind = m.group(1).lower()
        i = m.end()
        close = "}" if m.group(2) == "{" else ")"
        if kind in ("comment", "preamble"):
            _, i = _braced(src, m.end() - 1) if m.group(2) == "{" else (None, src.find(")", i) + 1)
            continue
        if kind == "string":
            i = _skip_ws(src, i)
            name = re.compile(r"[A-Za-z0-9_\-]+").match(src, i)
            if not name:
                raise BibtexError("bad @string")
            i = _skip_ws(src, name.end())
            if i >= len(src) or src[i] != "=":
                raise BibtexError("bad @string")
            value, i = _value(src, i + 1, strings)
            strings[name.group(0).lower()] = value
            i = src.find(close, i) + 1
            continue
        key_m = re.compile(r"\s*([^,\s]+)\s*,").match(src, i)
        if not key_m:
            raise BibtexError("entry without a key near %r" % src[at:at + 40])
        key = key_m.group(1)
        i = key_m.end()
        fields: Dict[str, str] = {}
        while True:
            i = _skip_ws(src, i)
            if i < len(src) and src[i] == close:
                i += 1
                break
            fm = re.compile(r"([A-Za-z][A-Za-z0-9_\-]*)\s*=").match(src, i)
            if not fm:
                raise BibtexError("bad field in %s near %r" % (key, src[i:i + 40]))
            value, i = _value(src, fm.end(), strings)
            fields[fm.group(1).lower()] = value
            i = _skip_ws(src, i)
            if i < len(src) and src[i] == ",":
                i += 1
        out.append((kind, key, fields))


def _people(raw: str) -> List[Dict[str, str]]:
    """A BibTeX author/editor list ("Smith, John and Jane Doe and {IEC}") as CSL names; braced names are literal."""
    people = []
    for name in re.split(r"\s+and\s+", raw.strip()):
        name = name.strip()
        if not name:
            continue
        if name.startswith("{") and name.endswith("}"):
            people.append({"literal": latex_to_text(name)})
            continue
        if "," in name:
            family, _, given = name.partition(",")
        else:
            bits = name.split()
            family, given = bits[-1], " ".join(bits[:-1])
        people.append({"family": latex_to_text(family), "given": latex_to_text(given)})
    return people


def to_csl(kind: str, key: str, fields: Dict[str, str]) -> Dict[str, Any]:
    """One BibTeX entry as a CSL item: the type mapped (TYPES), author/editor as names, year/month as issued, the
    other fields under their CSL names (journal -> container-title, number, publisher, url ...).
    """
    item: Dict[str, Any] = {"id": key, "type": TYPES.get(kind, "document")}
    f = {k: v for k, v in fields.items()}
    if "author" in f:
        item["author"] = _people(f.pop("author"))
    if "editor" in f:
        item["editor"] = _people(f.pop("editor"))
    if "year" in f or "date" in f:
        raw = f.pop("year", None) or f.pop("date", "")
        m = re.search(r"\d{4}", raw)
        if m:
            parts = [int(m.group(0))]
            month = f.pop("month", None)
            if month and str(month).isdigit():
                parts.append(int(month))
            item["issued"] = {"date-parts": [parts]}
    mapping = {"title": "title", "journal": "container-title", "booktitle": "container-title",
               "publisher": "publisher", "institution": "publisher", "organization": "publisher",
               "school": "publisher", "address": "publisher-place", "volume": "volume", "number": "number",
               "pages": "page", "doi": "DOI", "url": "URL", "isbn": "ISBN", "note": "note", "edition": "edition"}
    for b, c in mapping.items():
        if b in f and c not in item:
            item[c] = latex_to_text(f[b]) if b not in ("url", "doi") else f[b].strip()
    if "page" in item:
        item["page"] = item["page"].replace("\u2013", "-")
    return item


def bibtex_to_csl(src: str) -> List[Dict[str, Any]]:
    """All entries of a .bib file as CSL items (used for references.bib)."""
    return [to_csl(kind, key, fields) for kind, key, fields in parse_bibtex(src)]
