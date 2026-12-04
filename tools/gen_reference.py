"""Build docs/REFERENCE.md: every module, class and function of nbreport, the parts of PyReport it uses, and
the VS Code extension, with signatures, what each does (its docstring) and where it is called from.

Run it from anywhere after changing code:

    python tools/gen_reference.py            # writes docs/REFERENCE.md next to this folder
    python tools/gen_reference.py --check    # lists functions without a description (exit code 1 if any)

Only the standard library is used. The descriptions come from the code itself (Python docstrings, the
``/** ... */`` or ``//`` comment right above a JavaScript function), so the reference stays right when the code
changes: change the docstring, run this again.

"Called from" is found by name: a call ``foo(...)`` or ``x.foo(...)`` counts for every function named ``foo`` in
the scope. Calls made only through a variable or a callback (markdown-it rules, VS Code events) are not seen;
the docstrings say where those are registered.
"""

from __future__ import annotations

import argparse
import ast
import os
import re
import sys
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

KIT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = os.path.join(KIT, "python")

# (title, folder, files): the modules in the reference, in reading order
SECTIONS: List[Tuple[str, str, List[str]]] = [
    ("nbreport: what a notebook imports", "nbreport/nbreport", ["__init__.py", "inputs.py", "figures.py"]),
    ("nbreport: notebook to Word", "nbreport/nbreport", ["convert.py", "references.py", "export.py"]),
    ("nbreport: templates from Word", "nbreport/nbreport", ["wordtemplate.py"]),
    ("nbreport: report folders and the command line", "nbreport/nbreport",
     ["files.py", "template.py", "tour.py", "testsuite.py", "testsuite_cases.py", "vsix.py", "__main__.py"]),
    ("PyReport: the document model", "pyreport/pyreport/model",
     ["schema.py", "attrs.py", "markdown_in.py", "markdown_out.py", "document.py", "structure.py", "fields.py",
      "bibtex.py", "measure.py"]),
    ("PyReport: Word export", "pyreport/pyreport/export",
     ["profile.py", "docx_writer.py", "sample_template.py", "word_pdf.py", "helper.py"]),
    ("PyReport: report files and pictures", "pyreport/pyreport", ["persistence/bundle.py", "pictures.py"]),
    ("VS Code extension", "nbreport/vscode-extension", ["numbering.js", "extension.js", "renderer.js"]),
]
OUT_OF_SCOPE = [
    ("pyreport/sheets.py, pyreport/app/workbooks.py, pyreport/export/excel_charts.py",
     "Excel and PySheet ranges and charts (`sheet()`, `read_range()`); to be replaced by xlwings"),
    ("pyreport/gui/*, pyreport/kernel/*, pyreport/app/* (other than workbooks), shared/pyshared/*",
     "the PyReport desktop application. nbreport uses only `AnnotateDialog` (the picture annotation window, "
     "`python -m nbreport annotate`) and `kernel.session.code_hash` (a hash of a cell's code)"),
]


@dataclass
class Func:
    module: str             # "nbreport.convert" or "numbering.js"
    qualname: str           # "export" or "DocxWriter.fill_fields"
    signature: str
    doc: str
    line: int
    kind: str = "function"  # function | class | method
    calls: List[str] = field(default_factory=list)

    @property
    def name(self) -> str:
        return self.qualname.rsplit(".", 1)[-1]

    @property
    def anchor(self) -> str:
        return re.sub(r"[^a-z0-9]+", "-", ("%s-%s" % (self.module, self.qualname)).lower()).strip("-")


@dataclass
class Module:
    name: str
    path: str
    doc: str
    funcs: List[Func]


# ----------------------------------------------------------------------- Python

def _sig(node: ast.AST, src: str) -> str:
    if isinstance(node, ast.ClassDef):
        bases = ", ".join(ast.unparse(b) for b in node.bases)
        return "class %s%s" % (node.name, "(%s)" % bases if bases else "")
    args = ast.unparse(node.args)
    ret = " -> " + ast.unparse(node.returns) if node.returns is not None else ""
    return "%s(%s)%s" % (node.name, args, ret)


