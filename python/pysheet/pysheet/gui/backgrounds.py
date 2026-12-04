"""Editing background pictures (pictures behind the cells).

Normally a background picture is only painted (by ``SheetView``) and every
click goes to the cells on top of it.  To move or resize one, the user picks
*Move or resize* from its context menu: a :class:`BackgroundEditFrame` then
covers the picture, takes the mouse and keyboard, and hands control back to
the grid when the user presses Enter or Esc, or clicks somewhere else.
"""

from __future__ import annotations

from typing import Optional, Tuple

from PySide6.QtCore import QPoint, QRect, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QApplication, QWidget

HANDLE = 12
HINT = ("Drag to move, drag the corner to resize (hold Shift for free proportions), arrow keys nudge "
        "(Shift: 10 px). Enter or Esc when done.")


class BackgroundEditFrame(QWidget):
    """A frame over one background picture while it is being moved or resized."""

    def __init__(self, window, index: int):
        view = window.view
        super().__init__(view.viewport())
        self.window = window
        self.view = view
        self.sheet_id = window.current_sheet_id
        self.index = index
        self._drag: Optional[Tuple[str, QPoint, QRect, bool]] = None
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.SizeAllCursor)
        view.editing_background = index
        self.sync()
        self.show()
        self.raise_()
        self.setFocus(Qt.OtherFocusReason)

    # ------------------------------------------------------------ model
    @property
    def picture(self):
        pics = self.window.controller.wb.sheet(self.sheet_id).backgrounds
        return pics[self.index] if 0 <= self.index < len(pics) else None

    def sync(self) -> None:
        """Follow the model (after undo, scrolling, zoom)."""
        pic = self.picture
        if pic is None:
            self.window.end_background_edit()
            return
        if self._drag is None:
            self.setGeometry(self.view.background_rect(pic))
        self.update()

    # ------------------------------------------------------------ paint
    def paintEvent(self, event):
        pic = self.picture
        if pic is None:
            return
        painter = QPainter(self)
        try:
            rect = self.rect()
            pix = self.view.background_pixmap(pic, rect.size())
            if pix is not None:
                painter.setOpacity(max(0.35, pic.opacity * 0.85))
                painter.drawPixmap(0, 0, pix)
                painter.setOpacity(1.0)
            painter.setPen(QPen(QColor("#1a73e8"), 2, Qt.DashLine))
            painter.setBrush(Qt.NoBrush)
            painter.drawRect(rect.adjusted(1, 1, -2, -2))
            painter.fillRect(QRect(rect.right() - HANDLE + 1, rect.bottom() - HANDLE + 1, HANDLE - 1, HANDLE - 1),
                             QColor("#1a73e8"))
        finally:
            painter.end()

    # ------------------------------------------------------------ mouse
    def _in_handle(self, pos: QPoint) -> bool:
        return pos.x() >= self.width() - HANDLE - 2 and pos.y() >= self.height() - HANDLE - 2

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton:
            return super().mousePressEvent(event)
        pos = event.position().toPoint()
        # Positions in the viewport's coordinates: they stay valid while the frame moves.
        self._drag = ("resize" if self._in_handle(pos) else "move", self.mapToParent(pos), self.geometry(),
                      bool(event.modifiers() & Qt.ShiftModifier))

    def mouseMoveEvent(self, event):
        if self._drag is None:
            self.setCursor(Qt.SizeFDiagCursor if self._in_handle(event.position().toPoint()) else Qt.SizeAllCursor)
            return
        self._apply_drag(event)

    def _apply_drag(self, event) -> None:
        mode, start, geom, _ = self._drag
        delta = self.mapToParent(event.position().toPoint()) - start
        if mode == "move":
            self.move(geom.topLeft() + delta)
            return
        free = bool(event.modifiers() & Qt.ShiftModifier)
        w = max(8, geom.width() + delta.x())
        h = max(8, geom.height() + delta.y()) if free else max(8, int(round(w * self.picture.aspect)))
        self.resize(w, h)

    def mouseReleaseEvent(self, event):
        if self._drag is None:
            return
        self._apply_drag(event)
        mode, _, geom, _ = self._drag
        self._drag = None
        if self.geometry() != geom:
            if mode == "move":
                self.commit_position(self.pos())
            else:
                z = self.view.zoom or 1.0
                self._update("Resize background picture", width=max(8, int(round(self.width() / z))),
                             height=max(8, int(round(self.height() / z))))
        self.sync()

    def mouseDoubleClickEvent(self, event):
        self.window.end_background_edit()

    def contextMenuEvent(self, event):
        self.window.background_menu(self.index, event.globalPos())

    # ------------------------------------------------------------ keyboard
    def keyPressEvent(self, event):
        key = event.key()
        if key in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Escape):
            self.window.end_background_edit()
            return
        if key in (Qt.Key_Delete, Qt.Key_Backspace):
            self.window.delete_background(self.index)
            return
        steps = {Qt.Key_Left: (-1, 0), Qt.Key_Right: (1, 0), Qt.Key_Up: (0, -1), Qt.Key_Down: (0, 1)}
        if key in steps:
            n = 10 if event.modifiers() & Qt.ShiftModifier else 1
            pic = self.picture
            self._update("Move background picture", dx=pic.dx + steps[key][0] * n, dy=pic.dy + steps[key][1] * n)
            return
        super().keyPressEvent(event)

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        # A click on the grid (or anywhere else) ends editing; a context menu
        # of the frame itself does not.
        QTimer.singleShot(0, self._maybe_end)

    def _maybe_end(self) -> None:
        if self.window.background_editor is not self:
            return
        if QApplication.activePopupWidget() is not None or QApplication.focusWidget() is self:
            return
        self.window.end_background_edit()

    # ------------------------------------------------------------ edits
    def _update(self, label: str, **changes) -> None:
        self.window._guard(lambda: self.window.controller.update_background(self.sheet_id, self.index, label, **changes))

    def commit_position(self, top_left: QPoint) -> None:
        """Store a new position: anchored to the cell under the top-left
        corner, plus the offset into that cell (so the picture stays put
        when columns to its left are resized)."""
        pic = self.picture
        view = self.view
        z = view.zoom or 1.0
        hh, vh = view.horizontalHeader(), view.verticalHeader()
        col = hh.logicalIndexAt(top_left.x())
        row = vh.logicalIndexAt(top_left.y())
        if col < 0 or row < 0:
            # top-left corner outside the visible grid: keep the anchor, move the offset
            old = view.background_rect(pic).topLeft()
            d = top_left - old
            self._update("Move background picture", dx=pic.dx + int(round(d.x() / z)), dy=pic.dy + int(round(d.y() / z)))
            return
        dx = int(round((top_left.x() - (hh.sectionPosition(col) - hh.offset())) / z))
        dy = int(round((top_left.y() - (vh.sectionPosition(row) - vh.offset())) / z))
        self._update("Move background picture", row=row, col=col, dx=dx, dy=dy)
