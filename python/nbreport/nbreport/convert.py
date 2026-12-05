"""A report notebook (and its folder) as a PyReport document, for PyReport's Word/PDF export.

The notebook is read as plain JSON (nbformat 4).  Its cells become one
PyReport Markdown document:

* a **raw cell at the top** that starts with ``---`` is the front matter
  (title, docno, revision, author, approver, date, revisions, ...)
* **markdown cells** are PyReport Markdown as they are: labels ``{#sec:x}``,
  cross-references ``@fig:x``, citations, ``$$ ... $$ {#eq:x}``.  A paragraph
  that is only a picture becomes a figure: its alt text is the caption::

      ![The test setup.](images/setup.png){#fig:setup width=60%}

  Pictures are files relative to the notebook (``images/...``) or pasted
  attachments (``attachment:image.png``)
* **code cells** export their outputs (plots, tables, printed text, LaTeX),
  numbered and captioned with option lines at the top of the cell::

      #| label: fig:gain
      #| caption: Measured gain versus frequency.
      #| show: output            (output | code+output | code | none)

  ``#| export: false`` leaves a cell out.  Cells without outputs export
  nothing unless they show their code.
* outputs of :func:`nbreport.measurement_table` become measurement tables
  (PASS/FAIL shading and summary in Word), outputs of :func:`nbreport.sheet`
  become sheet figures (a native Word table or a picture of an Excel
  range or chart), outputs of :func:`nbreport.figure_grid` become
  grid figures (sub-figures (a), (b) …; ``@fig:x.a`` or the sub-figure's own
  label refers to one) and outputs of :func:`nbreport.table` Word tables.
* a pipe table in a markdown cell with a paragraph ``Table: Caption. {#tbl:x}``
  right before or after it becomes a numbered table.
* the captions nbreport shows in the notebook (under outputs) are left out:
  the export writes its own.
* citations ``[@key]`` / ``@key`` are numbered [1], [2] … from the reference
  list (``references:`` in the front matter or a ``references.yaml``/``.bib``
  file next to the notebook; see :mod:`nbreport.references`).  The list is
  printed where a ``::: bibliography`` block stands (with a heading in front of
  it when there is none), or at the end (before the appendices) if the report
  cites something and has no such block.
* ``::: appendices`` (closed by ``:::``) starts the appendices: the following
  level-1 headings are "Appendix A", "Appendix B" …

Everything the notebook refers to is read from its folder; paths are always
relative to the notebook.  Nothing is executed here: the outputs are the ones
saved in the notebook (run it in VS Code first).
"""

from __future__ import annotations

import base64
import hashlib
import json
import mimetypes
import os
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from pyreport.model.attrs import format_attrs, is_label, parse_attrs

MEASUREMENT_MIME = "application/vnd.nbreport.measurement+json"
SHEET_MIME = "application/vnd.nbreport.sheet+json"
CAPTION_MIME = "application/vnd.nbreport.caption+json"
GRID_MIME = "application/vnd.nbreport.grid+json"
TABLE_MIME = "application/vnd.nbreport.table+json"
REF = re.compile(r"(?<![\w@\\])@((?:sec|fig|tbl|eq|code):[A-Za-z0-9_][A-Za-z0-9_:.\-]*)")
TABLE_CAPTION = re.compile(r"^Table:[ \t]*(?P<text>.*?)\s*$", re.S)
TABLE_RULE = re.compile(r"^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$")
OPTION = re.compile(r"^#\|\s*([A-Za-z_][\w-]*)\s*:\s*(.*?)\s*$")
# what matplotlib calls return when they are a cell's last line: "[<matplotlib.lines.Line2D at 0x…>]",
# "Text(0.5, 0, 'Time')", "<Figure size 640x480 with 1 Axes>", "<matplotlib.legend.Legend at 0x…>"
MPL_REPR = re.compile(r"^(\[?(<matplotlib\.[\w.]+ (object )?at 0x[0-9a-fA-F]+>(, )?)+\]?|Text\(.*\)"
                      r"|<Figure size [\d.]+x[\d.]+ with \d+ Axes>)$", re.S)
FIGURE_PARA = re.compile(r"^!\[(?P<alt>(?:[^\]\\]|\\.)*)\]\((?P<src>[^)\s]+)(?:\s+\"[^\"]*\")?\)(?:\{(?P<attrs>[^{}\n]*)\})?\s*$")
INLINE_IMAGE = re.compile(r"!\[(?P<alt>(?:[^\]\\]|\\.)*)\]\((?P<src>[^)\s]+)(?P<title>\s+\"[^\"]*\")?\)")
SHOW = ("output", "code+output", "code", "none")
# the text/plain of an object with no text of its own: "<IPython.core.display.HTML object>", "<x.Y at 0x1f…>"
OBJECT_REPR = re.compile(r"^<[\w.]+ (object( at 0x[0-9a-fA-F]+)?|at 0x[0-9a-fA-F]+)>$")


