"""Template profiles: how a Word template is filled (SPEC §10.2), and the template inspector.

A profile is a JSON file (``<name>.json``) kept in the profiles folder
(``<user data>/templates``), usually next to a copy of nothing: it points at
the template where it lives (company templates usually sit on a share)::

    {
      "name": "company-report",
      "template": "C:/Templates/Company Report.dotx",
      "body": {"content_control_tag": "body"},
      "fields": {"title": {"content_control_tag": "Title", "required": true}, ...},
      "revision_table": {"table_tag": "RevHistory", "columns": ["rev", "date", "text"]},
      "styles": {"heading": ["Heading 1", ...], "body": "Body Text", "caption": "Caption",
                 "code": "Code", "table": "Table Grid", "quote": "Quote", "bibliography": "Bibliography"},
      "numbering": {"fig": "Figure {n}", "tbl": "Table {n}", "eq": "({n})", "code": "Listing {n}",
                    "chapters": false},
      "csl": null,
      "code_default": "output",
      "table_caption": "above",
      "bibliography_heading": "References"
    }
"""

from __future__ import annotations

import copy
import io
import json
import os
import re
import zipfile
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from lxml import etree

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
NS = {"w": W}
TEMPLATE_CT = "application/vnd.ms-word.template.macroEnabledTemplate.main+xml"
DOTX_CT = "application/vnd.openxmlformats-officedocument.wordprocessingml.template.main+xml"
DOCM_CT = "application/vnd.ms-word.document.macroEnabled.main+xml"
DOCX_CT = "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"

DEFAULT_STYLES = {
    "heading": ["Heading 1", "Heading 2", "Heading 3", "Heading 4", "Heading 5", "Heading 6"],
    "body": "Normal", "caption": "Caption", "code": "Code", "table": "Table Grid", "quote": "Quote",
    "bibliography": "Bibliography", "list_paragraph": "List Paragraph", "title": "Title",
}
DEFAULT_NUMBERING = {"fig": "Figure {n}", "tbl": "Table {n}", "eq": "({n})", "code": "Listing {n}", "chapters": False}
# front matter keys PyReport knows, with the names templates commonly use for them
KNOWN_FIELDS = {
    "title": ["title", "documenttitle", "doctitle"],
    "subtitle": ["subtitle"],
    "docno": ["docno", "documentnumber", "docnumber", "documentno", "number", "docid"],
    "revision": ["revision", "rev", "version"],
    "author": ["author", "preparedby", "prepared"],
    "approver": ["approver", "approvedby", "approved"],
    "date": ["date", "issuedate", "documentdate"],
}
# placeholders / fields that mean a table of contents or a list (not a value): name -> (what, TOC instruction)
_TOC = 'TOC \\o "1-3" \\h \\z \\u'
_LOF = 'TOC \\h \\z \\c "Figure"'
_LOT = 'TOC \\h \\z \\c "Table"'
LIST_FIELDS = {
    "toc": ("contents", _TOC), "contents": ("contents", _TOC), "tableofcontents": ("contents", _TOC),
    "listofcontents": ("contents", _TOC), "inhalt": ("contents", _TOC), "indhold": ("contents", _TOC),
    "indholdsfortegnelse": ("contents", _TOC),
    "listoffigures": ("list of figures", _LOF), "figures": ("list of figures", _LOF),
    "tableoffigures": ("list of figures", _LOF), "lof": ("list of figures", _LOF),
    "figurliste": ("list of figures", _LOF), "figurfortegnelse": ("list of figures", _LOF),
    "listoftables": ("list of tables", _LOT), "tables": ("list of tables", _LOT), "lot": ("list of tables", _LOT),
    "tableoftables": ("list of tables", _LOT), "tabelliste": ("list of tables", _LOT),
    "tabelfortegnelse": ("list of tables", _LOT),
}


def list_field(name: str):
    """(what, TOC instruction) if *name* ("toc", "List of figures", "table-of-contents" ...) means a list, else None."""
    return LIST_FIELDS.get(re.sub(r"[^a-z0-9]", "", str(name or "").lower()))


CORE_PROPERTIES = ("title", "subject", "author", "keywords", "category", "comments", "last_modified_by")


