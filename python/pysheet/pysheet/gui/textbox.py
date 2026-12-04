"""Text boxes: floating Markdown notes with LaTeX and pictures.

A text box lives in a Value cell: the cell's value is the Markdown text, its
flags hold the floating position/size ("chart") and the box options
("textbox": pictures as base64 PNG, background).  Markdown is rendered with
Qt's CommonMark support (headings, lists, emphasis, links, tables, code);
LaTeX between ``$...$`` (inline) or ``$$...$$`` (display) is rendered with
Matplotlib MathText; pictures pasted while editing are stored in the box and
referenced as ``![picture](img:<id>)`` (the alt text must not be empty).
"""

from __future__ import annotations

import base64
import hashlib
import re
from typing import Dict, List, Optional, Tuple

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPoint, QRect, QRectF, QSizeF, Qt, QUrl
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen, QTextCursor, QTextDocument, QTextImageFormat
from PySide6.QtWidgets import QPlainTextEdit

from pysheet.core.charts import is_textbox

from .charts import HANDLE, ChartItem
from pyshared.gui.latex import render_latex

PADDING = 8
MAX_IMAGE_SIDE = 1600

_FENCE = re.compile(r"(^```.*?^```[ \t]*$|^~~~.*?^~~~[ \t]*$)", re.M | re.S)
_INLINE_CODE = re.compile(r"(`+)(?:(?!\1).)+?\1", re.S)
_DISPLAY_MATH = re.compile(r"(?<!\\)\$\$(.+?)(?<!\\)\$\$", re.S)
# $...$ : not "$ " at the start, not " $" at the end, no newline (pandoc's rule;
# keeps "costs $5 and $10" as text)
_INLINE_MATH = re.compile(r"(?<![\\$])\$(?=\S)([^\n$]+?)(?<=\S)(?<!\\)\$(?!\$|\d)")


def _split_code(text: str) -> List[Tuple[bool, str]]:
    """[(is_code, chunk)] so math is never looked for inside code."""
    out: List[Tuple[bool, str]] = []
    pos = 0
    for m in _FENCE.finditer(text):
        out.extend(_split_inline(text[pos:m.start()]))
        out.append((True, m.group(0)))
        pos = m.end()
    out.extend(_split_inline(text[pos:]))
    return out


def _split_inline(text: str) -> List[Tuple[bool, str]]:
    out = []
    pos = 0
    for m in _INLINE_CODE.finditer(text):
        out.append((False, text[pos:m.start()]))
        out.append((True, m.group(0)))
        pos = m.end()
    out.append((False, text[pos:]))
    return out


def find_math(markdown: str) -> List[Tuple[str, bool]]:
    """LaTeX snippets in *markdown*: [(source, display)] in order."""
    found = []
    for is_code, chunk in _split_code(markdown):
        if is_code:
            continue
        for m in _DISPLAY_MATH.finditer(chunk):
            found.append((m.group(1).strip(), True))
        rest = _DISPLAY_MATH.sub("", chunk)
        for m in _INLINE_MATH.finditer(rest):
            found.append((m.group(1).strip(), False))
    return found


def prepare_markdown(markdown: str, point_size: float, color: str = "#202124",
                     device_ratio: float = 2.0) -> Tuple[str, Dict[str, QImage], List[str]]:
    """Replace LaTeX with image references.  Returns (markdown, {name: image},
    errors).  A formula that does not render stays as code text."""
    images: Dict[str, QImage] = {}
    errors: List[str] = []
    counter = [0]

    def render(src: str, display: bool) -> str:
        image, error = render_latex(src, point_size * (1.25 if display else 1.1), color, device_ratio)
        if image is None:
            errors.append(error or "LaTeX error")
            return "`%s`" % src.replace("`", "'")
        name = "math:%d" % counter[0]
        counter[0] += 1
        images[name] = image
        ref = "![formula](%s)" % name   # Qt ignores images without alt text
        return ("\n\n%s\n\n" % ref) if display else ref

    parts = []
    for is_code, chunk in _split_code(markdown):
        if is_code:
            parts.append(chunk)
            continue
        chunk = _DISPLAY_MATH.sub(lambda m: render(m.group(1).strip(), True), chunk)
        chunk = _INLINE_MATH.sub(lambda m: render(m.group(1).strip(), False), chunk)
        parts.append(chunk)
    return "".join(parts), images, errors