LABEL_TRY = re.compile(r"(?i)(?:sec|fig|tbl|eq|code):")  # an attribute id meant as a label


class NotebookError(ValueError):
    """The notebook can't be read or converted; the message is meant for the user."""
    pass


@dataclass
class Converted:
    """The result of convert(): the PyReport bundle (document, pictures, outputs, workbooks, reference library),
    the PyReport Markdown it was parsed from (useful for debugging), and the warnings.
    """
    bundle: Any
    markdown: str
    warnings: List[str] = field(default_factory=list)


def _text(source: Any) -> str:
    """A notebook cell's source as one string (nbformat stores it as a list of lines or a string)."""
    return "".join(source) if isinstance(source, list) else str(source or "")


def read_notebook(path: str) -> Dict[str, Any]:
    """Read a .ipynb file as JSON; NotebookError if it isn't a Jupyter notebook in format 4."""
    try:
        with open(path, "r", encoding="utf-8") as fh:
            nb = json.load(fh)
    except json.JSONDecodeError:
        raise NotebookError("%s is not a Jupyter notebook: it does not hold notebook JSON (did a program save it "
                            "as text?)" % path) from None
    except UnicodeDecodeError:
        raise NotebookError("%s is not a Jupyter notebook: it is not a UTF-8 text file" % path) from None
    except OSError as exc:
        raise NotebookError("cannot read %s: %s" % (path, exc)) from None
    if not isinstance(nb, dict) or not isinstance(nb.get("cells"), list) or nb.get("nbformat", 4) < 4:
        raise NotebookError("%s is not a Jupyter notebook (nbformat 4)" % path)
    return nb


def front_matter(nb: Dict[str, Any]) -> Dict[str, Any]:
    """The YAML front matter of a notebook (the raw cell at the top), or {}."""
    import yaml

    for cell in nb.get("cells") or []:
        text = _text(cell.get("source")).strip()
        if cell.get("cell_type") == "raw" and text.startswith("---"):
            body = text[3:]
            end = re.search(r"(?m)^---\s*$", body)
            try:
                data = yaml.safe_load(body[:end.start()] if end else body)
            except yaml.YAMLError:
                return {}
            return data if isinstance(data, dict) else {}
        if _text(cell.get("source")).strip():
            break
    return {}


BIB_BLOCK = re.compile(r"(?m)^:::[ \t]*bibliography\b")
APPENDICES_BLOCK = re.compile(r"(?m)^:::[ \t]*appendices\b")


def _with_bibliography(body: str, heading: Optional[str]) -> str:
    """A heading before ``::: bibliography`` (unless one is there); the block itself if it is missing."""
    if not BIB_BLOCK.search(body):
        block = ("# %s\n\n" % heading if heading else "") + "::: bibliography\n:::"
        m = APPENDICES_BLOCK.search(body)
        return (body[:m.start()] + block + "\n\n" + body[m.start():]) if m else body.rstrip() + "\n\n" + block
    if not heading:
        return body
    out, last = [], 0
    for m in BIB_BLOCK.finditer(body):
        before = body[:m.start()].rstrip().split("\n")[-1] if body[:m.start()].strip() else ""
        if not before.startswith("#"):
            out.append(body[last:m.start()] + "# %s\n\n" % heading)
            last = m.start()
    out.append(body[last:])
    return "".join(out)


def cell_options(code: str) -> Tuple[Dict[str, str], str]:
    """``#| key: value`` lines at the top of a code cell, and the code without them."""
    opts: Dict[str, str] = {}
    lines = code.split("\n")
    k = 0
    while k < len(lines):
        m = OPTION.match(lines[k])
        if not m:
            break
        value = m.group(2).strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":   # a quoted value: "a: b"
            value = value[1:-1]
        opts[m.group(1).lower()] = value
        k += 1
    return opts, "\n".join(lines[k:]).strip("\n")


def _cell_id(cell: Dict[str, Any], index: int) -> str:
    """A stable id for a code cell without a label ("_" + 8 hex digits from the cell id and position); it names the
    cell's outputs in the bundle.
    """
    raw = str(cell.get("id") or "") + "\0" + str(index)
    return "_" + hashlib.sha1(raw.encode("utf-8")).hexdigest()[:8]


def _md_escape_cell(text: str) -> str:
    """Text for a Markdown table cell: backslashes and "|" escaped, line breaks replaced by spaces."""
    text = str(text).replace("\\", "\\\\").replace("|", "\\|").replace("\n", " ")
    return text.strip()


_MD_SPECIAL = set("\\`*_[]<>$~|@{}=!#&^")