class ProfileError(ValueError):
    """A template profile can't be read or is incomplete (no name or template, bad fields)."""
    pass


@dataclass
class Profile:
    """A template profile: how a Word template is filled. *template*: the .docx/.dotx (relative to the profile
    file); *body*: where the report text goes (content control tag/title); *fields*: front-matter key -> where
    its value goes (content_control_tag/title, document_property, required); *revision_table*: the table for
    revisions:; *styles*: Word styles for body text, captions, code, tables ...; *numbering*: caption words and
    patterns (fig, tbl, eq, code, sec, appendix) and chapter numbering; *code_default*: what code cells show by
    default; *table_caption*: above/below; *bibliography_heading*: the heading before the reference list (None:
    none). Stored as <profiles>/<name>.json.
    """
    name: str
    template: str
    body: Dict[str, str] = field(default_factory=lambda: {"content_control_tag": "body"})
    fields: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    revision_table: Optional[Dict[str, Any]] = None
    styles: Dict[str, Any] = field(default_factory=lambda: copy.deepcopy(DEFAULT_STYLES))
    numbering: Dict[str, Any] = field(default_factory=lambda: dict(DEFAULT_NUMBERING))
    csl: Optional[str] = None
    code_default: str = "output"
    table_caption: str = "above"
    bibliography_heading: Optional[str] = "References"
    path: Optional[str] = None  # where the profile JSON lives

    # ------------------------------------------------------------ files
    @classmethod
    def from_dict(cls, data: Dict[str, Any], path: Optional[str] = None) -> "Profile":
        """A profile from its JSON data, with default styles and numbering filled in; ProfileError if it has no
        name or template or the fields are malformed.
        """
        if not isinstance(data, dict) or not isinstance(data.get("name"), str) or not isinstance(data.get("template"), str):
            raise ProfileError("a profile needs a name and a template")
        styles = copy.deepcopy(DEFAULT_STYLES)
        styles.update(data.get("styles") or {})
        numbering = dict(DEFAULT_NUMBERING)
        numbering.update(data.get("numbering") or {})
        fields = data.get("fields") or {}
        if not isinstance(fields, dict) or not all(isinstance(v, dict) for v in fields.values()):
            raise ProfileError("profile fields must map names to settings")
        p = cls(name=data["name"], template=data["template"], body=dict(data.get("body") or {"content_control_tag": "body"}),
                fields=copy.deepcopy(fields), revision_table=data.get("revision_table"), styles=styles,
                numbering=numbering, csl=data.get("csl"), code_default=data.get("code_default") or "output",
                table_caption=data.get("table_caption") or "above",
                bibliography_heading=data.get("bibliography_heading", "References"), path=path)
        if p.code_default not in ("code+output", "output", "code", "none"):
            raise ProfileError("code_default must be code+output, output, code or none")
        return p

    @classmethod
    def load(cls, path: str) -> "Profile":
        """Read a profile .json file."""
        try:
            with open(path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError) as exc:
            raise ProfileError("cannot read profile %s: %s" % (path, exc)) from None
        return cls.from_dict(data, path)

    def to_dict(self) -> Dict[str, Any]:
        """The profile as JSON data (what save() writes)."""
        return {"name": self.name, "template": self.template, "body": self.body, "fields": self.fields,
                "revision_table": self.revision_table, "styles": self.styles, "numbering": self.numbering,
                "csl": self.csl, "code_default": self.code_default, "table_caption": self.table_caption,
                "bibliography_heading": self.bibliography_heading}

    def save(self, path: Optional[str] = None) -> str:
        """Write the profile as JSON (safely, through a .tmp file) to *path* or where it was loaded from;
        returns the path.
        """
        path = path or self.path
        if not path:
            raise ProfileError("no path for the profile")
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(self.to_dict(), fh, indent=2, ensure_ascii=False)
        os.replace(tmp, path)
        self.path = path
        return path

    def template_path(self) -> str:
        """The template, relative paths resolved against the profile's folder."""
        t = os.path.expandvars(os.path.expanduser(self.template))
        if not os.path.isabs(t) and self.path:
            t = os.path.join(os.path.dirname(self.path), t)
        return os.path.normpath(t)

    def numbering_formats(self) -> Dict[str, str]:
        """The caption formats from *numbering* that structure() understands (fig, tbl, eq, code, sec,
        appendix).
        """
        return {k: v for k, v in self.numbering.items() if k in ("fig", "tbl", "eq", "code", "sec", "appendix") and isinstance(v, str)}


