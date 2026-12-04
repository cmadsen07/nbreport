"""Driving the real PyReport window like a user: keys, mouse, menus, dialogs.

Everything goes through Qt's input events (``QTest``): typing reaches the
TipTap editor inside QtWebEngine as key presses, clicks land on the page at
an element's position, menus are opened by clicking the menu bar, shortcuts
go through Qt's shortcut handling and modal dialogs are operated through
their own widgets while they run.

The only things not driven are the operating system's own file pickers:
tests answer ``QFileDialog``'s static functions directly (``files`` below).

Headless by default (Qt's offscreen platform).  ``PYREPORT_TEST_SCREEN=1``
runs the same tests in real windows on the desktop; ``PYREPORT_TEST_SLOW=<ms>``
adds a pause after each action so they can be watched.
"""

from __future__ import annotations

import os
import time
import traceback
from collections import deque
from typing import Any, Callable, List, Optional

from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtGui import QKeySequence
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QAbstractButton, QApplication, QCheckBox, QComboBox, QDialog, QLineEdit, QMenu, QMessageBox, QPlainTextEdit,
    QSpinBox, QTextEdit, QWidget,
)

SCREEN = os.environ.get("PYREPORT_TEST_SCREEN") == "1"
SLOW = int(os.environ.get("PYREPORT_TEST_SLOW") or 0)

Key = Qt.Key
Mod = Qt.KeyboardModifier
LEFT = Qt.MouseButton.LeftButton


def plain(text: str) -> str:
    return text.replace("&", "").replace("…", "").replace("...", "").split("\t")[0].strip()


class UIError(AssertionError):
    pass


