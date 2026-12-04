"""The user guide (docs/) stays complete and its links work."""

import os
import re

import pytest

DOCS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "docs")
EDITOR_JS = os.path.join(os.path.dirname(DOCS), "pyreport", "editor_web", "src", "editor.js")
LINK = re.compile(r"\]\(([^)\s]+)\)")


def pages():
    return sorted(f for f in os.listdir(DOCS) if f.endswith(".md"))


def read(name):
    with open(os.path.join(DOCS, name), encoding="utf-8") as fh:
        return fh.read()


def slug(heading: str) -> str:
    """GitHub's anchor for a heading."""
    s = heading.strip().lower()
    s = re.sub(r"[^\w\- ]", "", s)
    return s.replace(" ", "-")


def anchors(name):
    return {slug(m) for m in re.findall(r"^#+\s+(.*)$", read(name), re.M)}


def test_links_and_anchors_resolve():
    bad = []
    for page in pages():
        for target in LINK.findall(read(page)):
            if re.match(r"^[a-z]+:", target):
                continue  # web links
            path, _, frag = target.partition("#")
            path = path or page
            if not os.path.isfile(os.path.join(DOCS, path)):
                bad.append("%s -> %s (no such page)" % (page, target))
            elif frag and frag not in anchors(path):
                bad.append("%s -> %s (no such heading)" % (page, target))
    assert not bad, bad


def test_every_page_is_in_the_index():
    linked = {t.partition("#")[0] for t in LINK.findall(read("index.md"))}
    assert set(pages()) - {"index.md"} <= linked


def test_every_slash_menu_entry_is_documented():
    with open(EDITOR_JS, encoding="utf-8") as fh:
        js = fh.read()
    block = js[js.index("const SLASH_ITEMS"):js.index("];", js.index("const SLASH_ITEMS"))]
    titles = re.findall(r'title:\s*"([^"]+)"', block)
    assert len(titles) > 15
    text = read("shortcuts.md")
    missing = [t for t in titles if t not in text]
    assert not missing, missing


pytest.importorskip("PySide6.QtWebEngineWidgets")


def test_every_menu_entry_and_shortcut_is_documented(tmp_path):
    import sys

    from PySide6.QtWidgets import QMessageBox

    from pyshared.security.trust import TrustStore

    from pyreport.app.controller import recovery_manager
    from pyreport.app.settings import AppSettings
    from pyreport.gui.main_window import MainWindow
    from test_gui import app

    app()
    w = MainWindow(AppSettings(str(tmp_path / "s.json")), recovery_manager(str(tmp_path / "rec")), check_recovery=False,
                   trust=TrustStore(str(tmp_path / "t.json"), id_key="document_id"))
    try:
        text = read("shortcuts.md")
        missing = []

        def walk(menu):
            for a in menu.actions():
                if a.isSeparator():
                    continue
                name = a.text().replace("&", "").split("\t")[0].strip()
                if name and name.rstrip("…") not in text:
                    missing.append(name)
                keys = a.shortcut().toString() or (a.text().split("\t")[1] if "\t" in a.text() else "")
                if keys and keys not in text:
                    missing.append("%s [%s]" % (name, keys))
                if a.menu() is not None:
                    walk(a.menu())

        for top in w.menuBar().actions():
            walk(top.menu())
        assert not missing, missing
    finally:
        w.close()
