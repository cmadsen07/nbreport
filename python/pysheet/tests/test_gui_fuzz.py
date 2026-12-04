"""Randomised GUI test: long sequences of real key and mouse events, checked
after every action against an independent model of what the cells should hold.

It checks that
* every edit lands in the right cell with the right content (nothing is lost),
* each user action is exactly one undo step, and undo/redo restore contents,
* a formula cell never looks empty,
* no Python exception is raised inside the GUI.

Run more seeds / steps with:  PYSHEET_FUZZ_SEEDS=50 PYSHEET_FUZZ_STEPS=400 pytest tests/test_gui_fuzz.py
"""

import os
import random
import sys
import time

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QAbstractItemView, QApplication

from pysheet.app.recovery import RecoveryManager
from pysheet.app.settings import AppSettings
from pysheet.core.cell import CalcState
from pysheet.core.parsing import edit_text, parse_input
from pysheet.gui.grid import CellEditor
from pysheet.gui.main_window import MainWindow
from pysheet.kernel.addressing import format_cell, format_range
from pysheet.security.trust import TrustStore

from test_gui import no_modal_dialogs  # noqa: F401 - autouse fixture re-export

ROWS, COLS = 7, 5
SEEDS = int(os.environ.get("PYSHEET_FUZZ_SEEDS", "6"))
STEPS = int(os.environ.get("PYSHEET_FUZZ_STEPS", "120"))

PLAIN = ["42", "-1.5", "3e2", "hello", "True", "2026-01-02", "[1, 2]", "'007", "x y", "0", "abc123", "1_000"]
FORMULAS = ["=1+2", '=cell("A1")', "=len('abc')", '=cell("B2") or 0', "=2 ** 8", "=None", "=x = 3", '=sum(v or 0 for v in cells("A1:A3"))']


def sig(content):
    if content.is_blank:
        return None
    return (content.kind.value, content.source, repr(content.value))


