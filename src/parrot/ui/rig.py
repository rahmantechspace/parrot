"""The vector parrot: a rigged character drawn in code.

Every part moves on its own - body breathing, head tilt and turn, eyes that look where you are, real eyelids,
a beak that opens with the voice, wings that fold and flap, a swaying tail, feathers that puff up. Being
vector, it's razor sharp at any size (from the 30 px notch to the onboarding hero).

    rig = ParrotRig()
    rig.set_state("listening"); rig.look(dx, dy)       # dx, dy in -1..1
    rig.paint(painter, QRectF(...), now, level)        # level 0..1 drives the beak / feathers

Design space: 200 × 200, bird facing right, feet at y ≈ 184.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient

STATES = ("idle", "listening", "talking", "thinking", "flying", "happy", "confused", "paused")

# palette (matches the classic parrot: green body, yellow chest, blue wings, orange-red face)
C = {
    "back": "#2FA24E", "body": "#5CC43C", "belly1": "#C6E447", "belly2": "#F5D54A",
    "head": "#4FBD3E", "head_hi": "#8BE05A", "face1": "#FF9A3C", "face2": "#F2412F",
    "wing1": "#2C9E57", "wing2": "#1F86D6", "wing3": "#1758B5", "wing_hi": "#8FD6FF",
    "tail1": "#1D6FCF", "tail2": "#2FB46A", "tail3": "#0F4FA8",
    "beak": "#EFE2C6", "beak_sh": "#CBB48A", "beak_line": "#6E5A3C",
    "eye_ring": "#FFFFFF", "iris": "#17171C", "lid": "#45B23A",
    "feet": "#D8989A", "feet_sh": "#B8777A", "blush": "#FF6F61",
}


def _c(name: str, a: float = 1.0) -> QColor:
    q = QColor(C.get(name, name))
    q.setAlphaF(a)
    return q


@dataclass
class _Act:
    name: str
    start: float
    end: float
    data: dict = field(default_factory=dict)

    def u(self, now: float) -> float:
        return max(0.0, min(1.0, (now - self.start) / max(1e-3, self.end - self.start)))


class ParrotRig:
    def __init__(self, seed: int | None = None):
        self.rng = random.Random(seed)
        self.state = "idle"
        self._state_t0 = 0.0
        self.facing = 1                      # 1 = right, -1 = left
        self._look_target = (0.0, 0.0)
        self._look = [0.0, 0.0]
        self._saccade = (0.0, 0.0)
        self._next_saccade = 0.0
        self._blink_until = 0.0
        self._next_blink = 0.0
        self._act: _Act | None = None
        self._next_act = 0.0
        self._level = 0.0
        self._mouth = 0.0
        self._tilt = 0.0
        self._tilt_target = 0.0
        self._wing = 0.0                     # 0 folded .. 1 fully raised
        self._fluff = 0.0
        self._started = False
        self.extra_tilt = 0.0                # set by the window (drag tilt)

    # ------------------------------------------------------------------ API
    def set_state(self, state: str) -> None:
        if state not in STATES:
            raise ValueError(state)
        if state != self.state or state in ("happy", "confused"):
            self.state = state
            self._state_t0 = -1.0            # stamped on the next frame
            self._act = None

    def look(self, dx: float, dy: float) -> None:
        """Where to look, relative to the bird: -1..1 each way (screen axes)."""
        self._look_target = (max(-1.0, min(1.0, dx)), max(-1.0, min(1.0, dy)))

    def face(self, direction: int) -> None:
        self.facing = 1 if direction >= 0 else -1

    def bump(self, kind: str = "hop", now: float = 0.0) -> None:
        if kind == "hop":
            self._act = _Act("hop", now, now + 0.45, {"h": 10})
        elif kind == "flutter":
            self._act = _Act("flutter", now, now + 0.7)

    # ------------------------------------------------------------------ behaviour
    def _update(self, now: float, level: float, dt: float) -> None:
        if self._state_t0 < 0:
            self._state_t0 = now
            if self.state == "happy":
                self._act = _Act("hop", now, now + 0.55, {"h": 14, "flap": True})
            elif self.state == "confused":
                self._act = _Act("shake", now, now + 0.6)
        if not self._started:
            self._started = True
            self._next_blink = now + 1.0
            self._next_act = now + 3.0
        st = self.state
        # blinking
        if st != "paused" and now >= self._next_blink:
            dur = self.rng.uniform(0.10, 0.15)
            self._blink_until = now + dur
            gap = self.rng.uniform(1.2, 3.0) if st == "listening" else self.rng.uniform(2.2, 5.5)
            if self.rng.random() < 0.2:
                gap = dur + 0.12                  # double blink
            self._next_blink = now + gap
        # eyes: target + small saccades
        if now >= self._next_saccade:
            self._saccade = (self.rng.uniform(-0.25, 0.25), self.rng.uniform(-0.15, 0.15))
            self._next_saccade = now + self.rng.uniform(0.4, 2.2)
        tx, ty = self._look_target
        if st == "thinking":
            tx, ty = 0.45, -0.8
        if st == "idle" and self._act is not None and self._act.name == "look_around":
            tx = math.sin((now - self._act.start) * 2.2) * 0.9
            ty = -0.2
        tx += self._saccade[0] * (0.4 if st == "listening" else 1.0)
        ty += self._saccade[1]
        k = min(1.0, dt * 14)
        self._look[0] += (tx - self._look[0]) * k
        self._look[1] += (ty - self._look[1]) * k
        # voice
        self._level += (level - self._level) * min(1.0, dt * (18 if level > self._level else 8))
        if st == "talking":
            target = min(1.0, self._level * 1.6)
            self._mouth += (target - self._mouth) * min(1.0, dt * 22)
        else:
            self._mouth += (0.0 - self._mouth) * min(1.0, dt * 14)
        # head tilt
        if st == "listening":
            self._tilt_target = 10 + 5 * math.sin(now * 0.7)
        elif st == "thinking":
            self._tilt_target = -12
        elif st == "talking":
            self._tilt_target = 3 * math.sin(now * 3.1) + self._level * 6
        elif st == "paused":
            self._tilt_target = 14
        elif self._act is not None and self._act.name == "tilt":
            self._tilt_target = self._act.data.get("deg", 14)
        else:
            self._tilt_target = 0
        self._tilt += (self._tilt_target - self._tilt) * min(1.0, dt * 6)
        # wings
        wing_target = 0.0
        if st == "flying":
            wing_target = 0.55 + 0.45 * math.sin(now * 2 * math.pi * 6.5)
        elif self._act is not None and self._act.name in ("flutter",) or (
                self._act is not None and self._act.name == "hop" and self._act.data.get("flap")):
            u = self._act.u(now)
            wing_target = 0.5 * abs(math.sin(u * math.pi * 4)) * (1 - u)
        elif self._act is not None and self._act.name == "stretch":
            wing_target = 0.35 * math.sin(self._act.u(now) * math.pi)
        self._wing += (wing_target - self._wing) * min(1.0, dt * (30 if st == "flying" else 16))
        # fluff (listening: feathers puff with your voice)
        fl = 0.0
        if st == "listening":
            fl = min(1.0, self._level * 1.5)
        if self._act is not None and self._act.name == "ruffle":
            fl = max(fl, math.sin(self._act.u(now) * math.pi))
        self._fluff += (fl - self._fluff) * min(1.0, dt * 9)
        # idle micro-behaviours
        if self._act is not None and now >= self._act.end:
            self._act = None
        if st == "idle" and self._act is None and now >= self._next_act:
            r = self.rng.random()
            if r < 0.22:
                self._act = _Act("tilt", now, now + self.rng.uniform(1.0, 2.2), {"deg": self.rng.choice((-14, 12, 16))})
            elif r < 0.40:
                self._act = _Act("look_around", now, now + self.rng.uniform(1.2, 2.4))
            elif r < 0.55:
                self._act = _Act("ruffle", now, now + 0.8)
            elif r < 0.66:
                self._act = _Act("hop", now, now + 0.42, {"h": 6})
            elif r < 0.76:
                self._act = _Act("stretch", now, now + 1.1)
            elif r < 0.86:
                self._act = _Act("preen", now, now + self.rng.uniform(1.3, 2.0))
            self._next_act = now + self.rng.uniform(3.0, 7.0)

    # ------------------------------------------------------------------ paint
    def paint(self, g: QPainter, rect: QRectF, now: float, level: float = 0.0, dt: float = 1 / 60) -> None:
        self._update(now, level, dt)
        st = self.state
        s = min(rect.width(), rect.height()) / 200.0
        g.save()
        g.setRenderHint(QPainter.RenderHint.Antialiasing)
        g.translate(rect.center().x(), rect.top() + rect.height() * 0.5)
        g.scale(s * self.facing, s)
        g.scale(0.9, 0.9)                         # the tail sweeps below the feet: keep it in the frame
        g.translate(-100, -108)
        # whole-body motion about the feet
        breathe = math.sin(now * 2 * math.pi * (0.28 if st == "paused" else 0.75 + 0.45 * (st in ("talking", "listening"))))
        sy = 1 + 0.012 * breathe + 0.03 * self._fluff
        sx = 1 + 0.006 * breathe + 0.05 * self._fluff
        lift = 0.0
        sway = 1.4 * math.sin(now * 0.9) if st not in ("flying", "paused") else 0.0
        if self._act is not None:
            u = self._act.u(now)
            if self._act.name == "hop":
                lift = self._act.data.get("h", 8) * 4 * u * (1 - u)
                sq = math.exp(-((u - 0.0) ** 2) / 0.006) + math.exp(-((u - 1.0) ** 2) / 0.006)
                sy *= 1 - 0.07 * sq
                sx *= 1 + 0.05 * sq
            elif self._act.name == "shake":
                sway += 9 * math.sin(u * math.pi * 7) * (1 - u)
        if st == "flying":
            lift = 6 + 4 * math.sin(now * 2 * math.pi * 6.5)
        g.translate(100, 184 - lift)
        g.rotate(sway + self.extra_tilt + (30 if st == "flying" else 0))
        g.scale(sx, sy)
        g.translate(-100, -184)
        self._tail(g, now)
        if self._wing > 0.06:
            self._far_wing(g)
        self._body(g)
        if st != "flying":
            self._feet(g)
        self._wing_path(g, now)
        self._head(g, now)
        g.restore()

    # parts ---------------------------------------------------------------
    def _tail(self, g: QPainter, now: float):
        g.save()
        g.translate(80, 158)
        g.rotate(4 * math.sin(now * 1.3) - (12 if self.state == "flying" else 0))
        for ang, length, col in ((-9, 54, "tail2"), (7, 50, "tail1"), (-1, 66, "tail3")):
            g.save()
            g.rotate(118 + ang)
            path = QPainterPath()
            path.moveTo(0, -5)
            path.cubicTo(length * 0.4, -9, length * 0.8, -5, length, 0)
            path.cubicTo(length * 0.8, 5, length * 0.4, 9, 0, 5)
            path.closeSubpath()
            grad = QLinearGradient(0, 0, length, 0)
            grad.setColorAt(0, _c("tail2" if col != "tail2" else "wing1"))
            grad.setColorAt(1, _c(col))
            g.setPen(QPen(_c("#0E3E7A", 0.25), 1))
            g.setBrush(grad)
            g.drawPath(path)
            g.setPen(QPen(_c("#FFFFFF", 0.25), 0.8))
            g.drawLine(QPointF(4, 0), QPointF(length - 6, 0))
            g.restore()
        g.restore()

    def _body_path(self) -> QPainterPath:
        b = QPainterPath()
        b.moveTo(88, 80)
        b.cubicTo(72, 100, 68, 134, 76, 160)
        b.cubicTo(82, 176, 98, 184, 112, 178)
        b.cubicTo(130, 170, 138, 146, 134, 120)
        b.cubicTo(131, 98, 126, 82, 114, 74)
        b.cubicTo(104, 70, 94, 72, 88, 80)
        return b

    def _body(self, g: QPainter):
        body = self._body_path()
        grad = QLinearGradient(70, 80, 120, 180)
        grad.setColorAt(0, _c("back"))
        grad.setColorAt(0.45, _c("body"))
        grad.setColorAt(1, _c("body"))
        g.setPen(QPen(_c("#14501F", 0.14), 1.0))
        g.setBrush(grad)
        g.drawPath(body)
        # yellow chest / belly
        belly = QPainterPath()
        belly.moveTo(116, 92)
        belly.cubicTo(136, 108, 138, 142, 126, 164)
        belly.cubicTo(118, 178, 104, 182, 98, 178)
        belly.cubicTo(110, 152, 110, 118, 116, 92)
        bg = QLinearGradient(110, 95, 110, 180)
        bg.setColorAt(0, _c("belly1"))
        bg.setColorAt(1, _c("belly2"))
        g.setPen(Qt.PenStyle.NoPen)
        g.setBrush(bg)
        g.save()
        g.setClipPath(body, Qt.ClipOperation.IntersectClip)
        g.drawPath(belly)
        # soft chest feather scallops
        g.setPen(QPen(_c("#E0B93A", 0.22), 1))
        g.setBrush(Qt.BrushStyle.NoBrush)
        for row in range(4):
            for col in range(3):
                x = 108 + col * 7 + (row % 2) * 3
                y = 112 + row * 14
                g.drawArc(QRectF(x - 4, y - 3, 8, 6), 200 * 16, 140 * 16)
        # ambient occlusion under the head and along the wing
        ao = QRadialGradient(QPointF(112, 96), 26)
        ao.setColorAt(0, _c("#0B3D14", 0.32))
        ao.setColorAt(1, _c("#0B3D14", 0.0))
        g.setPen(Qt.PenStyle.NoPen)
        g.setBrush(ao)
        g.drawEllipse(QPointF(112, 96), 30, 16)
        # rim light along the back
        g.setPen(QPen(_c("#FFFFFF", 0.18), 3))
        rim = QPainterPath()
        rim.moveTo(90, 88)
        rim.cubicTo(76, 102, 72, 128, 76, 150)
        g.drawPath(rim)
        g.restore()

    def _feet(self, g: QPainter):
        for x, y in ((100, 179), (116, 177)):
            g.setPen(QPen(_c("feet_sh"), 4.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            g.drawLine(QPointF(x, y - 5), QPointF(x, y + 2))
            for dx, dy in ((-8, 6), (-3, 7), (4, 7), (9, 5)):
                g.drawLine(QPointF(x, y + 2), QPointF(x + dx, y + dy))
            g.setPen(QPen(_c("feet"), 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            for dx, dy in ((-8, 6), (-3, 7), (4, 7), (9, 5)):
                g.drawLine(QPointF(x, y + 2), QPointF(x + dx * 0.9, y + dy * 0.9))
            g.setPen(QPen(_c("#5E5A5A"), 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            for dx, dy in ((-8, 6), (9, 5)):
                g.drawPoint(QPointF(x + dx, y + dy))

    def _far_wing(self, g: QPainter):
        """The other wing, behind the body - only visible when the wings open."""
        g.save()
        g.translate(104, 96)
        g.rotate(self._wing * 128 + 6)
        wing = QPainterPath()
        wing.moveTo(0, -6)
        wing.cubicTo(14, 4, 14, 34, 2, 56)
        wing.cubicTo(-6, 70, -18, 76, -30, 78)
        wing.cubicTo(-22, 58, -20, 16, 0, -6)
        grad = QLinearGradient(0, -6, -20, 78)
        grad.setColorAt(0, _c("#237F45"))
        grad.setColorAt(0.6, _c("#186DB3"))
        grad.setColorAt(1, _c("#11468F"))
        g.setPen(Qt.PenStyle.NoPen)
        g.setBrush(grad)
        g.drawPath(wing)
        g.restore()

    def _wing_path(self, g: QPainter, now: float):
        g.save()
        g.translate(98, 98)                       # shoulder pivot
        raise_ = self._wing
        g.rotate(raise_ * 150)                    # folded (down the back) -> up and back over the body
        g.scale(1.0 + raise_ * 0.18, 1.0 + raise_ * 0.1)
        # folded wing: long teardrop down the side of the body towards the tail
        wing = QPainterPath()
        wing.moveTo(2, -8)
        wing.cubicTo(16, 2, 16, 34, 4, 58)
        wing.cubicTo(-4, 72, -16, 80, -30, 84)
        wing.cubicTo(-24, 62, -22, 18, 2, -8)
        grad = QLinearGradient(0, -6, -20, 84)
        grad.setColorAt(0.0, _c("wing1"))
        grad.setColorAt(0.45, _c("wing1"))
        grad.setColorAt(0.62, _c("wing2"))
        grad.setColorAt(1.0, _c("wing3"))
        g.save()
        g.translate(2.5, 2.5)
        g.setPen(Qt.PenStyle.NoPen)
        g.setBrush(_c("#06301A", 0.18))
        g.drawPath(wing)
        g.restore()
        g.setPen(QPen(_c("#0B3D2A", 0.3), 1.2))
        g.setBrush(grad)
        g.drawPath(wing)
        # feather separations (primaries)
        g.save()
        g.setClipPath(wing, Qt.ClipOperation.IntersectClip)
        g.setPen(QPen(_c("#0B2E6B", 0.22), 1.0))
        for i in range(4):
            g.drawLine(QPointF(10 - i * 6, 34 + i * 7), QPointF(-10 - i * 6, 88))
        # covert scallops near the shoulder
        g.setPen(QPen(_c("#145F33", 0.22), 1))
        g.setBrush(Qt.BrushStyle.NoBrush)
        for row in range(3):
            for col in range(3):
                x = -6 + col * 7 - row * 2
                y = 10 + row * 9
                g.drawArc(QRectF(x - 4, y - 3, 8, 6), 200 * 16, 140 * 16)
        g.restore()
        g.restore()

    def _head(self, g: QPainter, now: float):
        st = self.state
        lx, ly = self._look
        g.save()
        # head pivots on the neck; turns a little towards where it looks
        g.translate(108, 90)
        bob = 0.0
        if st == "talking":
            bob = -1.5 * self._mouth
        if self._act is not None and self._act.name == "preen":
            u = self._act.u(now)
            k = math.sin(u * math.pi)
            g.rotate(-48 * k)
            g.translate(-10 * k, 14 * k)
        tilt = self._tilt
        g.rotate(-tilt * 0.6 + ly * 6)
        g.translate(lx * 3.0, bob + ly * 1.5)
        g.translate(-108, -90)
        # neck blend into the body, then the skull
        head = QPainterPath()
        head.addEllipse(QPointF(112, 66), 30, 28)
        hg = QRadialGradient(QPointF(104, 52), 40)
        hg.setColorAt(0, _c("head_hi"))
        hg.setColorAt(0.55, _c("head"))
        hg.setColorAt(1, _c("back"))
        g.setPen(QPen(_c("#14501F", 0.12), 1.0))
        g.setBrush(hg)
        g.drawPath(head)
        # orange-red face mask (forehead, around the eye and beak)
        g.save()
        g.setClipPath(head, Qt.ClipOperation.IntersectClip)
        g.setPen(Qt.PenStyle.NoPen)
        for (fx, fy, r, col, a) in ((126, 44, 26, "face2", 0.95), (134, 70, 26, "face1", 0.95),
                                     (124, 86, 16, "#FFC94A", 0.7)):
            rg = QRadialGradient(QPointF(fx, fy), r)
            rg.setColorAt(0.0, _c(col, a))
            rg.setColorAt(0.6, _c(col, a * 0.85))
            rg.setColorAt(1.0, _c(col, 0.0))
            g.setBrush(rg)
            g.drawEllipse(QPointF(fx, fy), r, r)
        # rim light on the crown
        g.setPen(QPen(_c("#FFFFFF", 0.16), 2.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        g.setBrush(Qt.BrushStyle.NoBrush)
        g.drawArc(QRectF(86, 42, 52, 48), 95 * 16, 55 * 16)
        g.restore()
        # cheek blush
        blush = QRadialGradient(QPointF(124, 80), 9)
        blush.setColorAt(0, _c("blush", 0.35 + 0.25 * (st == "happy")))
        blush.setColorAt(1, _c("blush", 0.0))
        g.setPen(Qt.PenStyle.NoPen)
        g.setBrush(blush)
        g.drawEllipse(QPointF(124, 80), 9, 7)
        self._eye(g, now)
        self._beak(g, now)
        g.restore()

    def _eye(self, g: QPainter, now: float):
        cx, cy = 120, 60
        lx, ly = self._look
        # white eye ring (lovebird-style) + dark eye
        g.setPen(QPen(_c("#E2E2E2"), 1))
        g.setBrush(_c("eye_ring"))
        g.drawEllipse(QPointF(cx, cy), 9.5, 9.5)
        closed = 0.0
        if now < self._blink_until:
            closed = 1.0
        if self.state == "paused":
            closed = 1.0
        if self.state == "happy" and now - max(self._state_t0, 0) < 1.2:
            closed = 0.0
        px, py = cx + lx * 2.4, cy + ly * 2.2
        iris_r = 5.8 + (0.6 if self.state == "listening" else 0) + (0.8 if self.state == "happy" else 0)
        g.setPen(Qt.PenStyle.NoPen)
        g.setBrush(_c("iris"))
        g.drawEllipse(QPointF(px, py), iris_r, iris_r)
        g.setBrush(_c("#FFFFFF", 0.95))
        g.drawEllipse(QPointF(px - 2.0, py - 2.2), 1.9, 1.9)
        g.setBrush(_c("#FFFFFF", 0.6))
        g.drawEllipse(QPointF(px + 2.0, py + 1.6), 0.9, 0.9)
        if self.state == "happy" and now - max(self._state_t0, 0) < 1.4:
            # ^ ^ : eye squeezed shut with joy
            g.setBrush(_c("#FF7A33"))
            g.setPen(Qt.PenStyle.NoPen)
            g.drawEllipse(QPointF(cx, cy), 9.8, 9.8)
            g.setPen(QPen(_c("iris"), 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            g.setBrush(Qt.BrushStyle.NoBrush)
            g.drawArc(QRectF(cx - 6, cy - 2, 12, 10), 20 * 16, 140 * 16)
            return
        if closed > 0:
            # eyelid sweeping down over the eye, with a lash line
            g.setBrush(_c("#FF8A3A"))
            g.drawEllipse(QPointF(cx, cy), 9.8, 9.8)
            g.setPen(QPen(_c("#5A1E10", 0.95), 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            g.setBrush(Qt.BrushStyle.NoBrush)
            g.drawArc(QRectF(cx - 7, cy - 4, 14, 9), 200 * 16, 140 * 16)

    def _beak(self, g: QPainter, now: float):
        open_ = self._mouth
        if self.state == "happy":
            open_ = max(open_, 0.35 * max(0.0, 1 - (now - max(self._state_t0, 0)) / 1.2))
        # lower mandible (rotates open)
        g.save()
        g.translate(135, 77)
        g.scale(0.78, 0.78)
        g.rotate(open_ * 26)
        low = QPainterPath()
        low.moveTo(-3, -3)
        low.cubicTo(4, -2, 9, 0, 11, 4)
        low.cubicTo(7, 8, 1, 8, -4, 5)
        low.closeSubpath()
        g.setPen(QPen(_c("beak_line", 0.6), 1))
        g.setBrush(_c("beak_sh"))
        g.drawPath(low)
        if open_ > 0.15:
            g.setPen(Qt.PenStyle.NoPen)
            g.setBrush(_c("#C24A55", min(1.0, open_ * 1.5)))
            g.drawEllipse(QPointF(5, 1), 4 * open_ + 1, 2 * open_ + 0.5)
        g.restore()
        # upper hooked beak
        g.save()
        g.translate(136, 68)
        g.scale(0.78, 0.78)
        g.rotate(-open_ * 5)
        up = QPainterPath()
        up.moveTo(-6, -10)
        up.cubicTo(6, -14, 18, -6, 20, 6)
        up.cubicTo(21, 14, 17, 21, 12, 22)
        up.cubicTo(14, 16, 12, 12, 6, 12)
        up.cubicTo(2, 12, -2, 13, -5, 14)
        up.cubicTo(-9, 6, -9, -4, -6, -10)
        ug = QLinearGradient(-6, -12, 18, 20)
        ug.setColorAt(0, _c("#FFFFFF"))
        ug.setColorAt(0.35, _c("beak"))
        ug.setColorAt(1, _c("beak_sh"))
        g.setPen(QPen(_c("beak_line", 0.65), 1.1))
        g.setBrush(ug)
        g.drawPath(up)
        # nostril (cere)
        g.setPen(Qt.PenStyle.NoPen)
        g.setBrush(_c("beak_line", 0.55))
        g.drawEllipse(QPointF(0, -6), 1.3, 1.1)
        # highlight along the ridge
        g.setPen(QPen(_c("#FFFFFF", 0.7), 1.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        hl = QPainterPath()
        hl.moveTo(2, -10)
        hl.cubicTo(10, -10, 15, -4, 17, 4)
        g.drawPath(hl)
        g.restore()


def render_sheet(path: str, size: int = 180) -> None:
    """Dev helper: render every state side by side to a PNG."""
    from PySide6.QtGui import QImage
    rig = ParrotRig(seed=3)
    states = [("idle", 0, 0), ("listening", 0.6, 0.2), ("talking", 0, 0), ("thinking", 0, 0), ("happy", 0, 0),
              ("confused", 0, 0), ("paused", 0, 0), ("flying", 0, 0)]
    img = QImage(size * len(states) * 2, size * 2, QImage.Format.Format_ARGB32)
    img.setDevicePixelRatio(2)
    img.fill(QColor("#EEF1F5"))
    g = QPainter(img)
    for i, (st, lx, ly) in enumerate(states):
        rig.set_state(st)
        rig.look(lx, ly)
        t = 10.0 + i
        for k in range(30):
            rig.paint(QPainter(), QRectF(), t + k / 60, 0.6 if st == "talking" else 0.3) if False else None
            rig._update(t + k / 60, 0.7 if st in ("talking", "listening") else 0.0, 1 / 60)
        rig.paint(g, QRectF(i * size, 0, size, size), t + 0.5, 0.7 if st in ("talking", "listening") else 0.0)
    g.end()
    img.save(path)


__all__ = ["ParrotRig", "STATES", "QBrush"]