def _calls(node: ast.AST) -> List[str]:
    out = set()
    for n in ast.walk(node):
        if isinstance(n, ast.Call):
            f = n.func
            if isinstance(f, ast.Name):
                out.add(f.id)
            elif isinstance(f, ast.Attribute):
                out.add(f.attr)
    return sorted(out)


def python_module(path: str, name: str) -> Module:
    src = open(path, encoding="utf-8").read()
    tree = ast.parse(src)
    funcs: List[Func] = []

    def visit(body, prefix: str, in_class: bool):
        for node in body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                q = prefix + node.name
                funcs.append(Func(name, q, _sig(node, src), ast.get_docstring(node) or "", node.lineno,
                                  "method" if in_class else "function", _calls(node)))
                visit(node.body, q + ".", False)          # nested functions
            elif isinstance(node, ast.ClassDef):
                q = prefix + node.name
                funcs.append(Func(name, q, _sig(node, src), ast.get_docstring(node) or "", node.lineno, "class",
                                  []))
                visit(node.body, q + ".", True)

    visit(tree.body, "", False)
    return Module(name, path, ast.get_docstring(tree) or "", funcs)


# ----------------------------------------------------------------------- JavaScript

JS_FUNC = re.compile(r"^(?P<indent>[ \t]*)(?:export\s+)?(?:async\s+)?function\s+(?P<name>[A-Za-z_$][\w$]*)\s*"
                     r"\((?P<args>[^)]*)\)")
JS_ARROW = re.compile(r"^(?P<indent>[ \t]*)(?:const|let)\s+(?P<name>[A-Za-z_$][\w$]*)\s*=\s*(?:async\s+)?"
                      r"(?:\((?P<args>[^)]*)\)|(?P<arg>[A-Za-z_$][\w$]*))\s*=>")
JS_CLASS = re.compile(r"^(?P<indent>[ \t]*)class\s+(?P<name>[A-Za-z_$][\w$]*)(?:\s+extends\s+(?P<base>[\w.$]+))?")
JS_METHOD = re.compile(r"^(?P<indent>[ \t]+)(?:async\s+)?(?:static\s+)?(?P<name>[A-Za-z_$][\w$]*)\s*\((?P<args>[^)]*)\)"
                       r"\s*\{")
JS_KEYWORDS = {"if", "for", "while", "switch", "catch", "function", "return", "else"}


def _js_comment(lines: List[str], i: int) -> str:
    """The comment block right above line i: /** ... */ or // lines."""
    j = i - 1
    if j >= 0 and lines[j].strip().endswith("*/"):
        block = []
        while j >= 0:
            block.insert(0, lines[j])
            if lines[j].strip().startswith("/*"):
                break
            j -= 1
        text = "\n".join(block)
        text = re.sub(r"^\s*/\*\*?|\*/\s*$", "", text.strip())
        return "\n".join(re.sub(r"^\s*\* ?", "", ln) for ln in text.splitlines()).strip()
    block = []
    while j >= 0 and lines[j].strip().startswith("//"):
        block.insert(0, lines[j].strip()[2:].strip())
        j -= 1
    return "\n".join(block).strip()


def _js_blank(text: str) -> str:
    """The source with comments, strings and template literals blanked (same length), so braces and calls inside
    them are not counted."""
    out = list(text)
    pat = re.compile(r"//[^\n]*|/\*.*?\*/|\"(?:\\.|[^\"\\\n])*\"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\])*`", re.S)
    for m in pat.finditer(text):
        for k in range(m.start(), m.end()):
            if out[k] != "\n":
                out[k] = " "
    return "".join(out)


def _js_end(clean: str, start: int) -> int:
    """The end of the function that starts at *start*: after its matching closing brace (or the end of the line
    for an arrow function without braces)."""
    line_end = clean.find("\n", start)
    line_end = len(clean) if line_end < 0 else line_end
    head = clean[start:line_end]
    if "=>" in head and "{" not in head.split("=>", 1)[1]:
        return line_end
    depth, k = 0, clean.find("{", start)
    if k < 0:
        return line_end
    while k < len(clean):
        c = clean[k]
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return k + 1
        k += 1
    return len(clean)