def profiles_dir() -> str:
    r"""The folder with the template profiles: %APPDATA%\PyReport\templates on Windows (created if missing)."""
    from pyreport.app.paths import user_data_dir

    d = os.path.join(user_data_dir(), "templates")
    os.makedirs(d, exist_ok=True)
    return d


def list_profiles(directory: Optional[str] = None) -> List[Profile]:
    """All readable profiles in the folder, sorted by file name (unreadable ones are skipped)."""
    directory = directory or profiles_dir()
    out = []
    if not os.path.isdir(directory):
        return out
    for name in sorted(os.listdir(directory)):
        if name.lower().endswith(".json"):
            try:
                out.append(Profile.load(os.path.join(directory, name)))
            except ProfileError:
                continue
    return out


def find_profile(name: str, directory: Optional[str] = None) -> Optional[Profile]:
    """The profile named *name*, or None."""
    for p in list_profiles(directory):
        if p.name == name:
            return p
    return None


# ----------------------------------------------------------------------- reading templates

def template_bytes_as_docx(path: str) -> bytes:
    """A .dotx/.dotm/.docx as .docx bytes python-docx can open (templates differ only in content type)."""
    with open(path, "rb") as fh:
        data = fh.read()
    src = zipfile.ZipFile(io.BytesIO(data))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for info in src.infolist():
            content = src.read(info.filename)
            if info.filename == "[Content_Types].xml":
                text = content.decode("utf-8")
                for ct in (DOTX_CT, TEMPLATE_CT, DOCM_CT):
                    text = text.replace(ct, DOCX_CT)
                content = text.encode("utf-8")
            if info.filename.lower().endswith("vbaproject.bin"):
                continue  # macros are never carried into the report
            dst.writestr(info, content)
    return out.getvalue()


@dataclass
class TemplateInfo:
    """What inspect_template found in a Word template: content controls (tag, title, kind, where, text), bookmarks,
    paragraph/character/table styles, core and custom properties, and tables (caption, description, tag).
    """
    controls: List[Dict[str, str]]       # [{tag, title, kind, where, text}]
    bookmarks: List[str]
    paragraph_styles: List[str]
    character_styles: List[str]
    table_styles: List[str]
    core_properties: Dict[str, str]
    custom_properties: List[str]
    tables: List[Dict[str, str]]          # [{caption, description, tag}]


def _sdt_info(sdt, where: str) -> Dict[str, str]:
    """A content control's tag, title, kind (text, date, dropDownList ...), level (inline/block), where it is and
    its text.
    """
    pr = sdt.find("w:sdtPr", NS)
    tag = pr.find("w:tag", NS) if pr is not None else None
    alias = pr.find("w:alias", NS) if pr is not None else None
    kind = "text"
    if pr is not None:
        for k in ("date", "dropDownList", "comboBox", "richText", "picture", "docPartObj", "checkbox"):
            if pr.find("w:" + k, NS) is not None:
                kind = k
                break
    text = "".join(t.text or "" for t in sdt.iter("{%s}t" % W))
    level = "block" if sdt.find("w:sdtContent/w:p", NS) is not None or sdt.find("w:sdtContent/w:tbl", NS) is not None else "inline"
    return {"tag": tag.get("{%s}val" % W) if tag is not None else "", "title": alias.get("{%s}val" % W) if alias is not None else "",
            "kind": kind, "where": where, "level": level, "text": text[:80]}


