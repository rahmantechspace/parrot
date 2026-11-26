"""Base class for Parrot's floating windows (parrot, bubble, menu, answer card, notch island).

They are frameless, per-pixel transparent, always on top, on every Space / virtual desktop, and they never
take keyboard focus - so the text cursor stays in the user's app while they click Parrot's buttons.
"""

from __future__ import annotations

import sys

from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QCursor, QGuiApplication
from PySide6.QtWidgets import QWidget

from parrot.backend import platform as _platform

MA_NOACTIVATE = 3
WM_MOUSEACTIVATE = 0x0021


def native_windows() -> bool:
    """True when windows are real OS windows (not the offscreen/minimal test backends): only then may the
    native handle be touched (an NSView on macOS, an HWND on Windows)."""
    return QGuiApplication.platformName() in ("cocoa", "windows")


class FloatingWindow(QWidget):
    def __init__(self, interactive: bool = True, level: str = "floating", parent=None):
        flags = (Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool | Qt.WindowType.WindowStaysOnTopHint
                 | Qt.WindowType.WindowDoesNotAcceptFocus | Qt.WindowType.NoDropShadowWindowHint)
        if not interactive:
            flags |= Qt.WindowType.WindowTransparentForInput
        super().__init__(parent, flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_MacAlwaysShowToolWindow)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._interactive = interactive
        self._level = level
        self._native_done = False

    def showEvent(self, e):
        super().showEvent(e)
        if not self._native_done:
            self._native_done = True
            if native_windows():
                _platform.get().make_floating(self, interactive=self._interactive, level=self._level)

    def nativeEvent(self, event_type, message):
        # Windows: a click must not activate this window (Tk/Qt would otherwise steal focus on click).
        if sys.platform == "win32" and event_type == b"windows_generic_MSG":
            try:
                import ctypes.wintypes as wt
                msg = wt.MSG.from_address(int(message))
                if msg.message == WM_MOUSEACTIVATE:
                    return True, MA_NOACTIVATE
            except Exception:
                pass   # not a message we can read: Qt handles it (runs for every native event, so no logging)
        return super().nativeEvent(event_type, message)

    # ------------------------------------------------------------------ geometry helpers
    @staticmethod
    def screen_rect(point: QPoint | None = None) -> QRect:
        """Available (work) area of the screen containing `point` (default: the mouse)."""
        pt = point or QCursor.pos()
        screen = QGuiApplication.screenAt(pt) or QGuiApplication.primaryScreen()
        return screen.availableGeometry()

    @staticmethod
    def full_screen_rect(point: QPoint | None = None) -> QRect:
        pt = point or QCursor.pos()
        screen = QGuiApplication.screenAt(pt) or QGuiApplication.primaryScreen()
        return screen.geometry()

    def clamp_to_screen(self, x: int, y: int, margin: int = 6) -> QPoint:
        r = self.screen_rect(QPoint(x + self.width() // 2, y + self.height() // 2))
        x = max(r.left() + margin, min(x, r.right() - self.width() - margin))
        y = max(r.top() + margin, min(y, r.bottom() - self.height() - margin))
        return QPoint(x, y)
