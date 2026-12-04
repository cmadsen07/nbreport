"""A report: front matter (``meta``) plus content (document JSON)."""

from __future__ import annotations

import copy
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from . import schema as S
from .attrs import is_label
from .markdown_in import assign_ids, parse
from .markdown_out import to_markdown

Node = Dict[str, Any]

PYTHON_LANGUAGES = ("python", "py", "python3")
ASSET_PREFIX = "asset:"
WORKBOOK_PREFIX = "workbook:"


def new_document_id() -> str:
    """A new random document id (32 hex digits)."""
    return uuid.uuid4().hex


def empty_doc() -> Node:
    """An empty document node."""
    return {"type": "doc", "content": []}


@dataclass
class ReportDocument:
    """A report's text: *meta* (the front matter as a dict), *doc* (the document JSON, see schema.py) and an *id*.
    Converts to and from PyReport Markdown and answers questions about the content (labels, references,
    pictures, code).
    """
    meta: Dict[str, Any] = field(default_factory=dict)
    doc: Node = field(default_factory=empty_doc)
    id: str = field(default_factory=new_document_id)

    # ------------------------------------------------------------ Markdown
    @classmethod
    def from_markdown(cls, text: str, id: Optional[str] = None) -> Tuple["ReportDocument", List[str]]:
        """Parse PyReport Markdown (front matter + body) into a validated document; returns (document, parser
        warnings).
        """
        r = parse(text)
        S.validate(r.doc)
        return cls(r.meta, r.doc, id or new_document_id()), r.warnings

    def to_markdown(self) -> str:
        """The document as PyReport Markdown (markdown_out.to_markdown)."""
        return to_markdown(self.meta, self.doc)

    def set_content(self, doc: Node) -> List[str]:
        """Replace the content (e.g. from the editor): validated, normalised, data blocks get ids."""
        S.validate(doc)
        doc = S.normalize(doc)
        warnings = assign_ids(doc)
        self.doc = doc
        return warnings

    def copy(self) -> "ReportDocument":
        """A deep copy with the same id."""
        return ReportDocument(copy.deepcopy(self.meta), copy.deepcopy(self.doc), self.id)

    # ------------------------------------------------------------ queries
    def nodes(self) -> Iterable[Node]:
        """Every node of the document, depth first."""
        return S.walk(self.doc)

    def blocks_with_ids(self) -> Dict[str, Node]:
        """label -> block for every block that has an id (figures, tables, headings, equations, code ...)."""
        return {n["attrs"]["id"]: n for n in self.nodes()
                if n["type"] in S.ID_BLOCKS and (n.get("attrs") or {}).get("id")}

    def labels(self) -> Dict[str, str]:
        """Label -> block type, for the blocks a cross-reference can point at."""
        return {i: n["type"] for i, n in self.blocks_with_ids().items() if is_label(i)}

    def code_blocks(self) -> List[Node]:
        """The Python code blocks (the ones a kernel can run)."""
        return [n for n in self.nodes() if n["type"] == "codeBlock"
                and S.attrs_of(n)["language"].lower() in PYTHON_LANGUAGES]

    def fields(self) -> List[Node]:
        """All field nodes ({=expr})."""
        return [n for n in self._inline_nodes() if n["type"] == "field"]

    def _inline_nodes(self) -> Iterable[Node]:
        """Every inline node of the document."""
        for n in self.nodes():
            if n["type"] in S.INLINES:
                yield n

    def executable_items(self) -> List[Tuple[str, Optional[str]]]:
        """What runs when the document is trusted: Python code blocks and field expressions."""
        items: List[Tuple[str, Optional[str]]] = []
        for n in self.code_blocks():
            code = (n.get("content") or [{}])[0].get("text", "")
            items.append(("code:" + str(S.attrs_of(n)["id"]), code))
        for k, n in enumerate(self.fields()):
            a = S.attrs_of(n)
            items.append(("field:%d" % k, a["expr"]))
        return items

    def has_executable_content(self) -> bool:
        """True if there is any code or field to run."""
        return any((src or "").strip() for _, src in self.executable_items())

    def cross_refs(self) -> List[str]:
        """The targets of all cross-references (@fig:x -> "fig:x"), in order."""
        return [S.attrs_of(n)["target"] for n in self._inline_nodes() if n["type"] == "crossRef"]

    def broken_refs(self) -> List[str]:
        """Cross-reference targets that point to no label (sub-figures fig:grid.a count if the grid has that
        many pictures), sorted.
        """
        labels = self.labels()
        blocks = self.blocks_with_ids()

        def ok(target: str) -> bool:
            """True if *target* is a label or a valid sub-figure of a grid."""
            if target in labels:
                return True
            base, _, letter = target.rpartition(".")  # a sub-figure of a grid: fig:pcb.a
            grid = blocks.get(base)
            if grid is None or grid["type"] != "gridFigure" or len(letter) != 1:
                return False
            return 0 <= ord(letter) - 97 < len(S.attrs_of(grid)["images"])

        return sorted({t for t in self.cross_refs() if not ok(t)})

    def citation_keys(self) -> List[str]:
        """The cited reference keys in order of first use."""
        out: List[str] = []
        for n in self._inline_nodes():
            if n["type"] == "citation":
                for it in S.attrs_of(n)["items"]:
                    if it["key"] not in out:
                        out.append(it["key"])
        return out

    def _sources(self) -> Iterable[str]:
        """The src of every picture, figure, grid picture and sheet figure."""
        for n in self.nodes():
            a = n.get("attrs") or {}
            if n["type"] in ("image", "figure", "sheetFigure"):
                yield a.get("src", "")
            elif n["type"] == "gridFigure":
                for im in a.get("images") or []:
                    yield im.get("src", "")

    def asset_refs(self) -> Set[str]:
        """The ids of the bundle assets (pictures) the document uses (asset:<id>)."""
        return {s[len(ASSET_PREFIX):] for s in self._sources() if s.startswith(ASSET_PREFIX)}

    def workbook_refs(self) -> Set[str]:
        """The ids of the bundle workbooks the document uses (workbook:<id>)."""
        return {s[len(WORKBOOK_PREFIX):] for s in self._sources() if s.startswith(WORKBOOK_PREFIX)}
