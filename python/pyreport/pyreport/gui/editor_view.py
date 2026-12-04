"""The document canvas: the TipTap editor in a QWebEngineView, and the bridge to it.

Everything the page loads comes from two local URL schemes:

* ``pyreport-app://editor/...``  the editor files in ``pyreport/editor_web``
* ``pyreport-asset://doc/<id>``  pictures stored in the open document

A request interceptor blocks every other request (http, https, file, ftp,
...), so the page cannot reach the network or the disk.  The profile is
off the record: no cache, cookies or storage are written.
"""

from __future__ import annotations

import base64
import json
import mimetypes
import os
import uuid
from typing import Any, Callable, Dict, List, Optional, Tuple

from PySide6.QtCore import QBuffer, QByteArray, QFile, QIODevice, QObject, QUrl, Signal, Slot
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import (
    QWebEnginePage, QWebEngineProfile, QWebEngineSettings, QWebEngineUrlRequestInterceptor,
    QWebEngineUrlRequestJob, QWebEngineUrlScheme, QWebEngineUrlSchemeHandler,
)
from PySide6.QtWebEngineWidgets import QWebEngineView

from pyreport.app.logs import log
from pyreport.model.editor_json import editor_schema

EDITOR_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "editor_web")
APP_SCHEME = b"pyreport-app"
ASSET_SCHEME = b"pyreport-asset"
ALLOWED_SCHEMES = {"pyreport-app", "pyreport-asset", "qrc", "data", "blob", "about"}
_registered = False


def register_schemes() -> None:
    """Must run before the QApplication is created."""
    global _registered
    if _registered:
        return
    for name in (APP_SCHEME, ASSET_SCHEME):
        scheme = QWebEngineUrlScheme(name)
        scheme.setSyntax(QWebEngineUrlScheme.Syntax.Host)
        scheme.setFlags(QWebEngineUrlScheme.Flag.SecureScheme | QWebEngineUrlScheme.Flag.LocalScheme
                        | QWebEngineUrlScheme.Flag.LocalAccessAllowed | QWebEngineUrlScheme.Flag.CorsEnabled)
        QWebEngineUrlScheme.registerScheme(scheme)
    _registered = True


def _reply(job: QWebEngineUrlRequestJob, data: bytes, mime: str) -> None:
    buf = QBuffer(job)
    buf.setData(QByteArray(data))
    buf.open(QIODevice.OpenModeFlag.ReadOnly)
    job.reply(QByteArray(mime.encode("ascii")), buf)


class AppSchemeHandler(QWebEngineUrlSchemeHandler):
    """Serves the editor's own files (and Qt's qwebchannel.js)."""

    def requestStarted(self, job: QWebEngineUrlRequestJob) -> None:
        url = job.requestUrl()
        rel = url.path().lstrip("/") or "index.html"
        if url.host() != "editor":
            job.fail(QWebEngineUrlRequestJob.Error.UrlNotFound)
            return
        if rel == "qwebchannel.js":
            f = QFile(":/qtwebchannel/qwebchannel.js")
            if f.open(QIODevice.OpenModeFlag.ReadOnly):
                _reply(job, bytes(f.readAll()), "application/javascript")
            else:
                job.fail(QWebEngineUrlRequestJob.Error.UrlNotFound)
            return
        path = os.path.normpath(os.path.join(EDITOR_DIR, rel))
        if not path.startswith(EDITOR_DIR + os.sep) or "node_modules" in path or not os.path.isfile(path):
            job.fail(QWebEngineUrlRequestJob.Error.UrlNotFound)
            return
        mime = {".js": "application/javascript", ".css": "text/css", ".html": "text/html",
                ".woff2": "font/woff2"}.get(os.path.splitext(path)[1], "application/octet-stream")
        with open(path, "rb") as fh:
            _reply(job, fh.read(), mime)


class AssetSchemeHandler(QWebEngineUrlSchemeHandler):
    """Serves pictures of the open document: ``provider(id) -> (bytes, mime) | None``."""

    def __init__(self, provider: Callable[[str], Optional[Tuple[bytes, str]]], parent=None):
        super().__init__(parent)
        self.provider = provider

    def requestStarted(self, job: QWebEngineUrlRequestJob) -> None:
        aid = QUrl.fromPercentEncoding(job.requestUrl().path().lstrip("/").encode("utf-8"))
        got = self.provider(aid) if job.requestUrl().host() == "doc" else None
        if got is None:
            job.fail(QWebEngineUrlRequestJob.Error.UrlNotFound)
            return
        data, mime = got
        _reply(job, data, mime or mimetypes.guess_type("x." + aid)[0] or "application/octet-stream")


