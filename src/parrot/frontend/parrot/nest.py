"""A small woven bird's nest, drawn procedurally (twigs and straw), in two layers so a bird can sit in it:

    back  - the dark inside of the nest and the far rim
    front - the bowl and the near rim, drawn over the bird so only its head shows

Rendered once per size / pixel ratio and cached as pixmaps.
"""

from __future__ import annotations

import math
import random
from functools import lru_cache

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient

TWIGS = ("#C9A26B", "#A77F4F", "#8A6A45", "#7A5A36", "#5B4128", "#D8B98A", "#B48D5A", "#6B4E30")
PAD = 6                                         # room around the bowl for stray straws


def bowl_path(w: float, d: float) -> QPainterPath:
    """Outer outline of the nest bowl, rim centre at (0, 0): a shallow cup with slightly bulging sides."""
    p = QPainterPath()
    p.moveTo(-w / 2, 0)
    p.cubicTo(-w / 2, d * 0.75, -w * 0.28, d, 0, d)
    p.cubicTo(w * 0.28, d, w / 2, d * 0.75, w / 2, 0)
    p.closeSubpath()
    return p


def _twig(g: QPainter, rng: random.Random, x: float, y: float, length: float, angle: float, width: float):
    a = math.radians(angle)
    dx, dy = math.cos(a) * length / 2, math.sin(a) * length / 2
    bend = rng.uniform(-0.25, 0.25) * length
    p = QPainterPath()
    p.moveTo(x - dx, y - dy)
    p.quadTo(x - dy * 0.0 + bend * math.sin(a), y + bend * math.cos(a) * 0.4, x + dx, y + dy)
    g.setPen(QPen(QColor(rng.choice(TWIGS)), width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    g.drawPath(p)


@lru_cache(maxsize=8)
def layers(w: int, d: int, rim: int, dpr: float, seed: int = 11) -> tuple[QPixmap, QPixmap]:
    """(back, front) pixmaps, each (w + 2*PAD) x (d + rim + 2*PAD) logical px; rim centre at (PAD + w/2, PAD + rim/2)."""
    W, H = w + 2 * PAD, d + rim + 2 * PAD
    cx, cy = PAD + w / 2, PAD + rim / 2
    rng = random.Random(seed)

    def canvas():
        pm = QPixmap(int(W * dpr), int(H * dpr))
        pm.fill(Qt.GlobalColor.transparent)
        pm.setDevicePixelRatio(dpr)
        g = QPainter(pm)
        g.setRenderHint(QPainter.RenderHint.Antialiasing)
        return pm, g

    rim_rect = QRectF(cx - w / 2, cy - rim / 2, w, rim)
    # ---------------------------------------------------------------- back: inside of the nest + far rim
    back, g = canvas()
    inner = QPainterPath()
    inner.addEllipse(rim_rect.adjusted(2, 1, -2, -1))
    shade = QRadialGradient(QPointF(cx, cy + rim * 0.2), w * 0.5)
    shade.setColorAt(0, QColor("#2A1C10"))
    shade.setColorAt(1, QColor("#4A3420"))
    g.fillPath(inner, shade)
    g.save()
    g.setClipRect(QRectF(0, 0, W, cy))                 # far half of the rim
    for _ in range(70):
        t = rng.uniform(math.pi, 2 * math.pi)
        x = cx + math.cos(t) * w / 2 * rng.uniform(0.86, 1.02)
        y = cy + math.sin(t) * rim / 2 * rng.uniform(0.8, 1.15)
        _twig(g, rng, x, y, rng.uniform(6, 14), math.degrees(t) + 90 + rng.uniform(-25, 25), rng.uniform(0.9, 1.6))
    g.restore()
    g.end()
    # ---------------------------------------------------------------- front: bowl + near rim
    front, g = canvas()
    bowl = bowl_path(w, d).translated(cx, cy)
    body = QLinearGradient(0, cy, 0, cy + d)
    body.setColorAt(0, QColor("#9C784C"))
    body.setColorAt(1, QColor("#5A4128"))
    g.fillPath(bowl, body)
    g.save()
    g.setClipPath(bowl)
    for _ in range(150):                                # woven twigs across the bowl
        x = rng.uniform(cx - w / 2, cx + w / 2)
        y = rng.uniform(cy, cy + d)
        _twig(g, rng, x, y, rng.uniform(10, 26), rng.uniform(-22, 22), rng.uniform(0.7, 1.5))
    shadow = QLinearGradient(0, cy, 0, cy + d)          # soft shading: darker underneath
    shadow.setColorAt(0, QColor(0, 0, 0, 0))
    shadow.setColorAt(1, QColor(0, 0, 0, 90))
    g.fillPath(bowl, shadow)
    g.restore()
    for _ in range(60):                                 # the near rim: a thick twisted band
        t = rng.uniform(0, math.pi)
        x = cx + math.cos(t) * w / 2 * rng.uniform(0.9, 1.04)
        y = cy + math.sin(t) * rim / 2 * rng.uniform(0.7, 1.2)
        _twig(g, rng, x, y, rng.uniform(8, 16), math.degrees(t) + 90 + rng.uniform(-20, 20), rng.uniform(1.0, 1.8))
    for side in (-1, 1):                                # a few stray straws poking out
        for _ in range(3):
            x = cx + side * w / 2 * rng.uniform(0.85, 1.0)
            y = cy + rng.uniform(-1, d * 0.5)
            _twig(g, rng, x + side * 3, y, rng.uniform(7, 12), side * rng.uniform(10, 40), rng.uniform(0.6, 1.0))
    g.end()
    return back, front


def size(w: int, d: int, rim: int) -> tuple[int, int]:
    return w + 2 * PAD, d + rim + 2 * PAD


PERCH = (96, 30, 12)                             # the nest at the parrot's perch (Windows, Macs without a notch)


class PerchNest:
    """The empty nest left at the perch while the parrot is out: a tiny click-through window. (While the parrot
    sits at home the nest is drawn in the parrot's own window, around the bird.)"""

    def __init__(self):
        from PySide6.QtWidgets import QWidget

        from parrot.frontend.floating import FloatingWindow

        class _Win(FloatingWindow):
            def paintEvent(self, _):
                g = QPainter(self)
                g.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
                back, front = layers(*PERCH, float(self.devicePixelRatioF() or 2.0))
                g.drawPixmap(QPointF(0, 0), back)
                g.drawPixmap(QPointF(0, 0), front)

        self.win: QWidget = _Win(interactive=False, level="floating")
        w, h = size(*PERCH)
        self.win.setFixedSize(w, h)

    def show_at(self, rim_x: float, rim_y: float) -> None:
        """rim centre in screen coordinates."""
        x, y = int(rim_x - PAD - PERCH[0] / 2), int(rim_y - PAD - PERCH[2] / 2)
        if self.win.pos().x() != x or self.win.pos().y() != y:
            self.win.move(x, y)
        if not self.win.isVisible():
            self.win.show()

    def hide(self) -> None:
        if self.win.isVisible():
            self.win.hide()

    def close(self) -> None:
        self.win.hide()
        self.win.deleteLater()
