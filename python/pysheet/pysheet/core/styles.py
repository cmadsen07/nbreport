"""Cell styles.

Styles are immutable and interned in a per-workbook :class:`StyleTable`;
cells store only an integer style id (0 = default style), which keeps sparse
cells small and makes "same formatting" comparisons cheap.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, fields, replace
from typing import Any, Dict, List, Optional

H_ALIGN = ("general", "left", "center", "right")
V_ALIGN = ("top", "center", "bottom")
BORDER_STYLES = ("thin", "medium", "thick", "dashed", "dotted", "double")


@dataclass(frozen=True)
class Style:
    font_family: Optional[str] = None
    font_size: Optional[float] = None
    bold: Optional[bool] = None
    italic: Optional[bool] = None
    underline: Optional[bool] = None
    color: Optional[str] = None          # "#rrggbb"
    background: Optional[str] = None     # "#rrggbb"
    h_align: Optional[str] = None        # H_ALIGN
    v_align: Optional[str] = None        # V_ALIGN
    wrap: Optional[bool] = None
    number_format: Optional[str] = None  # see pysheet.core.formatting
    border_top: Optional[str] = None     # "<style> <#color>" e.g. "thin #000000"
    border_bottom: Optional[str] = None
    border_left: Optional[str] = None
    border_right: Optional[str] = None

    def with_props(self, props: Dict[str, Any]) -> "Style":
        clean = {k: _validate(k, v) for k, v in props.items()}
        return replace(self, **clean)

    def to_dict(self) -> Dict[str, Any]:
        return {k: v for k, v in asdict(self).items() if v is not None}

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Style":
        names = {f.name for f in fields(cls)}
        return cls(**{k: _validate(k, v) for k, v in data.items() if k in names})

    @property
    def is_default(self) -> bool:
        return self == DEFAULT_STYLE


STYLE_PROPS = tuple(f.name for f in fields(Style))
DEFAULT_STYLE = Style()


def _validate(name: str, value: Any) -> Any:
    if name not in STYLE_PROPS:
        raise KeyError("unknown style property %r" % name)
    if value is None:
        return None
    if name in ("bold", "italic", "underline", "wrap"):
        return bool(value)
    if name == "font_size":
        size = float(value)
        if not 1 <= size <= 409:
            raise ValueError("font size out of range: %r" % value)
        return size
    if name in ("color", "background"):
        return _color(value)
    if name == "h_align":
        if value not in H_ALIGN:
            raise ValueError("h_align must be one of %s" % (H_ALIGN,))
        return value
    if name == "v_align":
        if value not in V_ALIGN:
            raise ValueError("v_align must be one of %s" % (V_ALIGN,))
        return value
    if name.startswith("border_"):
        parts = str(value).split()
        if not parts or parts[0] not in BORDER_STYLES:
            raise ValueError("border must be '<style> [#color]' with style in %s" % (BORDER_STYLES,))
        color = _color(parts[1]) if len(parts) > 1 else "#000000"
        return "%s %s" % (parts[0], color)
    if name in ("font_family", "number_format"):
        text = str(value)
        if len(text) > 200:
            raise ValueError("%s too long" % name)
        return text
    return value


def _color(value: Any) -> str:
    text = str(value).strip()
    if not text.startswith("#"):
        text = "#" + text
    if len(text) == 4:
        text = "#" + "".join(ch * 2 for ch in text[1:])
    if len(text) != 7 or any(ch not in "0123456789abcdefABCDEF" for ch in text[1:]):
        raise ValueError("colour must be '#rrggbb', got %r" % value)
    return text.lower()


class StyleTable:
    def __init__(self) -> None:
        self._styles: List[Style] = [DEFAULT_STYLE]
        self._ids: Dict[Style, int] = {DEFAULT_STYLE: 0}

    def intern(self, style: Style) -> int:
        sid = self._ids.get(style)
        if sid is None:
            sid = len(self._styles)
            self._styles.append(style)
            self._ids[style] = sid
        return sid

    def get(self, style_id: int) -> Style:
        try:
            return self._styles[style_id]
        except IndexError:
            return DEFAULT_STYLE

    def derive(self, style_id: int, props: Dict[str, Any]) -> int:
        return self.intern(self.get(style_id).with_props(props))

    def __len__(self) -> int:
        return len(self._styles)

    def to_list(self) -> List[Dict[str, Any]]:
        return [s.to_dict() for s in self._styles]

    @classmethod
    def from_list(cls, items: List[Dict[str, Any]]) -> "StyleTable":
        table = cls()
        table._styles = []
        table._ids = {}
        for item in items:
            style = Style.from_dict(item)
            table._ids.setdefault(style, len(table._styles))
            table._styles.append(style)
        if not table._styles or table._styles[0] != DEFAULT_STYLE:
            raise ValueError("style table must start with the default style")
        return table