class Driver:
    def __init__(self, win, seed):
        self.win = win
        self.rng = random.Random(seed)
        self.sid = win.current_sheet_id
        self.states = [{}]
        self.pos = 0
        self.log = []

    # ------------------------------------------------------------ helpers
    @property
    def view(self):
        return self.win.view

    @property
    def expect(self):
        return self.states[self.pos]

    def settle(self):
        for _ in range(3):
            QApplication.processEvents()

    def cell_xy(self):
        return self.rng.randrange(ROWS), self.rng.randrange(COLS)

    def center(self, r, c):
        return self.view.visualRect(self.win.model.index(r, c)).center()

    def click(self, r, c):
        QTest.mouseClick(self.view.viewport(), Qt.LeftButton, Qt.NoModifier, self.center(r, c))
        self.settle()

    def drag(self, a, b):
        vp = self.view.viewport()
        QTest.mousePress(vp, Qt.LeftButton, Qt.NoModifier, self.center(*a))
        p = QPointF(self.center(*b))
        QApplication.sendEvent(vp, QMouseEvent(QEvent.MouseMove, p, vp.mapToGlobal(p), Qt.NoButton, Qt.LeftButton, Qt.NoModifier))
        QTest.mouseRelease(vp, Qt.LeftButton, Qt.NoModifier, self.center(*b))
        self.settle()

    def start_typing(self, text):
        self.view.setFocus()
        QTest.keyClicks(self.view, text[0])
        editor = QApplication.focusWidget()
        assert isinstance(editor, CellEditor), "typing did not open the cell editor (focus: %r)" % editor
        if len(text) > 1:
            QTest.keyClicks(editor, text[1:])
        return editor

    def commit(self, changes):
        """Record an expected change (dict (r, c) -> signature or None) as one undo step."""
        new = dict(self.expect)
        for rc, s in changes.items():
            if s is None:
                new.pop(rc, None)
            else:
                new[rc] = s
        if new != self.expect:
            del self.states[self.pos + 1:]
            self.states.append(new)
            self.pos += 1

    def text_sig(self, text):
        return sig(parse_input(text))

    def any_text(self):
        return self.rng.choice(PLAIN + FORMULAS)

    # ------------------------------------------------------------ actions
    def act_type_enter(self):
        r, c = self.cell_xy()
        text = self.any_text()
        self.click(r, c)
        editor = self.start_typing(text)
        QTest.keyClick(editor, self.rng.choice([Qt.Key_Return, Qt.Key_Tab]))
        self.commit({(r, c): self.text_sig(text)})
        return "type %s <- %r" % (format_cell(r, c), text)

    def act_type_escape(self):
        r, c = self.cell_xy()
        self.click(r, c)
        editor = self.start_typing(self.any_text())
        QTest.keyClick(editor, Qt.Key_Escape)
        return "type+esc %s" % format_cell(r, c)

    def act_type_then_click(self):
        r, c = self.cell_xy()
        r2, c2 = self.cell_xy()
        text = self.rng.choice(PLAIN + ["=1+2", "=len('abc')", "=2 ** 8"])
        self.click(r, c)
        editor = self.start_typing(text)
        self.click(r2, c2)
        if (r2, c2) == (r, c):
            # Clicking the cell being edited keeps editing (as in Excel).
            assert self.view.state() == QAbstractItemView.EditingState, "click on the edited cell closed the editor"
            QTest.keyClick(editor, Qt.Key_Return)
            self.settle()
        self.commit({(r, c): self.text_sig(text)})
        return "type %s <- %r then click %s" % (format_cell(r, c), text, format_cell(r2, c2))

    def act_point(self):
        r, c = self.cell_xy()
        a, b = self.cell_xy(), self.cell_xy()
        prefix = self.rng.choice(["=", "=2 * ", "=abs("])
        self.click(r, c)
        editor = self.start_typing(prefix)
        if self.rng.random() < 0.5 or a == b:
            self.click(*a)
            ref = 'cell("%s")' % format_cell(*a)
        else:
            self.drag(a, b)
            ref = 'cells("%s")' % format_range(min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1]))
        assert self.view.state() == QAbstractItemView.EditingState, "pointing closed the editor"
        assert editor.toPlainText() == prefix + ref, "pointing produced %r" % editor.toPlainText()
        tail = ")" if prefix.endswith("(") else ""
        if tail:
            QTest.keyClicks(editor, tail)
        QTest.keyClick(editor, Qt.Key_Return)
        self.commit({(r, c): self.text_sig(prefix + ref + tail)})
        return "point %s <- %s%s%s" % (format_cell(r, c), prefix, ref, tail)

    def _bar_type(self, text):
        bar = self.win.formula_bar.editor
        bar.setFocus()
        self.settle()
        bar.selectAll()
        QTest.keyClicks(bar, text)
        return bar

    def act_bar_enter(self):
        r, c = self.cell_xy()
        text = self.any_text()
        self.click(r, c)
        bar = self._bar_type(text)
        QTest.keyClick(bar, Qt.Key_Return)
        self.commit({(r, c): self.text_sig(text)})
        return "bar %s <- %r" % (format_cell(r, c), text)

    def act_bar_then_click(self):
        r, c = self.cell_xy()
        r2, c2 = self.cell_xy()
        text = self.rng.choice(PLAIN + ["=1+2", "=2 ** 8"])
        self.click(r, c)
        self._bar_type(text)
        self.click(r2, c2)
        self.commit({(r, c): self.text_sig(text)})
        return "bar %s <- %r then click %s" % (format_cell(r, c), text, format_cell(r2, c2))

    def act_bar_escape(self):
        r, c = self.cell_xy()
        self.click(r, c)
        bar = self._bar_type(self.any_text())
        QTest.keyClick(bar, Qt.Key_Escape)
        return "bar+esc %s" % format_cell(r, c)

    def act_f2_append(self):
        r, c = self.cell_xy()
        self.click(r, c)
        old = edit_text(self.win.controller.wb.content((self.sid, r, c)))
        self.view.setFocus()
        QTest.keyClick(self.view, Qt.Key_F2)
        editor = QApplication.focusWidget()
        assert isinstance(editor, CellEditor), "F2 did not open the editor"
        assert editor.toPlainText() == old, "F2 editor shows %r instead of %r" % (editor.toPlainText(), old)
        QTest.keyClicks(editor, "1")
        QTest.keyClick(editor, Qt.Key_Return)
        self.commit({(r, c): self.text_sig(old + "1")})
        return "F2 %s append" % format_cell(r, c)

    def act_delete(self):
        a, b = self.cell_xy(), self.cell_xy()
        region = (min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1]))
        self.view.select_region(region)
        self.view.setFocus()
        self.win.actions["edit.clear"].trigger()
        self.commit({(r, c): None for r in range(region[0], region[2] + 1) for c in range(region[1], region[3] + 1)})
        return "delete %s" % format_range(*region)

    def act_copy_paste(self):
        a = self.cell_xy()
        h, w = self.rng.randrange(1, 3), self.rng.randrange(1, 3)
        src = (a[0], a[1], min(ROWS - 1, a[0] + h - 1), min(COLS - 1, a[1] + w - 1))
        h, w = src[2] - src[0] + 1, src[3] - src[1] + 1
        dr, dc = self.rng.randrange(ROWS - h + 1), self.rng.randrange(COLS - w + 1)
        self.view.select_region(src)
        self.view.setFocus()
        self.win.actions["edit.copy"].trigger()
        before = dict(self.expect)
        self.view.go_to(dr, dc)
        self.win.actions["edit.paste"].trigger()
        self.commit({(dr + i, dc + j): before.get((src[0] + i, src[1] + j)) for i in range(h) for j in range(w)})
        return "copy %s -> %s" % (format_range(*src), format_cell(dr, dc))

    def act_undo(self):
        self.view.setFocus()
        self.win.actions["edit.undo"].trigger()
        if self.pos > 0:
            self.pos -= 1
        return "undo"

    def act_redo(self):
        self.view.setFocus()
        self.win.actions["edit.redo"].trigger()
        if self.pos < len(self.states) - 1:
            self.pos += 1
        return "redo"

    ACTIONS = [("type_enter", 5), ("type_escape", 1), ("type_then_click", 3), ("point", 3), ("bar_enter", 3),
               ("bar_then_click", 2), ("bar_escape", 1), ("f2_append", 2), ("delete", 1), ("copy_paste", 2),
               ("undo", 3), ("redo", 2)]

    # ------------------------------------------------------------ checks
    def check(self):
        self.settle()
        wb = self.win.controller.wb
        assert self.view.state() != QAbstractItemView.EditingState, "an editor was left open"
        actual = {}
        for (r, c), cell in wb.sheet(self.sid).cells.items():
            s = sig(cell.content())
            if s is not None:
                actual[(r, c)] = s
        if actual != self.expect:
            diff = {format_cell(*k): (self.expect.get(k), actual.get(k))
                    for k in set(actual) | set(self.expect) if self.expect.get(k) != actual.get(k)}
            raise AssertionError("cell contents differ (expected, actual): %r" % diff)
        assert len(self.win.controller.stack.history()) == self.pos, "undo steps: %d, expected %d" % (
            len(self.win.controller.stack.history()), self.pos)
        for (r, c), s in actual.items():
            if s[0] == "formula":
                shown = self.win.model.data(self.win.model.index(r, c))
                assert shown not in ("", None), "formula in %s is displayed as an empty cell" % format_cell(r, c)
                assert self.win.model.paint_info(r, c)[2] == shown

    def wait_engine(self, timeout=30):
        e = self.win.controller.engine
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            QApplication.processEvents()
            e.process_messages(0.01)
            if e.initialized and not e.busy and not e._initializing and not e._dispatchable():
                QApplication.processEvents()
                return
        raise AssertionError("engine did not settle")

    def check_calculated(self):
        wb = self.win.controller.wb
        if not any(s[0] == "formula" for s in self.expect.values()):
            return
        self.wait_engine()
        for (r, c), s in self.expect.items():
            if s[0] == "formula":
                cell = wb.cell((self.sid, r, c))
                assert cell.state in (CalcState.FRESH, CalcState.ERROR), "%s not calculated: %s" % (format_cell(r, c), cell.state)

    def run(self, steps):
        names = [n for n, w in self.ACTIONS for _ in range(w)]
        for i in range(steps):
            name = self.rng.choice(names)
            try:
                desc = getattr(self, "act_" + name)()
                self.log.append(desc)
                self.check()
                if i % 15 == 14:
                    self.check_calculated()
                    self.check()
            except AssertionError as exc:
                raise AssertionError("step %d (%s) failed: %s\nlast actions:\n  %s" % (
                    i, name, exc, "\n  ".join(self.log[-8:]))) from None
        # finally: undo everything, redo everything
        while self.pos > 0:
            self.act_undo()
        self.check()
        while self.pos < len(self.states) - 1:
            self.act_redo()
        self.check()
        self.check_calculated()


@pytest.mark.parametrize("seed", range(SEEDS))
def test_random_gui_session(qtbot, tmp_path, seed):
    errors = []
    old_hook = sys.excepthook
    sys.excepthook = lambda t, e, tb: errors.append("%s: %s" % (t.__name__, e))
    win = MainWindow(AppSettings(str(tmp_path / "settings.json")), TrustStore(str(tmp_path / "trust.json")),
                     recovery=RecoveryManager(str(tmp_path / "rec")), check_recovery=False)
    qtbot.addWidget(win)
    win.resize(1200, 800)
    win.show()
    win.settings.set("adjust_references_on_copy", "never")  # the model copies formulas as is
    QApplication.processEvents()
    try:
        Driver(win, seed).run(STEPS)
        assert not errors, "exceptions inside the GUI: %r" % errors[:5]
    finally:
        sys.excepthook = old_hook
        win.controller.stack.mark_clean()
        win.close()