def js_module(path: str, name: str) -> Module:
    lines = open(path, encoding="utf-8").read().splitlines()
    head = []
    for ln in lines:
        if not ln.startswith("//"):
            break
        head.append(ln[2:].strip())
    funcs: List[Func] = []
    cls: Optional[Tuple[str, int]] = None        # (name, indent) of the class we are in
    starts: List[Tuple[int, Func]] = []
    for i, ln in enumerate(lines):
        indent = len(ln) - len(ln.lstrip())
        if cls and ln.strip() == "}" and indent == cls[1]:
            cls = None
            continue
        m = JS_CLASS.match(ln)
        if m:
            q = m.group("name")
            f = Func(name, q, "class %s%s" % (q, " extends " + m.group("base") if m.group("base") else ""),
                     _js_comment(lines, i), i + 1, "class")
            funcs.append(f)
            cls = (q, len(m.group("indent")))
            continue
        m = JS_FUNC.match(ln) or JS_ARROW.match(ln)
        if m and len(m.group("indent")) <= 2 and not cls:   # top-level functions and their direct helpers
            args = m.groupdict().get("args") or m.groupdict().get("arg") or ""
            q = m.group("name")
            f = Func(name, q, "%s(%s)" % (q, " ".join(args.split())), _js_comment(lines, i), i + 1,
                     "function")
            funcs.append(f)
            starts.append((i, f))
            continue
        if cls:
            m = JS_METHOD.match(ln)
            if m and m.group("name") not in JS_KEYWORDS and len(m.group("indent")) == cls[1] + 2:
                q = "%s.%s" % (cls[0], m.group("name"))
                f = Func(name, q, "%s(%s)" % (m.group("name"), " ".join(m.group("args").split())),
                         _js_comment(lines, i), i + 1, "method")
                funcs.append(f)
                starts.append((i, f))
    # calls: the function's own text, from its line to its closing brace
    text = "\n".join(lines)
    offsets = [0]
    for ln in lines:
        offsets.append(offsets[-1] + len(ln) + 1)
    clean = _js_blank(text)
    spans = [(offsets[i], _js_end(clean, offsets[i]), f) for i, f in starts]
    for a, b, f in spans:
        body = list(clean[a:b])
        for a2, b2, g in spans:          # calls inside nested helpers belong to the helpers
            if g is not f and a < a2 < b:
                for k in range(a2 - a, min(b2, b) - a):
                    if body[k] != "\n":
                        body[k] = " "
        body = "".join(body)
        body = body.split("\n", 1)[1] if "\n" in body else ""   # not the function's own name
        f.calls = sorted(set(re.findall(r"\b([A-Za-z_$][\w$]*)\s*\(", body)) - JS_KEYWORDS)
    return Module(name, path, "\n".join(head).strip(), funcs)


# ----------------------------------------------------------------------- output

def load() -> List[Tuple[str, List[Module]]]:
    out = []
    for title, folder, files in SECTIONS:
        mods = []
        for f in files:
            base = os.path.join(PY, folder, f)
            path = base if os.path.isfile(base) else base + ".txt"   # the mail-safe kit ships .js as .js.txt
            if not os.path.isfile(path):
                continue
            if f.endswith(".js"):
                mods.append(js_module(path, f))
            else:
                parts = folder.replace("/", ".").split(".")
                pkg = ".".join(parts[1:]) if parts[0] in ("nbreport", "pyreport") else ".".join(parts)
                mod = pkg + "." + f[:-3].replace("/", ".")
                mods.append(python_module(path, mod.replace(".__init__", "")))
        out.append((title, mods))
    return out


def _mod_anchor(name: str) -> str:
    """The anchor of a module's section (an explicit <a id>, so links work in any Markdown viewer)."""
    return "mod-" + re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def first_paragraph(doc: str) -> str:
    return doc.strip().split("\n\n")[0].replace("\n", " ").strip()


def _md_text(text: str) -> str:
    """A docstring as Markdown: keep paragraphs and indented examples."""
    out, code = [], False
    for ln in text.splitlines():
        if ln.startswith("    ") and not code and (not out or not out[-1].strip()):
            out.append("```text")
            code = True
        elif code and ln.strip() and not ln.startswith("    "):
            out.append("```")
            code = False
        out.append(ln[4:] if code else ln)
    if code:
        out.append("```")
    return "\n".join(out).strip()