class OfflineInterceptor(QWebEngineUrlRequestInterceptor):
    """Blocks every request that is not for a local scheme; records what it blocked."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.blocked: List[str] = []

    def interceptRequest(self, info) -> None:
        url = info.requestUrl()
        if url.scheme() not in ALLOWED_SCHEMES:
            self.blocked.append(url.toString())
            log.warning("blocked editor request to %s", url.toString())
            info.block(True)


class Bridge(QObject):
    """The object the page sees as ``channel.objects.bridge``."""

    toJs = Signal(str)
    message = Signal(dict)

    @Slot(str)
    def receive(self, text: str) -> None:
        try:
            msg = json.loads(text)
        except ValueError:
            log.error("bad message from the editor: %r", text[:200])
            return
        self.message.emit(msg)


class EditorPage(QWebEnginePage):
    consoleMessage = Signal(str)

    def javaScriptConsoleMessage(self, level, message, line, source):  # noqa: N802 (Qt name)
        self.consoleMessage.emit("%s:%s %s" % (source, line, message))

    def acceptNavigationRequest(self, url, nav_type, is_main_frame):  # noqa: N802
        # links in the document must not replace the editor
        if is_main_frame and url.scheme() == "pyreport-app":
            return True
        return False


class EditorView(QWebEngineView):
    """The editor widget.  Signals carry the editor's messages; methods send commands."""

    ready = Signal()                 # editor created (first document shown)
    loaded = Signal()                # a document was loaded
    changed = Signal(dict)           # the editor's document JSON after an edit
    selectionChanged = Signal(int)   # top-level block with the cursor
    pasteImage = Signal(str, str, bytes)  # mime, name, data
    requested = Signal(str)          # "picture", ...
    runRequested = Signal(str, bool)          # block id, advance
    selectionTarget = Signal(object)          # {type, id} of the labelable block at the cursor, or None
    blockEdit = Signal(dict)                  # double-click on a picture / grid: {pos, kind, attrs}
    fileDropped = Signal(str, bytes)          # a dropped file that is not a picture: name, data
    outputAction = Signal(dict)               # a button in a code output: {block, action, index}
    completeRequested = Signal(str, str, str)  # request id, block id, code before the cursor
    jsError = Signal(str)

    def __init__(self, asset_provider: Callable[[str], Optional[Tuple[bytes, str]]], parent=None):
        super().__init__(parent)
        register_schemes()
        self.profile = QWebEngineProfile(self)  # no name: off the record
        self.profile.setHttpCacheType(QWebEngineProfile.HttpCacheType.MemoryHttpCache)
        self.profile.setPersistentCookiesPolicy(QWebEngineProfile.PersistentCookiesPolicy.NoPersistentCookies)
        self.interceptor = OfflineInterceptor(self)
        self.profile.setUrlRequestInterceptor(self.interceptor)
        self._app_handler = AppSchemeHandler(self)
        self._asset_handler = AssetSchemeHandler(asset_provider, self)
        self.profile.installUrlSchemeHandler(APP_SCHEME, self._app_handler)
        self.profile.installUrlSchemeHandler(ASSET_SCHEME, self._asset_handler)
        page = EditorPage(self.profile, self)
        s = page.settings()
        s.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, False)
        s.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls, False)
        s.setAttribute(QWebEngineSettings.WebAttribute.PluginsEnabled, False)
        s.setAttribute(QWebEngineSettings.WebAttribute.JavascriptCanOpenWindows, False)
        s.setAttribute(QWebEngineSettings.WebAttribute.JavascriptCanAccessClipboard, False)
        s.setAttribute(QWebEngineSettings.WebAttribute.DnsPrefetchEnabled, False)
        self.setPage(page)
        page.consoleMessage.connect(lambda m: log.info("editor console: %s", m))
        self.bridge = Bridge(self)
        self.bridge.message.connect(self._on_message)
        self.channel = QWebChannel(self)
        self.channel.registerObject("bridge", self.bridge)
        page.setWebChannel(self.channel)
        self._connected = False
        self._created = False
        self._pending_doc: Optional[dict] = None
        self._queue: List[dict] = []
        self._requests: Dict[str, Callable[[dict], None]] = {}
        self.errors: List[str] = []
        self.setAcceptDrops(True)
        self.load(QUrl("pyreport-app://editor/index.html"))

    # ------------------------------------------------------------ sending
    def _send(self, msg: dict) -> None:
        if not self._created and msg["type"] not in ("init",):
            self._queue.append(msg)
            return
        self.bridge.toJs.emit(json.dumps(msg))

    def set_document(self, editor_json: dict) -> None:
        """Show a document with a fresh undo history."""
        if not self._connected:
            self._pending_doc = editor_json
        elif not self._created:
            self._pending_doc = editor_json
        else:
            self._send({"type": "load", "doc": editor_json})

    def replace_document(self, editor_json: dict) -> None:
        """Replace the document as one undoable step (Source view)."""
        self._send({"type": "replace", "doc": editor_json})

    def insert(self, node: dict) -> None:
        self._send({"type": "insert", "node": node})

    def command(self, name: str, **args: Any) -> None:
        self._send({"type": "command", "name": name, "args": args})

    def scroll_to(self, index: int) -> None:
        self._send({"type": "scroll_to", "index": index})

    def set_outputs(self, views: Dict[str, dict]) -> None:
        self._send({"type": "outputs", "map": views})

    def set_output(self, block_id: str, view: Optional[dict]) -> None:
        self._send({"type": "output", "id": block_id, "data": view})

    def set_fields(self, values: Dict[str, dict]) -> None:
        self._send({"type": "fields", "values": values})

    def reply(self, req: str, **payload: Any) -> None:
        self._send({"type": "reply", "req": req, **payload})

    def set_asset_versions(self, versions: Dict[str, str]) -> None:
        self._send({"type": "asset_versions", "map": versions})

    def set_sheet_renders(self, renders: Dict[str, Any], replace: bool = False) -> None:
        self._send({"type": "sheet_renders", "map": renders, "replace": replace})

    def set_structure(self, data: Dict[str, Any]) -> None:
        self._send({"type": "structure", "data": data})

    def fetch(self, callback: Callable[[dict], None]) -> None:
        """Ask for the current document JSON (pending edits included)."""
        req = uuid.uuid4().hex[:8]
        self._requests[req] = callback
        self._send({"type": "get_doc", "req": req})

    @property
    def is_ready(self) -> bool:
        return self._created

    # ------------------------------------------------------------ receiving
    def _on_message(self, msg: dict) -> None:
        t = msg.get("type")
        if t == "ready":
            self._connected = True
            doc = self._pending_doc or {"type": "doc", "content": [{"type": "paragraph"}]}
            self._pending_doc = None
            self._send({"type": "init", "schema": editor_schema(), "doc": doc})
        elif t == "loaded":
            first = not self._created
            self._created = True
            if first:
                if self._pending_doc is not None:  # arrived while the editor was being created
                    doc, self._pending_doc = self._pending_doc, None
                    self._send({"type": "load", "doc": doc})
                queue, self._queue = self._queue, []
                for m in queue:
                    self._send(m)
                self.ready.emit()
            self.loaded.emit()
        elif t == "changed":
            self.changed.emit(msg["doc"])
        elif t == "doc":
            cb = self._requests.pop(msg.get("req"), None)
            if cb is not None:
                cb(msg["doc"])
        elif t == "selection":
            if msg.get("block") is not None:
                self.selectionChanged.emit(int(msg["block"]))
            self.selectionTarget.emit(msg.get("target"))
        elif t == "paste_image":
            try:
                data = base64.b64decode(msg["data"], validate=True)
            except (ValueError, KeyError, TypeError):
                return
            self.pasteImage.emit(str(msg.get("mime") or ""), str(msg.get("name") or "picture"), data)
        elif t == "request":
            self.requested.emit(str(msg.get("what")))
        elif t == "output_action":
            self.outputAction.emit(msg)
        elif t == "drop_file":
            try:
                data = base64.b64decode(msg.get("data") or "", validate=True)
            except (ValueError, TypeError):
                return
            self.fileDropped.emit(str(msg.get("name") or "data"), data)
        elif t == "edit_block":
            if isinstance(msg.get("pos"), int):
                self.blockEdit.emit(msg)
        elif t == "run":
            if msg.get("block"):
                self.runRequested.emit(str(msg["block"]), bool(msg.get("advance")))
        elif t == "complete":
            self.completeRequested.emit(str(msg.get("req")), str(msg.get("block") or ""), str(msg.get("text") or ""))
        elif t == "error":
            text = str(msg.get("message"))
            self.errors.append(text)
            log.error("editor error: %s", text)
            self.jsError.emit(text)