def _md_text(text: str) -> str:
    """Plain text for a Markdown table cell or picture caption: nothing in it is read as Markdown."""
    return "".join("\\" + c if c in _MD_SPECIAL else c for c in str(text).replace("\n", " ")).strip()


def _is_pipe_table(para: str) -> bool:
    """True if a paragraph is a Markdown pipe table (a header row and a ---|--- rule)."""
    lines = para.strip().split("\n")
    return len(lines) >= 2 and "|" in lines[0] and bool(TABLE_RULE.match(lines[1])) and "-" in lines[1]


class _Converter:
    """Converts one notebook. convert() goes through the cells: Markdown cells are kept (pictures become figure
    directives, sub-figure aliases are resolved), code cells become a code block plus their stored outputs, or a
    directive (table, grid, measurement, sheet) for nbreport's own outputs. The parts are joined into PyReport
    Markdown and parsed into the bundle's document.
    """
    def __init__(self, nb_path: str, bibliography_heading: Optional[str] = "References"):
        """Start an empty bundle for the notebook at *nb_path*. *bibliography_heading* is the heading put in
        front of the reference list (from the template profile; None: no heading).
        """
        from pyreport.persistence.bundle import new_bundle

        self.bibliography_heading = bibliography_heading

        self.path = os.path.abspath(nb_path)
        self.dir = os.path.dirname(self.path)
        self.bundle = new_bundle()
        self.warnings: List[str] = []
        self.parts: List[str] = []
        self.front: Optional[str] = None
        self._assets: Dict[str, str] = {}
        self._labels: Dict[str, int] = {}  # label -> index of the cell that numbers it first
        self.aliases: Dict[str, str] = {}   # sub-figure label -> fig:grid.a

    # ------------------------------------------------------------ pictures
    def _picture(self, src: str, cell: Dict[str, Any]) -> Optional[str]:
        """``asset:<id>`` for a picture file or attachment, or None (with a warning)."""
        if src.startswith(("http://", "https://", "data:")):
            self.warnings.append("picture %s is not a local file: left as a link" % src[:60])
            return None
        if src.startswith("attachment:"):
            name = src[len("attachment:"):]
            att = (cell.get("attachments") or {}).get(name) or {}
            mime, b64 = next(iter(att.items()), (None, None))
            if not b64:
                self.warnings.append("pasted picture %s is missing from its cell" % name)
                return None
            data = base64.b64decode(b64 if isinstance(b64, str) else "".join(b64))
            key = "attachment:" + hashlib.sha1(data).hexdigest()
            if key not in self._assets:
                self._assets[key] = self.bundle.assets.add(data, name, mime or "image/png", "picture")
            return "asset:" + self._assets[key]
        from urllib.parse import unquote

        rel = unquote(src)
        full = os.path.normpath(os.path.join(self.dir, rel))
        if not os.path.isfile(full):
            self.warnings.append("picture %s not found next to the notebook" % rel)
            return None
        if full not in self._assets:
            with open(full, "rb") as fh:
                data = fh.read()
            mime = mimetypes.guess_type(full)[0] or "image/png"
            self._assets[full] = self.bundle.assets.add(data, os.path.basename(full), mime, "picture")
        return "asset:" + self._assets[full]

    def _apply_aliases(self, text: str) -> str:
        """Rewrite references to sub-figure labels (@fig:gain) as their place in the grid (@fig:board.c), which
        is what PyReport numbers.
        """
        if not self.aliases:
            return text

        def sub(m):
            """Replace one @label match if it is an alias; keep trailing punctuation."""
            label = m.group(1)
            core = label.rstrip(".:-")
            if core in self.aliases:
                return "@" + self.aliases[core] + label[len(core):]
            return m.group(0)

        return REF.sub(sub, text)

    @staticmethod
    def _table_captions(paras: List[str]) -> List[str]:
        """``Table: Caption {#tbl:x}`` next to a pipe table -> a ``::: table`` directive."""
        from pyreport.model.attrs import split_trailing_attrs

        out: List[str] = []
        k = 0
        while k < len(paras):
            para = paras[k]
            cap = TABLE_CAPTION.match(para.strip())
            if cap and k + 1 < len(paras) and _is_pipe_table(paras[k + 1]):
                table, k = paras[k + 1], k + 2
            elif _is_pipe_table(para) and k + 1 < len(paras) and TABLE_CAPTION.match(paras[k + 1].strip()):
                table, cap, k = para, TABLE_CAPTION.match(paras[k + 1].strip()), k + 2
            else:
                out.append(para)
                k += 1
                continue
            text, attrs = split_trailing_attrs(cap.group("text"))
            label = attrs.id if attrs is not None and attrs.id else None
            head = "::: table %s" % format_attrs(label) if label else "::: table"
            out.append("\n".join([head, table.strip()] + (["", text.strip()] if text.strip() else []) + [":::"]))
        return out

    def markdown_cell(self, cell: Dict[str, Any], index: int = 0) -> None:
        """Add a Markdown cell to the report. A picture alone in its paragraph (![Caption](a.png){#fig:x
        width=70%}) becomes a ::: figure directive with the picture stored in the bundle; pictures inside
        text become inline pictures; "Table: ..." captions next to tables are kept with their table; fenced
        code and code spans are left alone.
        """
        text = self._apply_aliases(_text(cell.get("source")))
        self._markdown_labels(text, index)
        out_paras = []
        in_fence = False
        for para in self._table_captions(re.split(r"\n[ \t]*\n", text)):
            stripped = para.strip()
            fences = len(re.findall(r"(?m)^[ \t]*(```|~~~)", para))
            if in_fence or (fences and stripped.startswith(("```", "~~~"))):
                in_fence = (in_fence + fences) % 2 == 1   # pictures in fenced code are examples, not pictures
                out_paras.append(para)
                continue
            m = FIGURE_PARA.match(stripped)
            if m:
                asset = self._picture(m.group("src"), cell)
                if asset:
                    attrs = parse_attrs(m.group("attrs") or "") if m.group("attrs") else None
                    label = attrs.id if attrs else None
                    values = dict(attrs.values) if attrs else {}
                    width = values.pop("width", None)
                    img = "![](%s)%s" % (asset, format_attrs(values={"width": width}) if width else "")
                    caption = m.group("alt").strip()
                    lines = ["::: figure %s" % format_attrs(label) if label else "::: figure", img]
                    if caption:
                        lines += ["", caption]
                    lines.append(":::")
                    out_paras.append("\n".join(lines).replace("::: figure \n", "::: figure\n"))
                    continue

            def inline(mi):
                asset = self._picture(mi.group("src"), cell)
                return "![%s](%s)" % (mi.group("alt"), asset) if asset else mi.group(0)

            # not in `code spans`: `![Caption](images/a.png)` there is an example
            pieces = re.split(r"(`+[^`]*?`+)", para)
            out_paras.append("".join(piece if piece.startswith("`") else INLINE_IMAGE.sub(inline, piece)
                                     for piece in pieces))
        self.parts.append("\n\n".join(out_paras).strip())

    def _markdown_labels(self, text: str, index: int) -> None:
        """Note the labels a Markdown cell sets ({#fig:x}), so a code cell can't take them over, and warn about
        attributes that try to be a label but aren't one ({#Fig:x}, {#fig:with space}): Markdown would ignore
        them without a word, and references to them would be read as citations.
        """
        plain = re.sub(r"(?ms)^[ \t]*(```|~~~).*?^[ \t]*\1[^\n]*$", "", text)  # not in fenced code
        plain = re.sub(r"`+[^`]*?`+", "", plain)                                  # nor in `code spans`
        for m in re.finditer(r"\{#([^{}\n]*)\}", plain):
            words = m.group(1).split()
            if not words or not LABEL_TRY.match(words[0]):
                continue
            label = words[0]
            if not is_label(label):
                self.warnings.append("cell %d: {#%s} is not a valid label: a label starts with fig:, tbl:, sec:, eq: "
                                     "or code: in lower case, then letters, digits, - _ : or ." % (index + 1, label))
            elif len(words) > 1 and "=" not in words[1] and not words[1].startswith("."):
                self.warnings.append("cell %d: {#%s} is not a valid label: a label can't contain spaces"
                                     % (index + 1, m.group(1).strip()))
            else:
                self._labels.setdefault(label, index)

    # ------------------------------------------------------------ outputs
    def _outputs(self, cell: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], List[bytes], List[Dict[str, Any]]]:
        """(PyReport output items, blobs, special nbreport outputs)."""
        items: List[Dict[str, Any]] = []
        blobs: List[bytes] = []
        special: List[Dict[str, Any]] = []
        for out in cell.get("outputs") or []:
            kind = out.get("output_type")
            if kind == "stream":
                name = "stderr" if out.get("name") == "stderr" else "stdout"
                text = _text(out.get("text"))
                if items and items[-1].get("type") == "stream" and items[-1]["name"] == name:
                    items[-1]["text"] += text
                else:
                    items.append({"type": "stream", "name": name, "text": text})
            elif kind == "error":
                items.append({"type": "error", "ename": out.get("ename"), "evalue": out.get("evalue")})
            elif kind in ("execute_result", "display_data"):
                data = out.get("data") or {}
                meta = out.get("metadata") or {}
                if CAPTION_MIME in data:
                    continue  # the caption shown in the notebook: the export writes its own
                if MEASUREMENT_MIME in data:
                    special.append({"kind": "measurement", "data": data[MEASUREMENT_MIME]})
                elif SHEET_MIME in data:
                    special.append({"kind": "sheet", "data": data[SHEET_MIME]})
                elif GRID_MIME in data:
                    special.append({"kind": "grid", "data": data[GRID_MIME]})
                elif TABLE_MIME in data:
                    special.append({"kind": "table", "data": data[TABLE_MIME]})
                elif "image/png" in data or "image/jpeg" in data:
                    mime = "image/png" if "image/png" in data else "image/jpeg"
                    raw = data[mime]
                    pic = base64.b64decode(raw if isinstance(raw, str) else "".join(raw))
                    width = (meta.get(mime) or {}).get("width") if isinstance(meta.get(mime), dict) else None
                    items.append({"type": "image", "format": "png" if mime == "image/png" else "jpeg",
                                  "blob": len(blobs), "width": width or 0})
                    blobs.append(pic)
                elif "text/html" in data and "dataframe" in _text(data["text/html"]):
                    table = html_table(_text(data["text/html"]))
                    if table:
                        items.append(table)
                    elif "text/plain" in data:
                        items.append({"type": "text", "text": _text(data["text/plain"])})
                elif "text/latex" in data:
                    latex = _text(data["text/latex"]).strip().strip("$").strip()
                    items.append({"type": "latex", "latex": latex})
                elif "text/html" in data:
                    item = html_output(_text(data["text/html"]))
                    if item:
                        items.append(item)
                    elif "text/plain" in data and not OBJECT_REPR.match(_text(data["text/plain"]).strip()):
                        items.append({"type": "text", "text": _text(data["text/plain"])})
                elif "text/plain" in data:
                    text = _text(data["text/plain"])
                    if kind == "execute_result" and MPL_REPR.match(text.strip()):
                        continue  # the value of plt.plot(...) / plt.xlabel(...) as the cell's last line
                    items.append({"type": "text", "text": text})
        return items, blobs, special

    def _measurement(self, spec: Dict[str, Any], label: Optional[str], caption: str) -> None:
        """Write a measurement_table() output as a ::: measurement directive (a pipe table with roles, sign-off
        values and the caption).
        """
        columns = [str(c) for c in spec.get("columns") or []]
        rows = [[("" if v is None else str(v)) for v in r] for r in spec.get("rows") or []]
        values = {"roles": " ".join(spec.get("roles") or [])}
        for key in ("mode", "tested_by", "date", "equipment"):
            if spec.get(key):
                values[key] = str(spec[key])
        lines = ["::: measurement %s" % format_attrs(label, values=values),
                 "| " + " | ".join(_md_escape_cell(c) or " " for c in columns) + " |",
                 "|" + "|".join(" --- " for _ in columns) + "|"]
        for r in rows:
            r = r + [""] * (len(columns) - len(r))
            lines.append("| " + " | ".join(_md_escape_cell(v) or " " for v in r[:len(columns)]) + " |")
        if caption:
            lines += ["", caption]
        lines.append(":::")
        self.parts.append("\n".join(lines))

    def _sheet(self, spec: Dict[str, Any], label: Optional[str], caption: str) -> None:
        """Write a sheet() output as a ::: sheet directive, storing the workbook in the bundle (Excel;
        out of scope).
        """
        rel = str(spec.get("path") or "")
        full = os.path.normpath(os.path.join(self.dir, rel))
        if not os.path.isfile(full):
            self.warnings.append("workbook %s not found next to the notebook" % rel)
            return
        with open(full, "rb") as fh:
            data = fh.read()
        try:
            wid = self.bundle.add_workbook(data, os.path.basename(full))
        except Exception as exc:  # not an .xlsx
            self.warnings.append("workbook %s: %s" % (rel, exc))
            return
        values = {"src": "workbook:" + wid}
        if spec.get("range"):
            values["range"] = str(spec["range"])
        if spec.get("chart"):
            values["as"] = "image"
            values["chart"] = str(spec["chart"])
            self._excel_charts(wid)
        elif spec.get("as") == "image":
            values["as"] = "image"
        lines = ["::: sheet %s" % format_attrs(label, values=values)] + ([caption] if caption else []) + [":::"]
        self.parts.append("\n".join(lines))

    def _grid(self, spec: Dict[str, Any], label: Optional[str], caption: str, index: int) -> None:
        """Write a figure_grid() output as a ::: grid directive: the pictures (stored in the bundle) with their
        sub-captions, the number of columns, the cell's label and caption.
        """
        pics = []
        for k, im in enumerate(spec.get("images") or []):
            if im.get("path"):
                asset = self._picture(str(im["path"]), {})
            elif im.get("data"):
                data = base64.b64decode(im["data"])
                fmt = "jpeg" if im.get("format") == "jpeg" else "png"
                key = "grid:" + hashlib.sha1(data).hexdigest()
                if key not in self._assets:
                    self._assets[key] = self.bundle.assets.add(data, "figure-%d.%s" % (k + 1, fmt), "image/" + fmt,
                                                               "picture")
                asset = "asset:" + self._assets[key]
            else:
                asset = None
            if asset:
                pics.append("![%s](%s)" % (_md_text(im.get("caption") or ""), asset))
        if not pics:
            self.warnings.append("cell %d: the picture grid has no pictures" % (index + 1))
            return
        if label and not label.startswith("fig:"):
            self.warnings.append("cell %d: a picture grid is a figure: its label should start with fig:" % (index + 1))
        cols = max(1, min(6, int(spec.get("cols") or 2)))
        head = "::: grid %s" % format_attrs(label, values={"cols": str(cols)})
        lines = [head, " ".join(pics)] + (["", caption] if caption else []) + [":::"]
        self.parts.append("\n".join(lines))

    def _table(self, spec: Dict[str, Any], label: Optional[str], caption: str) -> None:
        """Write a table() output as a ::: table directive (a pipe table and the caption)."""
        columns = [str(c) for c in spec.get("columns") or []]
        if not columns:
            return
        lines = ["::: table %s" % format_attrs(label) if label else "::: table",
                 "| " + " | ".join(_md_text(c) or " " for c in columns) + " |",
                 "|" + "|".join(" --- " for _ in columns) + "|"]
        for r in spec.get("rows") or []:
            r = [("" if v is None else str(v)) for v in r] + [""] * (len(columns) - len(r))
            lines.append("| " + " | ".join(_md_text(v) or " " for v in r[:len(columns)]) + " |")
        if caption:
            lines += ["", caption]
        lines.append(":::")
        self.parts.append("\n".join(lines))

    def _collect_aliases(self, cells: List[Dict[str, Any]]) -> None:
        """Sub-figure labels of picture grids: ``fig:front`` -> ``fig:board.a``."""
        for index, cell in enumerate(cells):
            if cell.get("cell_type") != "code":
                continue
            opts, _ = cell_options(_text(cell.get("source")))
            label = opts.get("label") or ""
            for out in cell.get("outputs") or []:
                spec = (out.get("data") or {}).get(GRID_MIME)
                if not isinstance(spec, dict):
                    continue
                for k, im in enumerate(spec.get("images") or []):
                    sub = im.get("label")
                    if not sub:
                        continue
                    if not is_label(label):
                        self.warnings.append("cell %d: the sub-figure label %s needs a label for the whole grid "
                                             "(#| label: fig:...)" % (index + 1, sub))
                    elif sub in self.aliases:
                        self.warnings.append("the sub-figure label %s is used twice" % sub)
                    else:
                        self.aliases[sub] = "%s.%s" % (label, chr(97 + k))
                break

    def _excel_charts(self, wid: str) -> None:
        """Have Excel draw the charts of an .xlsx workbook as pictures, once, if Excel is installed (out of
        scope).
        """
        from pyreport import sheets as SH
        from pyreport.app import workbooks as W

        w = self.bundle.workbooks[wid]
        if w.ext != "xlsx" or W.has_chart_images(self.bundle, wid) or not SH.xlsx_has_charts(w.data):
            return
        try:
            from pyreport.export.excel_charts import excel_available, export_in_helper

            if excel_available():
                W.store_chart_images(self.bundle, wid, w.data, export_in_helper(w.data))
        except Exception as exc:  # Excel failed: the export log says the chart has no picture
            self.warnings.append("Excel could not draw the charts of %s: %s" % (w.name, exc))

    def code_cell(self, cell: Dict[str, Any], index: int) -> None:
        """Add a code cell. Skipped with #| export: false or the tag remove-cell. nbreport outputs (measurement
        table, grid, table, sheet) become directives with the cell's label and caption. Otherwise the code
        becomes a fenced block with the label (or a generated id), show and caption, and the stored outputs
        go into the bundle under that id; cells without outputs are left out unless #| show: code.
        """
        from pyreport.kernel.session import code_hash
        from pyreport.persistence.bundle import Outputs

        opts, code = cell_options(_text(cell.get("source")))
        if opts.get("export", "").lower() in ("false", "no", "0") or \
                "remove-cell" in ((cell.get("metadata") or {}).get("tags") or []):
            return
        label = opts.get("label") or None
        if label and not is_label(label):
            self.warnings.append("cell %d: %r is not a label (fig:..., tbl:..., code:...)" % (index + 1, label))
            label = None
        if label and label in self._labels:
            # the outputs are stored under the label: a second cell with it would take the first one's place
            first = self._labels[label] + 1
            self.warnings.append("cell %d: the label %s is already used by cell %d; this cell is exported without "
                                 "it (its caption is not numbered), and references go to cell %d"
                                 % (index + 1, label, first, first))
            label = None
        caption = opts.get("caption", "")
        show = opts.get("show") or None
        if show and show not in SHOW:
            self.warnings.append("cell %d: show must be one of %s" % (index + 1, ", ".join(SHOW)))
            show = None
        items, blobs, special = self._outputs(cell)
        if label and (special or items or show in ("code", "code+output")) and show != "none":
            self._labels[label] = index
        if special:
            for k, s in enumerate(special):
                lab = label if k == 0 else None
                cap = caption if k == 0 else ""
                if s["kind"] == "measurement":
                    self._measurement(s["data"], lab, cap)
                elif s["kind"] == "grid":
                    self._grid(s["data"], lab, cap, index)
                elif s["kind"] == "table":
                    self._table(s["data"], lab, cap)
                else:
                    self._sheet(s["data"], lab, cap)
            return
        if show == "none":
            return
        if not items and show not in ("code", "code+output"):
            if label:
                self.warnings.append("cell %d: %s has no output to export (run the cell and save the notebook); "
                                     "references to it will not work" % (index + 1, label))
            return  # setup code: imports, loading data
        bid = label or _cell_id(cell, index)
        values: Dict[str, str] = {}
        if show:
            values["show"] = show
        if caption:
            values["caption"] = caption
        fence = "```"
        while fence in code:
            fence += "`"
        self.parts.append("%spython %s\n%s\n%s" % (fence, format_attrs(bid, values=values), code, fence))
        if items:
            self.bundle.outputs[bid] = Outputs({"items": items, "count": cell.get("execution_count"),
                                                "status": "error" if any(i["type"] == "error" for i in items) else "ok",
                                                "code_hash": code_hash(code)}, blobs)

    # ------------------------------------------------------------ all
    def convert(self) -> Converted:
        """Convert the whole notebook: front matter from the first raw cell, then every cell, then the
        reference list (references.load) and, if there are citations or ::: bibliography, the bibliography
        with its heading. Returns Converted.
        """
        from pyreport.model.document import ReportDocument

        nb = read_notebook(self.path)
        cells = nb["cells"]
        self._collect_aliases(cells)
        for index, cell in enumerate(cells):
            kind = cell.get("cell_type")
            if kind == "raw":
                text = _text(cell.get("source")).strip()
                if text.startswith("---") and self.front is None and not self.parts:
                    self.front = text if text.rstrip().endswith("---") and text.count("---") >= 2 else text + "\n---"
                continue
            if kind == "markdown":
                self.markdown_cell(cell, index)
            elif kind == "code":
                self.code_cell(cell, index)
        from . import references

        library, ref_warnings, _files = references.load(front_matter(nb), self.dir)
        self.warnings += ref_warnings
        self.bundle.library = library
        body = "\n\n".join(p for p in self.parts if p.strip())
        markdown = self._parse(body)
        doc = self.bundle.document.doc
        if self._cites(doc) and not BIB_BLOCK.search(body) or BIB_BLOCK.search(body) and self.bibliography_heading:
            body = _with_bibliography(body, self.bibliography_heading)
            markdown = self._parse(body)
        meta = self.bundle.document.meta
        for key in ("references", "bibliography"):
            meta.pop(key, None)  # not a document field
        return Converted(self.bundle, markdown, self.warnings)

    def _parse(self, body: str) -> str:
        """Parse front matter + body as PyReport Markdown into the bundle's document
        (ReportDocument.from_markdown); NotebookError if it can't be read.
        """
        from pyreport.model.document import ReportDocument

        markdown = ((self.front + "\n\n") if self.front else "") + body + "\n"
        try:
            self.bundle.document, warnings = ReportDocument.from_markdown(markdown, self.bundle.document.id)
        except Exception as exc:
            raise NotebookError("the notebook's text could not be read as PyReport Markdown: %s" % exc) from None
        self._parse_warnings = warnings
        return markdown

    @staticmethod
    def _cites(doc: Dict[str, Any]) -> bool:
        """True if the document contains a citation."""
        from pyreport.model import schema as S

        return any(n["type"] == "citation" for b in doc.get("content") or [] for n in S.walk(b))


