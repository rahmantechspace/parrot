"""Little expressive effects drawn around the parrot: sparkles, hearts, sleepy z's, question marks, music
notes, voice waves and a soft state-coloured aura. Pure painting + simple physics, ~free to render."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QRadialGradient

GOLD = "#FFC93C"
PINK = "#FF5C8A"


@dataclass
class Particle:
    kind: str           # sparkle | heart | z | question | note | dot
    x: float
    y: float
    vx: float
    vy: float
    life: float         # seconds total
    age: float = 0.0
    size: float = 8.0
    spin: float = 0.0
    angle: float = 0.0
    color: str = GOLD
    gravity: float = 0.0

    @property
    def t(self) -> float:
        return min(1.0, self.age / max(1e-3, self.life))


class Particles:
    def __init__(self, rng: random.Random | None = None):
        self.items: list[Particle] = []
        self.rng = rng or random.Random()
        self._z_next = 0.0

    @property
    def active(self) -> bool:
        return bool(self.items)

    # ------------------------------------------------------------------ emitters
    def burst_sparkles(self, x: float, y: float, n: int = 12, colors=(GOLD, "#FFFFFF", "#7CE3A8")) -> None:
        r = self.rng
        for i in range(n):
            a = (i / n) * math.tau + r.uniform(-0.3, 0.3)
            sp = r.uniform(55, 120)
            self.items.append(Particle("sparkle", x, y, math.cos(a) * sp, math.sin(a) * sp - 30, r.uniform(0.6, 1.0),
                                       size=r.uniform(5, 10), spin=r.uniform(-6, 6), color=r.choice(colors),
                                       gravity=90))

    def husks(self, x: float, y: float, n: int = 3, colors=("#CDBB94", "#8B7B5E", "#E3C46F")) -> None:
        """A seed cracked in the beak: a few bits of husk drop to the ground."""
        r = self.rng
        for _ in range(n):
            self.items.append(Particle("dot", x + r.uniform(-2, 2), y, r.uniform(-28, 28), r.uniform(-45, -15),
                                       r.uniform(0.35, 0.55), size=r.uniform(1.4, 2.3), color=r.choice(colors),
                                       gravity=320))

    def hearts(self, x: float, y: float, n: int = 4) -> None:
        r = self.rng
        for _ in range(n):
            self.items.append(Particle("heart", x + r.uniform(-14, 14), y, r.uniform(-12, 12), r.uniform(-55, -35),
                                       r.uniform(1.2, 1.7), size=r.uniform(8, 12), color=PINK))

    def question(self, x: float, y: float) -> None:
        self.items.append(Particle("question", x, y, 6, -22, 1.4, size=15, color="#F5B83D"))

    def notes(self, x: float, y: float, n: int = 2) -> None:
        r = self.rng
        for _ in range(n):
            self.items.append(Particle("note", x, y, r.uniform(8, 24), r.uniform(-40, -25), r.uniform(1.0, 1.4),
                                       size=r.uniform(10, 13), spin=r.uniform(-1, 1), color="#9B7BFF"))

    def sleepy(self, now: float, x: float, y: float) -> None:
        """Call every frame while asleep: emits a drifting 'z' every ~1.1 s."""
        if now < self._z_next:
            return
        self._z_next = now + 1.1
        self.items.append(Particle("z", x, y, 9, -16, 2.2, size=self.rng.uniform(10, 14), color="#9AA3B2"))

    # ------------------------------------------------------------------ simulation
    def step(self, dt: float) -> None:
        keep = []
        for pt in self.items:
            pt.age += dt
            if pt.age >= pt.life:
                continue
            pt.vy += pt.gravity * dt
            if pt.kind in ("z", "heart", "note"):
                pt.vx = pt.vx * 0.98 + math.sin(pt.age * 4 + pt.size) * 6 * dt * 10
            pt.x += pt.vx * dt
            pt.y += pt.vy * dt
            pt.angle += pt.spin * dt
            keep.append(pt)
        self.items = keep

    # ------------------------------------------------------------------ drawing
    def paint(self, g: QPainter) -> None:
        for pt in self.items:
            fade = 1.0 - pt.t ** 2 if pt.kind != "sparkle" else (1.0 - pt.t) ** 0.8
            if pt.kind == "sparkle":
                _sparkle(g, pt.x, pt.y, pt.size * (1.0 - 0.4 * pt.t), pt.angle, pt.color, fade)
            elif pt.kind == "dot":
                c = QColor(pt.color)
                c.setAlphaF(max(0.0, fade))
                g.setPen(Qt.PenStyle.NoPen)
                g.setBrush(c)
                g.drawEllipse(QPointF(pt.x, pt.y), pt.size, pt.size * 0.8)
            elif pt.kind == "heart":
                _heart(g, pt.x, pt.y, pt.size * (0.7 + 0.5 * min(1, pt.t * 4)), pt.color, fade)
            elif pt.kind in ("z", "question", "note"):
                f = QFont()
                f.setPixelSize(int(pt.size * (0.8 + 0.4 * pt.t)))
                f.setBold(True)
                g.setFont(f)
                c = QColor(pt.color)
                c.setAlphaF(max(0.0, fade))
                g.setPen(c)
                ch = {"z": "z", "question": "?", "note": "♪"}[pt.kind]
                g.save()
                g.translate(pt.x, pt.y)
                g.rotate(math.degrees(pt.angle) * 0.2)
                g.drawText(QPointF(0, 0), ch)
                g.restore()


def _sparkle(g: QPainter, x, y, s, angle, color, alpha) -> None:
    path = QPainterPath()
    k = 0.28
    pts = []
    for i in range(8):
        r = s if i % 2 == 0 else s * k
        a = angle + i * math.pi / 4
        pts.append(QPointF(x + math.cos(a) * r, y + math.sin(a) * r))
    path.moveTo(pts[0])
    for q in pts[1:]:
        path.lineTo(q)
    path.closeSubpath()
    c = QColor(color)
    c.setAlphaF(max(0.0, min(1.0, alpha)))
    g.setPen(Qt.PenStyle.NoPen)
    g.setBrush(c)
    g.drawPath(path)


def _heart(g: QPainter, x, y, s, color, alpha) -> None:
    path = QPainterPath()
    path.moveTo(x, y + s * 0.35)
    path.cubicTo(x - s, y - s * 0.35, x - s * 0.45, y - s * 1.05, x, y - s * 0.5)
    path.cubicTo(x + s * 0.45, y - s * 1.05, x + s, y - s * 0.35, x, y + s * 0.35)
    c = QColor(color)
    c.setAlphaF(max(0.0, min(1.0, alpha)))
    g.setPen(Qt.PenStyle.NoPen)
    g.setBrush(c)
    g.drawPath(path)


def aura(g: QPainter, cx: float, cy: float, radius: float, color: str, strength: float) -> None:
    """Soft glow behind the bird in the state colour."""
    if strength <= 0.01:
        return
    grad = QRadialGradient(QPointF(cx, cy), radius)
    c0 = QColor(color)
    c0.setAlphaF(0.30 * strength)
    c1 = QColor(color)
    c1.setAlphaF(0.10 * strength)
    c2 = QColor(color)
    c2.setAlphaF(0.0)
    grad.setColorAt(0.0, c0)
    grad.setColorAt(0.55, c1)
    grad.setColorAt(1.0, c2)
    g.setPen(Qt.PenStyle.NoPen)
    g.setBrush(grad)
    g.drawEllipse(QPointF(cx, cy), radius, radius)


def voice_rings(g: QPainter, cx: float, cy: float, base: float, level: float, color: str, now: float) -> None:
    """Three rings expanding outwards; louder speech = stronger, faster rings."""
    for i in range(3):
        ph = (now * (0.8 + level * 1.2) + i / 3.0) % 1.0
        r = base + ph * (16 + level * 22)
        c = QColor(color)
        c.setAlphaF(max(0.0, (1 - ph) * (0.18 + level * 0.55)))
        pen = QPen(c, 1.6 + level * 1.4)
        g.setPen(pen)
        g.setBrush(Qt.BrushStyle.NoBrush)
        g.drawEllipse(QPointF(cx, cy), r, r)


def countdown_arc(g: QPainter, cx: float, cy: float, r: float, progress: float, color: str) -> None:
    """The "about to finish" arc after the user pauses."""
    if progress <= 0.02:
        return
    track = QColor(color)
    track.setAlphaF(0.18)
    pen = QPen(track, 3)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    g.setPen(pen)
    g.setBrush(Qt.BrushStyle.NoBrush)
    rect = QRectF(cx - r, cy - r, 2 * r, 2 * r)
    g.drawEllipse(rect)
    c = QColor(color)
    pen = QPen(c, 3)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    g.setPen(pen)
    g.drawArc(rect, 90 * 16, int(-360 * 16 * progress))


def thinking_dots(g: QPainter, x: float, y: float, now: float, color: str) -> None:
    for i in range(3):
        a = 0.5 + 0.5 * math.sin(now * 6.0 - i * 0.9)
        r = 2.4 + a * 1.6
        c = QColor(color)
        c.setAlphaF(0.55 + 0.45 * a)
        g.setPen(Qt.PenStyle.NoPen)
        g.setBrush(c)
        g.drawEllipse(QPointF(x + i * 9, y - a * 3), r, r)


def contact_shadow(g: QPainter, cx: float, y: float, width: float, lift: float, dark: bool) -> None:
    """Soft ellipse under the feet; shrinks and fades as the bird lifts off."""
    k = max(0.25, 1.0 - lift * 1.6)
    grad = QRadialGradient(QPointF(cx, y), width * k)
    c = QColor(0, 0, 0)
    c.setAlphaF((0.32 if dark else 0.22) * k)
    grad.setColorAt(0, c)
    c2 = QColor(0, 0, 0)
    c2.setAlphaF(0)
    grad.setColorAt(1, c2)
    g.setPen(Qt.PenStyle.NoPen)
    g.setBrush(grad)
    g.save()
    g.translate(cx, y)
    g.scale(1.0, 0.26)
    g.drawEllipse(QPointF(0, 0), width * k, width * k)
    g.restore()