class Driver:
    def __init__(self, win):
        self.win = win
        self._handlers: "deque[tuple[str, Callable[[QWidget], Any]]]" = deque()
        self._handled: List[QWidget] = []   # the dialogs themselves: id() values get reused
        self.errors: List[str] = []
        self._timer = QTimer()
        self._timer.setInterval(40)
        self._timer.timeout.connect(self._poll_dialogs)
        self._timer.start()

    # ------------------------------------------------------------ time
    def reactivate(self) -> None:
        """What a window manager does when a dialog or menu closes: the main window is active again.

        The offscreen platform leaves no active window, and then window shortcuts
        (Ctrl+L, F5, …) do nothing and text fields cannot take the focus.
        """
        if (QApplication.activeWindow() is None and QApplication.activeModalWidget() is None
                and QApplication.activePopupWidget() is None and self.win.isVisible()):
            self.win.activateWindow()

    def pump(self, seconds: float = 0.05) -> None:
        end = time.monotonic() + seconds
        while True:
            QApplication.processEvents()
            self.reactivate()
            if time.monotonic() >= end:
                break
            time.sleep(0.01)

    def pace(self) -> None:
        self.pump(max(0.02, SLOW / 1000.0))

    def wait(self, predicate: Callable[[], Any], timeout: float = 15.0, what: str = "") -> Any:
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            QApplication.processEvents()
            self.reactivate()
            self.raise_errors()
            got = predicate()
            if got:
                return got
            time.sleep(0.02)
        self.raise_errors()
        got = predicate()
        if not got:
            raise UIError("timed out waiting for %s" % (what or getattr(predicate, "__name__", "a condition")))
        return got

    # ------------------------------------------------------------ the page
    @property
    def page_widget(self) -> QWidget:
        return self.win.editor.focusProxy() or self.win.editor

    def js(self, code: str) -> Any:
        from test_gui import js

        return js(self.win, code)

    def point(self, selector: str, index: int = 0, dx: float = 0.5, dy: float = 0.5) -> QPoint:
        """The position of the *index*-th element matching *selector*, scrolled into view (widget coordinates)."""
        r = self.js("(() => { const e = document.querySelectorAll(%r)[%d]; if (!e) return null; "
                    "e.scrollIntoView({block: 'center', inline: 'nearest'}); const b = e.getBoundingClientRect(); "
                    "return [b.left, b.top, b.width, b.height]; })()" % (selector, index))
        if not r:
            raise UIError("nothing on the page matches %s [%d]" % (selector, index))
        self.pump(0.05)
        r = self.js("(() => { const b = document.querySelectorAll(%r)[%d].getBoundingClientRect(); "
                    "return [b.left, b.top, b.width, b.height]; })()" % (selector, index))
        return QPoint(int(r[0] + r[2] * dx), int(r[1] + r[3] * dy))

    def click(self, selector: str, index: int = 0, double: bool = False, dx: float = 0.5, dy: float = 0.5,
              modifiers=Mod.NoModifier) -> None:
        p = self.point(selector, index, dx, dy)
        w = self.page_widget
        if double:
            self._double_click(w, p, modifiers)
        else:
            QTest.mouseClick(w, LEFT, modifiers, p)
        self.pace()

    _stamp = 0

    def _double_click(self, w: QWidget, p: QPoint, modifiers) -> None:
        """A real double-click: press, release, second press, release a few milliseconds apart.

        QTest moves its event clock forward after every release precisely so that
        clicks never become double-clicks, so these events carry their own times.
        """
        from PySide6.QtCore import QEvent, QPointF
        from PySide6.QtGui import QMouseEvent

        Driver._stamp = max(Driver._stamp + 5000, int(time.monotonic() * 1000))
        local = QPointF(p)
        glob = QPointF(w.mapToGlobal(p))
        # QtWebEngine takes the DblClick event itself as the second press
        steps = [(QEvent.Type.MouseButtonPress, LEFT), (QEvent.Type.MouseButtonRelease, Qt.MouseButton.NoButton),
                 (QEvent.Type.MouseButtonDblClick, LEFT), (QEvent.Type.MouseButtonRelease, Qt.MouseButton.NoButton)]
        for k, (kind, buttons) in enumerate(steps):
            ev = QMouseEvent(kind, local, glob, LEFT, buttons, modifiers)
            ev.setTimestamp(Driver._stamp + 20 * k)
            QApplication.sendEvent(w, ev)
        Driver._stamp += 200

    def drag(self, selector: str, dx: int, dy: int, index: int = 0) -> None:
        p = self.point(selector, index)
        w = self.page_widget
        QTest.mousePress(w, LEFT, Mod.NoModifier, p)
        steps = 8
        for k in range(1, steps + 1):
            QTest.mouseMove(w, QPoint(p.x() + dx * k // steps, p.y() + dy * k // steps))
            self.pump(0.02)
        QTest.mouseRelease(w, LEFT, Mod.NoModifier, QPoint(p.x() + dx, p.y() + dy))
        self.pace()

    def type(self, text: str) -> None:
        """Type into whatever has the keyboard focus on the page (Enter for new lines)."""
        w = self.page_widget
        for k, line in enumerate(text.split("\n")):
            if k:
                QTest.keyClick(w, Key.Key_Return)
            if line:
                QTest.keyClicks(w, line, Mod.NoModifier, 0)
        self.pace()

    def key(self, key, modifiers=Mod.NoModifier, times: int = 1) -> None:
        for _ in range(times):
            QTest.keyClick(self.page_widget, key, modifiers)
        self.pace()

    def shortcut(self, sequence: str) -> None:
        """A key combination as the user presses it while in the document (Qt shortcuts included)."""
        combo = QKeySequence(sequence)[0]
        QTest.keyClick(self.page_widget, combo.key(), combo.keyboardModifiers())
        self.pace()

    def text(self) -> str:
        return self.js("document.querySelector('.ProseMirror').innerText")

    # ------------------------------------------------------------ menus
    def menu(self, *path: str) -> None:
        """Open a menu bar menu with the mouse and click an entry (sub-menus by further names)."""
        mb = self.win.menuBar()
        top = next((a for a in mb.actions() if plain(a.text()) == plain(path[0])), None)
        if top is None:
            raise UIError("no menu %r" % path[0])
        QTest.mouseClick(mb, LEFT, Mod.NoModifier, mb.actionGeometry(top).center())
        menu: QMenu = top.menu()
        self.wait(menu.isVisible, 5, "the %s menu to open" % path[0])
        for name in path[1:]:
            act = next((a for a in menu.actions() if plain(a.text()) == plain(name)), None)
            if act is None:
                menu.hide()
                raise UIError("no entry %r in %s (entries: %s)" % (name, path[0],
                                                                  [plain(a.text()) for a in menu.actions()]))
            if not act.isEnabled():
                menu.hide()
                raise UIError("%r is disabled" % name)
            if act.menu() is not None:
                QTest.mouseClick(menu, LEFT, Mod.NoModifier, menu.actionGeometry(act).center())
                menu = act.menu()
                self.wait(menu.isVisible, 5, "the %s sub-menu" % name)
                continue
            # a click that opens a modal dialog returns once the dialog is done (handlers run meanwhile)
            QTest.mouseClick(menu, LEFT, Mod.NoModifier, menu.actionGeometry(act).center())
        self.pace()

    def show_dock(self, dock, *menu_path: str) -> None:
        """Show a dock through its View menu entry (only if it is closed: the entry toggles) and bring it to the front."""
        if not dock.toggleViewAction().isChecked():
            self.menu(*menu_path)
        dock.raise_()
        self.wait(lambda: dock.isVisible() and dock.widget().isVisible(), 5, "the %s dock" % dock.windowTitle())

    # ------------------------------------------------------------ dialogs
    def on_dialog(self, handler: Callable[[QWidget], Any], title: str = "") -> None:
        """Answer the next modal dialog (whose title contains *title*) with *handler(dialog)*."""
        self._handlers.append((title, handler))

    def expect_no_pending(self) -> None:
        if self._handlers:
            raise UIError("dialogs that never appeared: %s" % [t for t, _ in self._handlers])

    UNEXPECTED_AFTER = 8.0  # seconds an unanswered dialog may stay open before the test fails

    def _poll_dialogs(self) -> None:
        dlg = QApplication.activeModalWidget()
        if dlg is None or any(h is dlg for h in self._handled) or not dlg.isVisible():
            self._waiting = None
            return
        match = next((k for k, (t, _h) in enumerate(self._handlers)
                      if not t or t.lower() in dlg.windowTitle().lower()), None)
        if match is None:
            # nobody answers this dialog: fail the test instead of hanging in its event loop
            seen = getattr(self, "_waiting", None)
            if seen is None or seen[0] != id(dlg):
                self._waiting = (id(dlg), time.monotonic())
            elif time.monotonic() - seen[1] > self.UNEXPECTED_AFTER:
                text = dlg.text() if isinstance(dlg, QMessageBox) else ""
                self.errors.append("unexpected dialog %r: %s" % (dlg.windowTitle(), text))
                self._handled.append(dlg)
                if isinstance(dlg, QMessageBox):
                    dlg.done(QMessageBox.StandardButton.Cancel)
                elif isinstance(dlg, QDialog):
                    dlg.reject()
                else:
                    dlg.close()
            return
        title, handler = self._handlers[match]
        del self._handlers[match]
        self._handled.append(dlg)
        self._timer.stop()  # no nested polling while the handler drives the dialog
        try:
            self.pump(0.05)
            handler(dlg)
        except Exception:
            self.errors.append("in the dialog %r: %s" % (dlg.windowTitle(), traceback.format_exc()))
            if dlg.isVisible() and isinstance(dlg, QDialog):
                dlg.reject()
        finally:
            self._timer.start()

    def raise_errors(self) -> None:
        if self.errors:
            errors, self.errors = self.errors, []
            raise UIError("\n".join(errors))

    # ------------------------------------------------------------ widgets
    def button(self, dlg: QWidget, text: str) -> QAbstractButton:
        want = plain(text).lower()
        buttons = [b for b in dlg.findChildren(QAbstractButton) if b.isVisible()]
        for b in buttons:
            if plain(b.text()).lower() == want:
                return b
        for b in buttons:
            if plain(b.text()).lower().startswith(want):
                return b
        raise UIError("no button %r in %r (buttons: %s)" % (text, dlg.windowTitle(), [b.text() for b in buttons]))

    def press(self, dlg: QWidget, text: str) -> None:
        b = self.button(dlg, text)
        QTest.mouseClick(b, LEFT, Mod.NoModifier, b.rect().center())
        self.pace()

    def fill(self, widget: QWidget, text: str) -> None:
        """Click into a text field, select what is there and type."""
        QTest.mouseClick(widget, LEFT, Mod.NoModifier, widget.rect().center())
        widget.setFocus()
        QTest.keyClick(widget, Key.Key_A, Mod.ControlModifier)
        QTest.keyClick(widget, Key.Key_Delete)
        if text:
            if isinstance(widget, (QPlainTextEdit, QTextEdit)):
                for k, line in enumerate(text.split("\n")):
                    if k:
                        QTest.keyClick(widget, Key.Key_Return)
                    QTest.keyClicks(widget, line)
            else:
                QTest.keyClicks(widget, text)
        self.pace()

    def choose(self, combo: QComboBox, text: str) -> None:
        """Pick a combo box entry with the keyboard."""
        idx = next((k for k in range(combo.count()) if combo.itemText(k) == text or
                    combo.itemText(k).startswith(text)), -1)
        if idx < 0:
            raise UIError("no %r in the list (%s)" % (text, [combo.itemText(k) for k in range(combo.count())]))
        combo.setFocus()
        QTest.keyClick(combo, Key.Key_Home)
        for _ in range(idx):
            QTest.keyClick(combo, Key.Key_Down)
        if combo.currentIndex() != idx:
            raise UIError("could not choose %r" % text)
        self.pace()

    def tick(self, box: QCheckBox, on: bool = True) -> None:
        if box.isChecked() != on:
            QTest.mouseClick(box, LEFT, Mod.NoModifier, QPoint(8, box.height() // 2))
        if box.isChecked() != on:
            raise UIError("could not %s %r" % ("tick" if on else "untick", box.text()))
        self.pace()

    def spin(self, box: QSpinBox, value: int) -> None:
        self.fill(box.lineEdit() if hasattr(box, "lineEdit") and box.lineEdit() else box, str(value))
        QTest.keyClick(box, Key.Key_Tab)
        if box.value() != value:
            raise UIError("the spin box shows %d, not %d" % (box.value(), value))

    def find(self, dlg: QWidget, cls, index: int = 0, name: Optional[str] = None):
        items = [w for w in dlg.findChildren(cls) if w.isVisible() and (name is None or w.objectName() == name)]
        if index >= len(items):
            raise UIError("%r has no visible %s #%d" % (dlg.windowTitle(), cls.__name__, index))
        return items[index]

    def message_answer(self, text: str) -> Callable[[QWidget], None]:
        """A handler clicking *text* in a message box."""
        return lambda dlg: self.press(dlg, text)

    def close(self) -> None:
        self._timer.stop()