def convert(nb_path: str, bibliography_heading: Optional[str] = "References") -> Converted:
    """The notebook as a PyReport bundle (document, pictures, outputs, workbooks, reference list).

    *bibliography_heading* is written in front of the reference list when the
    notebook has no heading there (None: no heading)."""
    c = _Converter(nb_path, bibliography_heading)
    out = c.convert()
    out.warnings += c._parse_warnings
    return out


def html_table(html: str) -> Optional[Dict[str, Any]]:
    """A pandas DataFrame's HTML output as a PyReport table item (columns, index, rows)."""
    try:
        from lxml import html as lh
    except ImportError:
        return None
    try:
        root = lh.fromstring(html)
    except Exception:
        return None
    table = root if root.tag == "table" else next(iter(root.iter("table")), None)
    if table is None:
        return None
    head = table.find("thead")
    header_rows = head.findall("tr") if head is not None else []
    body = table.find("tbody")
    body_rows = body.findall("tr") if body is not None else [r for r in table.findall("tr") if r not in header_rows]
    if not header_rows:
        return None
    cols = [c.text_content().strip() for c in header_rows[0] if c.tag in ("th", "td")]
    columns = cols[1:] if cols and cols[0] == "" else cols
    index, rows = [], []
    for tr in body_rows:
        cells = [c for c in tr if c.tag in ("th", "td")]
        if not cells:
            continue
        has_index = cells[0].tag == "th"
        index.append(cells[0].text_content().strip() if has_index else str(len(index)))
        rows.append([c.text_content().strip() for c in (cells[1:] if has_index else cells)])
    if any(len(r) != len(columns) for r in rows):
        return None  # multi-level headers and similar: shown as text instead
    # a default index (0, 1, 2 … without a name) is not shown, as table() doesn't show it
    show_index = not (cols and cols[0] == "" and index == [str(k) for k in range(len(index))])
    return {"type": "table", "columns": columns, "index": index, "rows": rows, "shape": [len(rows), len(columns)],
            "truncated": False, "show_index": show_index}