def render(sections) -> str:
    allf: List[Func] = [f for _t, mods in sections for m in mods for f in m.funcs]
    by_name: Dict[str, List[Func]] = {}
    for f in allf:
        if f.kind != "class":
            by_name.setdefault(f.name, []).append(f)
    callers: Dict[int, List[Func]] = {}
    for f in allf:
        for c in f.calls:
            for target in by_name.get(c, []):
                if target is f or target.module.endswith(".js") != f.module.endswith(".js"):
                    continue
                # JavaScript files only call into their own file and numbering.js (required by extension.js);
                # extension.js and renderer.js talk through messages
                if target.module.endswith(".js") and target.module not in (f.module, "numbering.js"):
                    continue
                if True:
                    callers.setdefault(id(target), []).append(f)
    n_doc = sum(1 for f in allf if f.doc)
    lines = ["# nbreport code reference", "",
             "Every module, class and function of nbreport, the parts of PyReport it uses, and the VS Code "
             "extension. **Generated** by `tools/gen_reference.py` from the code's docstrings and comments: "
             "don't edit this file, change the docstring and run the script again.", "",
             "How the parts work together is in [ARCHITECTURE.md](ARCHITECTURE.md).", "",
             "%d modules, %d classes and functions (%d described)." % (
                 sum(len(m) for _t, m in sections), len(allf), n_doc), "",
             "Names starting with `_` are internal to their module. *Called from* is found by name, so a common "
             "name (`run`, `update`) may list callers of another function with the same name; callbacks "
             "(markdown-it rules, VS Code events, `atexit`) are registered rather than called, and their "
             "docstrings say where.", "", "## Contents", ""]
    for title, mods in sections:
        lines.append("- **%s**: %s" % (title, ", ".join("[`%s`](#%s)" % (m.name, _mod_anchor(m.name)) for m in mods)))
    lines.append("- [Not covered](#not-covered)")
    for title, mods in sections:
        lines += ["", "---", "", "## " + title]
        for m in mods:
            rel = os.path.relpath(m.path, KIT).replace(os.sep, "/").replace(".js.txt", ".js")
            lines += ["", '<a id="%s"></a>' % _mod_anchor(m.name), "", "### %s" % m.name, "", "`%s`" % rel, ""]
            if m.doc:
                lines += [_md_text(m.doc), ""]
            public = [f for f in m.funcs]
            if not public:
                lines.append("*(no functions)*")
                continue
            lines.append("| Name | What it does |")
            lines.append("|---|---|")
            for f in public:
                summary = first_paragraph(f.doc) or "*(no description)*"
                lines.append("| [`%s`](#%s) | %s |" % (f.qualname, f.anchor, summary.replace("|", "\\|")))
            for f in public:
                lines += ["", '<a id="%s"></a>' % f.anchor, "",
                          "#### `%s`" % f.qualname, "", "```%s" % ("js" if f.module.endswith(".js") else "python"),
                          f.signature, "```", ""]
                lines.append(_md_text(f.doc) if f.doc else "*(no description)*")
                cs = callers.get(id(f), [])
                if cs:
                    seen, shown = set(), []
                    for c in cs:
                        key = (c.module, c.qualname)
                        if key not in seen:
                            seen.add(key)
                            shown.append("[`%s%s`](#%s)" % ("" if c.module == f.module else c.module + ".",
                                                           c.qualname, c.anchor))
                    lines += ["", "*Called from:* " + ", ".join(shown)]
                lines.append("")
                lines.append("<sub>line %d</sub>" % f.line)
    lines += ["", "---", "", "## Not covered", ""]
    for what, why in OUT_OF_SCOPE:
        lines.append("- `%s`: %s." % (what, why) if not what.startswith("`") else "- %s: %s." % (what, why))
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", default=os.path.join(KIT, "docs", "REFERENCE.md"))
    ap.add_argument("--check", action="store_true", help="list the functions without a description")
    a = ap.parse_args(argv)
    sections = load()
    if a.check:
        missing = [(m.path, f) for _t, mods in sections for m in mods for f in m.funcs if not f.doc]
        for path, f in missing:
            print("%s:%d  %s" % (os.path.relpath(path, KIT), f.line, f.qualname))
        print("%d without a description" % len(missing), file=sys.stderr)
        return 1 if missing else 0
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    with open(a.out, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(render(sections))
    print("wrote", a.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
