"""Little bugs for the parrot to hunt: a ladybird or a small green beetle scurrying along the bottom of the screen.

Each bug is its own tiny click-through window, drawn in code (crisp at any size): a shiny shell, a head,
antennae and six legs that move in a tripod gait as it runs. It wanders: short dashes, little stops, the
odd change of direction. The parrot (life.py) flies down, hops after it, pecks, and carries it home.
"""

from __future__ import annotations

import math
import random
import time

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QRadialGradient

from parrot.frontend.floating import FloatingWindow

W, H = 40, 30
KINDS = {
    #             shell        shell edge   spots       head
    "ladybird": ("#E0312B", "#9E1B17", "#1B1716", "#1B1716"),
    "beetle":   ("#3FA34D", "#1E6B3A", None, "#173A22"),
}


def paint_bug(g: QPainter, cx: float, cy: float, kind: str, heading: int, gait: float, scale: float = 1.0,
              legs: bool = True) -> None:
    """Draw a bug centred at (cx, cy), seen from slightly above, walking right (+1) or left (-1)."""
    shell, edge, spots, head = KINDS.get(kind, KINDS["ladybird"])
    g.save()
    g.translate(cx, cy)
    g.scale(heading * scale, scale)
    # legs: three per side, a tripod gait
    if legs:
        pen = QPen(QColor("#1B1716"), 1.1, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        g.setPen(pen)
        for i, x in enumerate((-3.5, 0.0, 3.5)):
            swing = math.sin(gait + (i % 2) * math.pi) * 2.0
            g.drawLine(QPointF(x, 1.5), QPointF(x - 1.5 + swing, 6.2))
            g.drawLine(QPointF(x, -1.0), QPointF(x - 1.0 - swing, -4.8))
    # head and antennae
    g.setPen(Qt.PenStyle.NoPen)
    g.setBrush(QColor(head))
    g.drawEllipse(QPointF(7.2, 0.4), 2.9, 2.6)
    g.setPen(QPen(QColor(head), 0.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    g.drawLine(QPointF(9.0, -1.0), QPointF(11.6, -3.6))
    g.drawLine(QPointF(9.0, 0.6), QPointF(11.8, 0.4))
    # shell: a glossy dome
    g.setPen(QPen(QColor(edge), 0.9))
    grad = QRadialGradient(QPointF(-1.5, -2.5), 9)
    grad.setColorAt(0, QColor(shell).lighter(135))
    grad.setColorAt(0.55, QColor(shell))
    grad.setColorAt(1, QColor(edge))
    g.setBrush(grad)
    g.drawEllipse(QPointF(0, 0), 7.2, 5.6)
    g.setPen(QPen(QColor(edge).darker(130), 0.7))
    g.drawLine(QPointF(-6.8, 0), QPointF(5.4, 0))      # wing-case seam
    if spots:
        g.setPen(Qt.PenStyle.NoPen)
        g.setBrush(QColor(spots))
        for x, y, r in ((-3.4, -2.6, 1.3), (-3.6, 2.5, 1.2), (0.6, -3.3, 1.1), (0.4, 3.2, 1.1), (3.6, -1.8, 0.9),
                        (3.5, 1.9, 0.9)):
            g.drawEllipse(QPointF(x, y), r, r)
    # highlight
    g.setPen(Qt.PenStyle.NoPen)
    g.setBrush(QColor(255, 255, 255, 120))
    hl = QPainterPath()
    hl.addEllipse(QRectF(-4.5, -4.6, 5.0, 2.2))
    g.drawPath(hl)
    g.restore()


class Bug(FloatingWindow):
    """A bug wandering along a line on screen (its 'ground')."""

    def __init__(self, ground_y: int, x_min: int, x_max: int, kind: str | None = None,
                 rng: random.Random | None = None):
        super().__init__(interactive=False, level="floating")
        self.setFixedSize(W, H)
        self.rng = rng or random.Random()
        self.kind = kind or self.rng.choice(tuple(KINDS))
        self.ground_y = ground_y
        self.x_min, self.x_max = x_min, x_max
        self.x = float(self.rng.choice((x_min + 10, x_max - 10)))     # comes in from an edge
        self.heading = 1 if self.x < (x_min + x_max) / 2 else -1
        self.speed = 0.0
        self.gait = 0.0
        self.caught = False
        self._next_change = time.time() + self.rng.uniform(0.6, 1.4)
        self._running = True
        self._last = time.time()
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.timeout.connect(self._tick)
        self._place()

    # ------------------------------------------------------------------ public
    @property
    def pos_screen(self) -> QPointF:
        return QPointF(self.x, self.ground_y)

    def start(self):
        self.show()
        self._timer.start(16)

    def catch(self):
        """Pecked: the bug is in the parrot's beak now (the parrot draws it there)."""
        self.caught = True
        self._timer.stop()
        self.hide()

    def startle(self):
        """A near miss: it bolts the other way, fast."""
        self.heading = -self.heading
        self._running = True
        self.speed = 140.0
        self._next_change = time.time() + self.rng.uniform(0.6, 1.0)

    def stop(self):
        self._timer.stop()
        self.hide()
        self.deleteLater()

    # ------------------------------------------------------------------ movement
    def _place(self):
        self.move(int(self.x - W / 2), int(self.ground_y - H / 2))

    def _tick(self):
        now = time.time()
        dt = min(0.05, now - self._last)
        self._last = now
        if now >= self._next_change:
            r = self.rng.random()
            if r < 0.25:
                self._running = False                          # a little stop
                self._next_change = now + self.rng.uniform(0.3, 0.9)
            else:
                self._running = True
                if r < 0.45:
                    self.heading = -self.heading                # change of mind
                self._next_change = now + self.rng.uniform(0.5, 1.6)
        target = self.rng.uniform(55, 85) if self._running else 0.0
        self.speed += (target - self.speed) * min(1.0, dt * 6)
        self.x += self.heading * self.speed * dt
        if self.x < self.x_min or self.x > self.x_max:
            self.heading = 1 if self.x < self.x_min else -1
            self.x = max(self.x_min, min(self.x, self.x_max))
        self.gait += self.speed * dt * 0.9
        self._place()
        self.update()

    def paintEvent(self, _):
        g = QPainter(self)
        g.setRenderHint(QPainter.RenderHint.Antialiasing)
        paint_bug(g, W / 2, H / 2, self.kind, self.heading, self.gait, scale=1.3)