def inspect_template(path: str) -> TemplateInfo:
    """What a template offers: content controls, bookmarks, styles, properties, captioned tables."""
    import docx

    doc = docx.Document(io.BytesIO(template_bytes_as_docx(path)))
    controls = []
    parts = [("body", doc.element)]
    for s in doc.sections:
        for kind, hf in (("header", s.header), ("footer", s.footer), ("first-page header", s.first_page_header),
                         ("first-page footer", s.first_page_footer)):
            try:
                if not hf.is_linked_to_previous or kind.startswith("first"):
                    parts.append((kind, hf._element))
            except Exception:
                pass
    seen = set()
    for where, root in parts:
        for sdt in root.iter("{%s}sdt" % W):
            info = _sdt_info(sdt, where)
            key = (info["tag"], info["title"], where)
            if key not in seen:
                seen.add(key)
                controls.append(info)
    bookmarks = sorted({b.get("{%s}name" % W) for b in doc.element.iter("{%s}bookmarkStart" % W)
                        if not (b.get("{%s}name" % W) or "").startswith("_")})
    from docx.enum.style import WD_STYLE_TYPE

    para = sorted(s.name for s in doc.styles if s.type == WD_STYLE_TYPE.PARAGRAPH)
    char = sorted(s.name for s in doc.styles if s.type == WD_STYLE_TYPE.CHARACTER)
    tabl = sorted(s.name for s in doc.styles if s.type == WD_STYLE_TYPE.TABLE)
    cp = doc.core_properties
    core = {k: str(getattr(cp, k) or "") for k in CORE_PROPERTIES}
    custom = []
    try:
        part = doc.part.package.part_related_by(
            "http://schemas.openxmlformats.org/officeDocument/2006/relationships/custom-properties")
        root = etree.fromstring(part.blob)
        custom = [p.get("name") for p in root if p.get("name")]
    except (KeyError, Exception):
        custom = []
    tables = []
    for tbl in doc.element.body.iter("{%s}tbl" % W):
        pr = tbl.find("w:tblPr", NS)
        cap = pr.find("w:tblCaption", NS) if pr is not None else None
        desc = pr.find("w:tblDescription", NS) if pr is not None else None
        parent_sdt = next((a for a in tbl.iterancestors("{%s}sdt" % W)), None)
        tag = _sdt_info(parent_sdt, "body")["tag"] if parent_sdt is not None else ""
        if cap is not None or desc is not None or tag:
            tables.append({"caption": cap.get("{%s}val" % W) if cap is not None else "",
                           "description": desc.get("{%s}val" % W) if desc is not None else "", "tag": tag})
    return TemplateInfo(controls, bookmarks, para, char, tabl, core, custom, tables)


def _norm(name: str) -> str:
    """A name reduced to lowercase letters and digits, to compare field names loosely ("Prepared By" ==
    "prepared_by").
    """
    return re.sub(r"[^a-z0-9]", "", name.lower())


def suggest_profile(path: str, name: str) -> Profile:
    """A first profile for a template: content controls matched to PyReport's front matter by name."""
    info = inspect_template(path)
    p = Profile(name=name, template=path)
    by_norm = {}
    for c in info.controls:
        for key in (c["tag"], c["title"]):
            if key:
                by_norm.setdefault(_norm(key), c)
    for field_name, names in KNOWN_FIELDS.items():
        for n in names:
            c = by_norm.get(n)
            if c is not None:
                p.fields[field_name] = ({"content_control_tag": c["tag"]} if c["tag"] else {"content_control_title": c["title"]})
                if field_name in ("title", "docno"):
                    p.fields[field_name]["required"] = True
                break
    body = by_norm.get("body") or by_norm.get("content") or by_norm.get("maintext")
    if body is not None:
        p.body = {"content_control_tag": body["tag"]} if body["tag"] else {"content_control_title": body["title"]}
    elif "body" in [b.lower() for b in info.bookmarks]:
        p.body = {"bookmark": next(b for b in info.bookmarks if b.lower() == "body")}
    else:
        p.body = {}
    for t in info.tables:
        if _norm(t["tag"] or t["caption"]) in ("revhistory", "revisionhistory", "revisions", "changelog"):
            p.revision_table = ({"table_tag": t["tag"]} if t["tag"] else {"table_caption": t["caption"]})
            p.revision_table["columns"] = ["rev", "date", "text"]
    styles = set(info.paragraph_styles)
    if "Body Text" in styles:
        p.styles["body"] = "Body Text"
    if "Table Grid" not in info.table_styles and info.table_styles:
        p.styles["table"] = info.table_styles[0]
    return p