def decode_image(data: str) -> Optional[QImage]:
    try:
        raw = base64.b64decode(data.encode("ascii"), validate=False)
    except (ValueError, UnicodeEncodeError):
        return None
    image = QImage.fromData(raw)
    return None if image.isNull() else image


def encode_image(image: QImage) -> Tuple[str, str]:
    """(id, base64 PNG) for a pasted picture, downscaled to a sensible size."""
    if max(image.width(), image.height()) > MAX_IMAGE_SIDE:
        image = image.scaled(MAX_IMAGE_SIDE, MAX_IMAGE_SIDE, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    data = QByteArray()
    buf = QBuffer(data)
    buf.open(QIODevice.WriteOnly)
    image.save(buf, "PNG")
    raw = bytes(data)
    return hashlib.sha1(raw).hexdigest()[:12], base64.b64encode(raw).decode("ascii")


def build_document(markdown: str, images: Dict[str, str], width: float, font: QFont,
                   color: str = "#202124", image_scale: float = 1.0) -> Tuple[QTextDocument, List[str]]:
    """A laid-out QTextDocument for the box contents (*width* in pixels)."""
    size = font.pointSizeF() if font.pointSizeF() > 0 else 10.0
    text, math_images, errors = prepare_markdown(markdown or "", size, color)
    doc = QTextDocument()
    doc.setDefaultFont(font)
    doc.setDocumentMargin(0)
    doc.setDefaultStyleSheet("body { color: %s; }" % color)
    resources: Dict[str, QImage] = dict(math_images)
    for name, data in (images or {}).items():
        image = decode_image(data)
        if image is not None:
            resources["img:" + name] = image
    doc.setMarkdown(text, QTextDocument.MarkdownDialectGitHub)
    # after setMarkdown(): it clears the document, resources included
    for name, image in resources.items():
        doc.addResource(QTextDocument.ImageResource, QUrl(name), image)
    doc.setTextWidth(max(10.0, width))
    _fit_images(doc, resources, max(10.0, width), image_scale)
    return doc, errors


def _fit_images(doc: QTextDocument, resources: Dict[str, QImage], width: float, image_scale: float = 1.0) -> None:
    """Give every picture its logical size, shrunk to the available width."""
    edits = []
    block = doc.begin()
    while block.isValid():
        it = block.begin()
        while not it.atEnd():
            frag = it.fragment()
            fmt = frag.charFormat()
            if fmt.isImageFormat():
                img_fmt = fmt.toImageFormat()
                image = resources.get(img_fmt.name())
                if image is not None:
                    ratio = image.devicePixelRatio() or 1.0
                    w, h = image.width() / ratio, image.height() / ratio
                    if not img_fmt.name().startswith("math:"):   # formulas already follow the font size
                        w, h = w * image_scale, h * image_scale
                    scale = min(1.0, width / max(w, 1.0))
                    img_fmt.setWidth(w * scale)
                    img_fmt.setHeight(h * scale)
                    edits.append((frag.position(), frag.length(), img_fmt))
            it += 1
        block = block.next()
    for pos, length, img_fmt in edits:
        cursor = QTextCursor(doc)
        cursor.setPosition(pos)
        cursor.setPosition(pos + length, QTextCursor.KeepAnchor)
        cursor.setCharFormat(img_fmt)


def markdown_to_html(markdown: str, images: Dict[str, str], width: int = 600) -> str:
    """Standalone HTML fragment (pictures and formulas embedded) for exports."""
    font = QFont()
    doc, _ = build_document(markdown, images, width, font)
    html = doc.toHtml()
    body = re.search(r"<body[^>]*>(.*)</body>", html, re.S)
    html = body.group(1) if body else html
    for name in set(re.findall(r'src="([^"]+)"', html)):
        image = doc.resource(QTextDocument.ImageResource, QUrl(name))
        if isinstance(image, QImage) and not image.isNull():
            data = QByteArray()
            buf = QBuffer(data)
            buf.open(QIODevice.WriteOnly)
            image.save(buf, "PNG")
            html = html.replace('src="%s"' % name, 'src="data:image/png;base64,%s"' % base64.b64encode(bytes(data)).decode())
    return html


# ---------------------------------------------------------------------------
# Editing
# ---------------------------------------------------------------------------


class MarkdownEditor(QPlainTextEdit):
    """In-place source editor of a text box; pasting a picture stores it in the box."""

    def __init__(self, item: "TextBoxItem", text: str, images: Dict[str, str]):
        super().__init__(item)
        self.item = item
        self.images = dict(images)
        self.setPlainText(text)
        self.setFrameShape(QPlainTextEdit.NoFrame)
        self.setStyleSheet("QPlainTextEdit { background: #fffef5; }")
        self.setToolTip("Markdown: **bold**, *italic*, # heading, - list, `code`; LaTeX: $x^2$ or $$\\int f\\,dx$$.\n"
                        "Paste pictures with Ctrl+V. Ctrl+Enter, Escape or clicking elsewhere finishes.")
        self.moveCursor(QTextCursor.End)

    def canInsertFromMimeData(self, source) -> bool:
        return source.hasImage() or self._image_urls(source) != [] or super().canInsertFromMimeData(source)

    @staticmethod
    def _image_urls(source) -> List[str]:
        if not source.hasUrls():
            return []
        return [u.toLocalFile() for u in source.urls()
                if u.isLocalFile() and u.toLocalFile().lower().endswith((".png", ".jpg", ".jpeg", ".bmp", ".gif"))]

    def insertFromMimeData(self, source) -> None:
        pictures: List[QImage] = []
        if source.hasImage():
            image = QImage(source.imageData())
            if not image.isNull():
                pictures.append(image)
        else:
            for path in self._image_urls(source):
                image = QImage(path)
                if not image.isNull():
                    pictures.append(image)
        if not pictures:
            return super().insertFromMimeData(source)
        for image in pictures:
            name, data = encode_image(image)
            self.images[name] = data
            # always a paragraph of its own (else it may join a list or a table row)
            cursor = self.textCursor()
            before = cursor.block().text()[:cursor.positionInBlock()]
            previous = cursor.block().previous()
            if before.strip():
                prefix = "\n\n"
            elif previous.isValid() and previous.text().strip():
                prefix = "\n"
            else:
                prefix = ""
            cursor.insertText("%s![picture](img:%s)\n\n" % (prefix, name))

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape or (event.key() in (Qt.Key_Return, Qt.Key_Enter)
                                             and event.modifiers() & Qt.ControlModifier):
            self.item.finish_edit()
            return
        super().keyPressEvent(event)

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        if event.reason() != Qt.PopupFocusReason:   # context menu of the editor
            self.item.finish_edit()


# ---------------------------------------------------------------------------
# Overlay item
# ---------------------------------------------------------------------------


class TextBoxItem(ChartItem):
    """A text box floating over the grid; double-click to edit."""

    def __init__(self, manager, key):
        super().__init__(manager, key)
        self.setAttribute(Qt.WA_OpaquePaintEvent, False)
        self.editor: Optional[MarkdownEditor] = None
        self._doc_key = None
        self._doc: Optional[QTextDocument] = None
        self.errors: List[str] = []

    def _options(self) -> dict:
        cell = self.cell
        return dict(cell.flags.get("textbox") or {}) if is_textbox(cell) else {}

    def document(self) -> Optional[QTextDocument]:
        cell = self.cell
        if not is_textbox(cell):
            return None
        zoom = getattr(self.manager.view, "zoom", 1.0)
        opts = self._options()
        images = opts.get("images") or {}
        width = self.width() - 2 * PADDING
        key = (cell.value, tuple(sorted(images)), width, zoom)
        if key != self._doc_key:
            font = QFont(self.manager.view.font())
            base = font.pointSizeF() if font.pointSizeF() > 0 else 10.0
            font.setPointSizeF(base * zoom)
            self._doc, self.errors = build_document(cell.value if isinstance(cell.value, str) else "", images, width,
                                                    font, image_scale=zoom)
            self._doc_key = key
        return self._doc

    def paintEvent(self, event):
        painter = QPainter(self)
        rect = self.rect()
        opts = self._options()
        bg = opts.get("background", "#ffffff")
        if bg != "none":
            painter.fillRect(rect, QColor(bg))
        doc = self.document()
        if doc is not None:
            painter.save()
            painter.translate(PADDING, PADDING)
            clip = QRectF(0, 0, rect.width() - 2 * PADDING, rect.height() - 2 * PADDING)
            doc.drawContents(painter, clip)
            painter.restore()
            if doc.isEmpty():
                painter.setPen(QColor("#9e9e9e"))
                painter.drawText(rect, Qt.AlignCenter, "Double-click to write")
            elif doc.size().height() > rect.height() - 2 * PADDING:
                painter.setPen(QColor("#9e9e9e"))
                painter.drawText(QRect(0, rect.height() - 16, rect.width() - 6, 14), Qt.AlignRight, "…")
        if self.selected:
            painter.setPen(QPen(QColor("#1a73e8"), 2))
        elif opts.get("border", True):
            painter.setPen(QPen(QColor("#c0c0c0"), 1))
        else:
            painter.setPen(Qt.NoPen)
        painter.setBrush(Qt.NoBrush)
        painter.drawRect(rect.adjusted(0, 0, -1, -1))
        if self.errors:
            painter.setPen(QColor("#d93025"))
            painter.drawText(QRect(4, rect.height() - 16, rect.width() - 8, 14), Qt.AlignLeft, "LaTeX error")
        self.paint_comment_badge(painter, right=True)
        if self.selected:
            painter.fillRect(QRect(rect.right() - HANDLE + 2, rect.bottom() - HANDLE + 2, HANDLE - 3, HANDLE - 3),
                             QColor("#1a73e8"))

    # ------------------------------------------------------------ editing
    def begin_edit(self) -> None:
        cell = self.cell
        if not is_textbox(cell) or self.editor is not None:
            return
        self.manager.select(self.key)
        self.editor = MarkdownEditor(self, cell.value if isinstance(cell.value, str) else "",
                                     self._options().get("images") or {})
        zoom = getattr(self.manager.view, "zoom", 1.0)
        font = QFont("Consolas, Menlo, monospace")
        font.setStyleHint(QFont.Monospace)
        font.setPointSizeF(max(7.0, 9.0 * zoom))
        self.editor.setFont(font)
        self.editor.setGeometry(self.rect().adjusted(2, 2, -2, -2))
        self.editor.show()
        self.editor.setFocus()

    def finish_edit(self) -> None:
        editor = self.editor
        if editor is None:
            return
        self.editor = None
        text = editor.toPlainText()
        images = dict(editor.images)
        editor.hide()
        editor.deleteLater()
        window = self.manager.window
        window._guard(lambda: window.controller.set_textbox(self.key, text, images))
        self._doc_key = None
        self.manager.reposition()
        self.update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.editor is not None:
            self.editor.setGeometry(self.rect().adjusted(2, 2, -2, -2))

    def mouseDoubleClickEvent(self, event):
        self.begin_edit()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_F2) and self.editor is None:
            self.begin_edit()
            return
        super().keyPressEvent(event)
