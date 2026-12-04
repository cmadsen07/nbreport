"""Hypothesis strategies for random valid PyReport documents."""

from hypothesis import strategies as st

from pyreport.model import schema as S
from pyreport.model.fields import field_ok

# Text deliberately full of Markdown punctuation.
ALPHABET = st.sampled_from(list("abcxyzAB019 ") * 4 + list("*_[]()!@#$%&{}=<>|~`\\:;.,-+'\"/^?") + ["é", "\u00a0", "\t"])
WORDS = st.text(ALPHABET, min_size=1, max_size=12)
HREFS = st.sampled_from(["http://x.org", "https://x.org/a(b)", "a b", "", "<x>", "asset:1f2e", "#sec:intro",
                         "mailto:a@b.c", "C:\\path\\f.txt"])
KEYS = st.sampled_from(["smith2020", "doe", "iec61000-4-2", "knuth84", "a_b", "x.y"])
LABELS = st.sampled_from(["fig:gain", "tbl:meas", "sec:intro", "eq:friis", "code:load", "fig:a-b"])
LATEX = st.sampled_from(["x", "f_c", "\\alpha^2", "a\\$b", "\\frac{1}{2}", "x_{i,j}", "\\{a\\}"])
EXPRS = st.sampled_from(["x", "gain_db", "d['a']", "f(1, 2)", "a[1:2]", "{1: 2}[1]", "'}'", "x if y else z"])
FORMATS = st.sampled_from([None, ".1f", ".3g", ">10", ""])

MARK_SETS = st.lists(st.sampled_from(["bold", "italic", "underline", "strike"]), unique=True, max_size=3)


@st.composite
def marks(draw, allow_link=True):
    kinds = draw(MARK_SETS)
    out = [{"type": k} for k in kinds]
    if allow_link and draw(st.booleans()) and draw(st.booleans()):
        out.append({"type": "link", "attrs": {"href": draw(HREFS), "title": draw(st.sampled_from([None, "t", 'a "q"']))}})
    return out


@st.composite
def inline_node(draw, in_table=False):
    kind = draw(st.sampled_from(["text"] * 8 + ["code", "break", "image", "math", "field", "cite", "ref"]))
    if kind == "text":
        n = S.text(draw(WORDS))
    elif kind == "code":
        n = S.text(draw(st.text(ALPHABET, min_size=1, max_size=8)))
        m = draw(marks())
        n["marks"] = m + [{"type": "code"}]
        return n
    elif kind == "break":
        if in_table:
            return S.text(draw(WORDS))
        return {"type": "hardBreak"}
    elif kind == "image":
        n = S.node("image", src=draw(HREFS), alt=draw(st.text(ALPHABET, max_size=6)), title=None)
    elif kind == "math":
        n = S.node("mathInline", latex=draw(LATEX))
    elif kind == "field":
        expr, fmt = draw(EXPRS), draw(FORMATS)
        if not field_ok(expr, fmt):
            fmt = None
        n = S.node("field", expr=expr, format=fmt)
    elif kind == "cite":
        if draw(st.booleans()):
            n = S.node("citation", items=[{"key": draw(KEYS), "locator": None}], inText=True)
        else:
            items = draw(st.lists(st.fixed_dictionaries({"key": KEYS, "locator": st.sampled_from(
                [None, "p. 4", "ch. 2; x", "s [1]", "a\\b"])}), min_size=1, max_size=3))
            n = S.node("citation", items=items, inText=False)
    else:
        n = S.node("crossRef", target=draw(LABELS), form=draw(st.sampled_from(S.CROSSREF_FORMS)))
    m = draw(marks())
    if m:
        n["marks"] = m
    return n


def inlines(in_table=False, min_size=1):
    return st.lists(inline_node(in_table), min_size=min_size, max_size=8)


@st.composite
def table(draw):
    cols = draw(st.integers(1, 3))
    nrows = draw(st.integers(1, 3))
    aligns = draw(st.lists(st.sampled_from(S.ALIGNS), min_size=cols, max_size=cols))
    rows = []
    for r in range(nrows):
        cells = []
        for c in range(cols):
            para = {"type": "paragraph"}
            inl = draw(inlines(True, min_size=0))
            if inl:
                para["content"] = inl
            cells.append({"type": "tableHeader" if r == 0 else "tableCell", "attrs": {"align": aligns[c]},
                          "content": [para]})
        rows.append({"type": "tableRow", "content": cells})
    return {"type": "table", "content": rows}


def caption():
    return st.one_of(st.just([]), inlines().map(lambda c: [{"type": "caption", "content": c}]))