_HTML_BLOCKS = {"p", "div", "h1", "h2", "h3", "h4", "h5", "h6", "li", "tr", "pre", "blockquote", "ul", "ol",
                "table", "section", "article", "header", "footer", "dl", "dt", "dd", "figure", "figcaption"}
_HTML_MARKS = {"b": "bold", "strong": "bold", "i": "italic", "em": "italic", "code": "code", "tt": "code",
               "kbd": "code", "s": "strike", "del": "strike", "strike": "strike", "u": "underline",
               "mark": "highlight"}


def html_paragraphs(html: str) -> List[List[Dict[str, Any]]]:
    """HTML output (not a table) as paragraphs of PyReport inline nodes: block elements (p, div, li, headings
    ...) and <br> start a new paragraph; b/strong, i/em, code, u, s, mark and links keep their
    formatting; scripts and styles are left out.
    """
    from lxml import html as lh

    from pyreport.model import schema as S

    try:
        root = lh.fragment_fromstring(html, create_parent="div")
    except Exception:
        return []
    paras: List[List[Dict[str, Any]]] = [[]]

    def new_para():
        """Start a new paragraph (unless the current one is still empty)."""
        if paras[-1]:
            paras.append([])

    def add(text, marks):
        """Add text with *marks* to the current paragraph, white space collapsed as a browser shows it."""
        text = re.sub(r"\s+", " ", text or "")
        if not text:
            return
        if not paras[-1]:
            text = text.lstrip()
            if not text:
                return
        n = S.text(text)
        if marks:
            n["marks"] = [dict(m) for m in marks]
        paras[-1].append(n)

    def visit(e, marks):
        """Add an element's text and its children's, with the formatting its tag adds."""
        tag = e.tag.lower() if isinstance(e.tag, str) else ""
        skip = tag in ("script", "style", "head", "title", "template") or not tag
        if not skip:
            if tag in _HTML_BLOCKS:
                new_para()
            if tag == "br":
                new_para()
            inner = list(marks)
            kind = _HTML_MARKS.get(tag)
            if kind and all(m["type"] != kind for m in inner):
                inner.append({"type": kind})
            if tag == "a" and e.get("href"):
                inner.append({"type": "link", "attrs": {"href": e.get("href"), "title": e.get("title")}})
            add(e.text, inner)
            for c in e:
                visit(c, inner)
            if tag in _HTML_BLOCKS:
                new_para()
        add(e.tail, marks)

    add(root.text, [])
    for c in root:
        visit(c, [])
    out = []
    for p in paras:
        while p and p[-1]["type"] == "text" and not p[-1]["text"].strip():
            p.pop()
        if p:
            p[-1]["text"] = p[-1]["text"].rstrip()
            out.append(S.normalize_inlines(p))
    return [p for p in out if p]


def html_output(html: str) -> Optional[Dict[str, Any]]:
    """Rich HTML output that is not a DataFrame (IPython.display.HTML, a Styler, an object's _repr_html_) as a
    PyReport output item: its table as a table, else its text as paragraphs (``{"type": "text", "text",
    "paragraphs"}``; the text alone for anything that only reads text). None if it has no text.
    """
    if re.search(r"<table\b", html, re.I):
        table = html_table(html)
        if table:
            return table
    paras = html_paragraphs(html)
    if not paras:
        return None
    text = "\n".join("".join(n.get("text", "") for n in p) for p in paras) + "\n"
    return {"type": "text", "text": text, "paragraphs": paras}
