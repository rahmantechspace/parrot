"""A small living parrot for windows (sidebar logo, onboarding, empty states).

It uses the same parrot as the desktop: the original illustration by default (blinks, glances around,
preens, looks toward the mouse), or the cartoon style. It notices when you hover, does a happy hop when
clicked, and dozes when you're away. It pauses itself when hidden.
"""

from __future__ import annotations

import time

from PySide6.QtCore import QPoint, QRectF, Qt, QTimer
from PySide6.QtGui import QCursor, QImage, QPainter
from PySide6.QtWidgets import QWidget


class LiveParrot(QWidget):
    def __init__(self, size: int = 36, parent=None, style: str = "classic"):
        super().__init__(parent)
        self.setFixedSize(size, size)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.bird = None
        self.rig = None
        self._state = None
        self._until = 0.0
        self._last_move = time.time()
        self._last_cursor = QPoint()
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.timeout.connect(self._tick)
        self.set_style(style)

    def set_style(self, style: str):
        self._state = None
        if style == "modern":
            from parrot.frontend.parrot.rig import ParrotRig
            self.rig, self.bird = ParrotRig(), None
        else:
            from parrot.frontend.parrot.bird import Bird
            dpr = self.devicePixelRatioF() or 2.0
            self.bird, self.rig = Bird(int(self.width() * 1.25 * dpr)), None
            self._dpr = dpr
        self._set("idle")
        self.update()

    # -------------------------------------------------------------- reactions
    def react(self, state: str = "happy", seconds: float = 1.4):
        """Show a mood for a moment (happy, confused, talking, listening…), then go back to idle."""
        self._set(state)
        self._until = time.time() + seconds

    def mousePressEvent(self, e):
        self.react("happy", 1.6)

    def _set(self, state: str):
        if state != self._state:
            self._state = state
            (self.rig or self.bird).set_state(state)

    # -------------------------------------------------------------- loop
    def showEvent(self, e):
        self._timer.start(33)
        super().showEvent(e)

    def hideEvent(self, e):
        self._timer.stop()
        super().hideEvent(e)

    def _tick(self):
        now = time.time()
        cur = QCursor.pos()
        if cur != self._last_cursor:
            self._last_cursor = cur
            self._last_move = now
        if self._until and now >= self._until:
            self._until = 0.0
        if not self._until:
            win = self.window()
            idle_for = now - self._last_move
            asleep = idle_for > 90 or (win is not None and not win.isActiveWindow() and idle_for > 20)
            self._set("paused" if asleep else "idle")
        center = self.mapToGlobal(self.rect().center())
        dx, dy = cur.x() - center.x(), cur.y() - center.y()
        if self.rig is not None:
            facing = 1 if dx >= 0 else -1
            self.rig.face(facing)
            self.rig.look(max(-1.0, min(1.0, abs(dx) / 300.0)), max(-1.0, min(1.0, dy / 300.0)))
        elif self.bird is not None and abs(dx) < 600 and abs(dy) < 600:
            s = self.bird.size
            self.bird.look_at(s / 2 + dx * self._dpr, s / 2 + dy * self._dpr)
        self.update()

    def paintEvent(self, _):
        g = QPainter(self)
        g.setRenderHint(QPainter.RenderHint.Antialiasing)
        g.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        s = self.width()
        now = time.time()
        if self.rig is not None:
            frame = s * 1.18
            self.rig.paint(g, QRectF((s - frame) / 2, s - frame, frame, frame), now, 0.0, 1 / 30)
            return
        im = self.bird.frame(now)
        img = QImage(im.tobytes("raw", "RGBA"), im.width, im.height, im.width * 4,
                     QImage.Format.Format_RGBA8888).copy()
        # the illustrated bird sits in the left ~60% of its frame, feet at ~91%: centre it, feet on the bottom
        frame = s * 1.25
        x = (s - frame * 0.76) / 2 - frame * 0.02
        y = s - frame * 0.93
        g.drawImage(QRectF(x, y, frame, frame), img)