@st.composite
def block(draw, depth=0):
    kinds = ["paragraph"] * 4 + ["heading", "code", "math", "hr", "table", "figure", "grid", "sheet",
                                 "tablefig", "measurement", "toc", "bib", "pagebreak"]
    if depth < 2:
        kinds += ["bullet", "ordered", "task", "quote", "directive"]
    kind = draw(st.sampled_from(kinds))
    if kind == "paragraph":
        return {"type": "paragraph", "content": draw(inlines())}
    if kind == "heading":
        return S.node("heading", draw(inlines()), level=draw(st.integers(1, 6)),
                      id=draw(st.sampled_from([None, "sec:intro", "sec:a.b"])))
    if kind == "code":
        code = "".join(draw(st.lists(st.sampled_from(list("ab `~:{}#\n") + ["```", "    ", ":::", "$$"]), max_size=12)))
        n = S.node("codeBlock", [S.text(code)] if code else None, id=draw(st.sampled_from(["code:load", "_b7f3a1"])),
                   language=draw(st.sampled_from(["", "python", "c++"])),
                   show=draw(st.sampled_from((None,) + S.SHOW_VALUES)),
                   caption=draw(st.sampled_from([None, "Gain {x}", 'a "q" b'])),
                   extra=draw(st.sampled_from([{}, {"k": "v w"}, {"class": "a b"}])))
        if not code:
            n.pop("content", None)
        return n
    if kind == "math":
        return S.node("mathBlock", latex=draw(st.sampled_from(["", "x", "a\n\\\\\nb", "\\frac{a}{b} {#x}"])),
                      id=draw(st.sampled_from([None, "eq:friis"])))
    if kind == "hr":
        return S.node("horizontalRule")
    if kind == "table":
        return draw(table())
    if kind == "figure":
        return S.node("figure", draw(caption()) or None, id=draw(st.sampled_from([None, "fig:a"])),
                      src=draw(st.sampled_from(["asset:3f2a", "a b.png"])), alt=draw(st.text(ALPHABET, max_size=5)),
                      width=draw(st.sampled_from([None, "80%", "5 cm"])))
    if kind == "grid":
        imgs = draw(st.lists(st.fixed_dictionaries({"src": st.sampled_from(["asset:1", "asset:2"]),
                                                    "caption": st.text(ALPHABET, max_size=5)}), min_size=1, max_size=3))
        return S.node("gridFigure", draw(caption()) or None, id="fig:g", cols=draw(st.integers(1, 4)), images=imgs)
    if kind == "sheet":
        return S.node("sheetFigure", draw(caption()) or None, id="tbl:s", src="workbook:7c1d",
                      range=draw(st.sampled_from([None, "Results!A1:F30", "'My sheet'!B2"])),
                      extra=draw(st.sampled_from([{}, {"zoom": "2"}])), **{"as": draw(st.sampled_from(S.SHEET_AS))})
    if kind in ("tablefig", "measurement"):
        content = [draw(table())] + draw(caption())
        if kind == "tablefig":
            return S.node("tableFigure", content, id=draw(st.sampled_from([None, "tbl:t"])))
        return S.node("measurementTable", content, id="tbl:m", mode=draw(st.sampled_from(S.MEASUREMENT_MODES)),
                      extra=draw(st.sampled_from([{}, {"limits": "min max"}])))
    if kind == "toc":
        return S.node("toc")
    if kind == "bib":
        return S.node("bibliography")
    if kind == "pagebreak":
        return S.node("pageBreak")
    if kind in ("bullet", "ordered", "task"):
        items = []
        for _ in range(draw(st.integers(1, 3))):
            if kind == "task":
                first = {"type": "paragraph", "content": draw(inlines())}
                rest = draw(st.lists(block(depth + 1), max_size=2))
                items.append({"type": "taskItem", "attrs": {"checked": draw(st.booleans())}, "content": [first] + rest})
            else:
                items.append({"type": "listItem", "content": draw(st.lists(block(depth + 1), max_size=3))})
        if kind == "bullet":
            return {"type": "bulletList", "attrs": {"tight": draw(st.booleans())}, "content": items}
        if kind == "task":
            return {"type": "taskList", "attrs": {"tight": draw(st.booleans())}, "content": items}
        return {"type": "orderedList", "attrs": {"start": draw(st.integers(0, 12)), "tight": draw(st.booleans())},
                "content": items}
    if kind == "quote":
        return {"type": "blockquote", "content": draw(st.lists(block(depth + 1), max_size=3))}
    content = draw(st.lists(block(depth + 1), max_size=3))
    n = S.node("directive", content or None, name=draw(st.sampled_from(["note", "warning", "x-y"])),
               id=draw(st.sampled_from([None, "fig:w"])), classes=draw(st.sampled_from([[], ["a"]])),
               values=draw(st.sampled_from([{}, {"k": "v"}])))
    if not content:
        n.pop("content", None)
    return n


documents = st.lists(block(), max_size=6).map(lambda bs: {"type": "doc", "content": bs})
