"""macOS notch mode: the camera notch is the parrot's home.

Only the bird (and, when it comes home, its nest) is ever drawn; clicks pass through everywhere else. The one
thing that reacts to the mouse is the notch itself, where no app has anything: rest the pointer on it and the
parrot steps out, so it can be clicked without a shortcut. Pointing just below or beside the notch does nothing.

- peeking: every minute or two the parrot leans its head and neck out from the side of the notch, preens
  its feathers with its beak, maybe blinks, and leans back in
- coming home: as the flying parrot heads for the notch, a nest slides half out from the notch's side; the
  parrot lands on it (shrinking as it arrives, see life.py) and the nest, with the bird in it, slides into
  the notch
- leaving: the notch empties at once and the flying parrot takes off from beside it
- pointing at the notch: the parrot steps out beside it and stays while the pointer is on the notch or on the
  bird; a click opens its menu, a double-click starts dictation ("notch_hover" in Settings)
- without the flying parrot: while Parrot works the bird stands out beside the notch
"""

from __future__ import annotations

import random
import time

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QCursor, QImage, QPainter, QPainterPath
from PySide6.QtWidgets import QApplication

from parrot.backend import platform as _platform
from parrot.frontend.floating import FloatingWindow, native_windows
from parrot.frontend.parrot import effects, nest

SIDE = 120            # room beside the notch: the half-out nest, the bird, sparkles
BELOW = 70
PEEK = 0.5            # how far it leans out when peeking: head, neck and chest
PEEK_HOLD = (2.8, 3.8)
HOVER_DWELL = 0.3     # the pointer rests this long on the notch before the parrot steps out (not when passing)
HOVER_LINGER = 1.2    # and the parrot stays this long after the pointer has left
# visible bird inside its square frame: x from, x to, crown y, feet y (classic art and cartoon rig)
GEOMETRY = {"classic": (0.08, 0.68, 0.15, 0.905), "modern": (0.29, 0.73, 0.19, 0.95)}
# the small nest beside the notch, drawn from the large nest art scaled down (finer twigs)
NEST_ART = (76, 24, 10)
NEST_SCALE = 0.5
SIT = 6               # the bird's feet rest this far below the rim, inside the bowl


def _ease(x: float) -> float:
    x = max(0.0, min(1.0, x))
    return x * x * (3 - 2 * x)


class NotchIsland(FloatingWindow):
    clicked = Signal()
    double_clicked = Signal()

    def __init__(self, app, notch: tuple | None = None):
        super().__init__(interactive=True, level="status")
        self.app = app
        self.plat = _platform.get()
        n = notch or (self.plat.notch() if native_windows() else None)
        self.has_notch = n is not None
        if n is None:                                 # tests / no notch: a notch-sized slot at the top centre
            scr = QApplication.primaryScreen().geometry()
            n = (scr.center().x() - 90, scr.top(), 180, 32)
        self.nx, self.ny, self.nw, self.nh = n
        self.state = "idle"            # idle | listening | command | handsfree | thinking | done | error | info
        self.since = time.time()
        self._hide_at: float | None = None
        self.phase = "home"            # home | peek | hover | landing | settling
        self._hover_for = 0.0          # how long the pointer has rested on the notch
        self._away_for = 0.0           # hover: how long the pointer has been gone
        self.out = 0.0                 # how far the bird leans / stands out beside the notch (0..1)
        self.out_v = 0.0
        self.side = 1                  # +1 right edge of the notch, -1 left edge
        self.nest_t = 0.0              # 0 nest behind the notch, 1 half out beside it
        self.slide = 0.0               # settling: 0 sitting beside the notch, 1 slid fully inside
        self.occupied = True           # False while the parrot is out flying
        self._phase_t0 = 0.0
        self._peek_until = 0.0
        self._preened = False
        self._next_peek = time.time() + random.uniform(25, 50)
        self.particles = effects.Particles()
        self._rig = None
        self._bird = None
        self._style = "classic"
        self._pose_state = None
        self.setFixedSize(int(self.nw + 2 * SIDE), int(self.nh + BELOW))
        self._origin = QPoint(int(self.nx - SIDE), int(self.ny))
        self.set_style(app.settings.get("parrot_style") or "classic")
        self._click_through = None
        self._click_timer = QTimer(self, singleShot=True, interval=250)
        self._click_timer.timeout.connect(self.clicked.emit)
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.timeout.connect(self._tick)
        self._timer.start(16)
        self._last = time.time()

    # ------------------------------------------------------------------ setup
    def set_style(self, style: str):
        """"classic" = the illustrated parrot (default), "modern" = the cartoon rig."""
        self._style = "modern" if style == "modern" else "classic"
        self._pose_state = None
        x0, x1, top, feet = GEOMETRY[self._style]
        self.frame = (self.nh - 3) / (feet - top)       # the standing bird is as tall as the notch
        if self._style == "modern":
            from parrot.frontend.parrot.rig import ParrotRig
            self._rig, self._bird = ParrotRig(), None
        else:
            from parrot.frontend.parrot.bird import Bird
            dpr = self.screen().devicePixelRatio() if self.screen() else 2.0
            self._bird, self._rig = Bird(int(round(self.frame * dpr))), None
            self._bird_dpr = dpr
        self.update()

    def place(self):
        self.show()
        if native_windows() and hasattr(self.plat, "set_frame_unconstrained"):
            self.plat.set_frame_unconstrained(self, self._origin.x(), self._origin.y(), self.width(), self.height())
        else:
            self.move(self._origin)

    def stop(self):
        self._timer.stop()
        self.hide()

    # ------------------------------------------------------------------ nest geometry (shared with the flyer)
    def _nest_size(self) -> tuple[float, float]:
        w, h = nest.size(*NEST_ART)
        return w * NEST_SCALE, h * NEST_SCALE

    def _nest_rim_local(self, side: int) -> QPointF:
        """Centre of the nest's rim when it is half out beside the notch (window-local)."""
        n = self._local_notch()
        w = NEST_ART[0] * NEST_SCALE
        x = n.right() + w * 0.06 if side > 0 else n.left() - w * 0.06
        return QPointF(x, n.bottom() - 9)           # the bowl ends at the menu bar's edge, not over the app below

    def landing_point(self, side: int) -> QPoint:
        """Screen point where the parrot's feet touch down on the nest (side 0: the notch's bottom centre)."""
        if side == 0:
            return QPoint(int(self.nx + self.nw / 2), int(self.ny + self.nh))
        rim = self._nest_rim_local(side)
        return QPoint(int(self._origin.x() + rim.x()), int(self._origin.y() + rim.y() + SIT))

    # ------------------------------------------------------------------ nest mode API
    def prepare_landing(self, side: int):
        """The parrot is flying home: slide the nest half out on that side."""
        self.side = 1 if side >= 0 else -1
        self.phase = "landing"
        self._phase_t0 = time.time()
        self.out, self.out_v = 0.0, 0.0

    def set_occupied(self, home: bool):
        """True: the parrot has landed on the nest (it settles in and slides inside). False: it flew out."""
        self.occupied = home
        if home:
            self.phase = "settling"
            self._phase_t0 = time.time()
            self.nest_t = 1.0
            self.slide = 0.0
            if self._bird is not None:
                self._bird._set_facing("left" if self.side > 0 else "right")   # it turns to go inside
                self._bird._pending_face = None
        else:
            self.phase = "home"
            self.out, self.out_v, self.nest_t, self.slide = 0.0, 0.0, 0.0, 0.0
        self.update()

    # ------------------------------------------------------------------ status
    def set_status(self, state: str, title: str = "", sub: str = "", duration=None):
        if state == "working":
            state = "thinking"
        if state == "listening" and getattr(self.app.controller, "hands_free", False):
            state = "handsfree"
        if state != self.state:
            self.since = time.time()
            if state == "done":
                h = self._head_point()
                self.particles.burst_sparkles(h.x(), h.y(), 10)
        self.state = state
        self._hide_at = time.time() + duration if duration else None

    def update_live(self, text: str):
        pass                                             # the speech bubble shows the words

    def clear_status(self):
        self.state = "idle"
        self.since = time.time()

    def celebrate(self, kind: str):
        h = self._head_point()
        if kind == "thanks":
            self.particles.hearts(h.x(), h.y())
        else:
            self.particles.burst_sparkles(h.x(), h.y(), 10)

    def anchor(self) -> tuple[QPoint, str]:
        """Where bubbles and cards attach: under the notch, on the bird's side."""
        x = self._head_point().x() if self.out > 0.1 else self._local_notch().center().x()
        return QPoint(int(self._origin.x() + x), int(self._origin.y() + self.nh + 8)), "below"

    # ------------------------------------------------------------------ geometry (window-local)
    def _local_notch(self) -> QRectF:
        return QRectF(self.nx - self._origin.x(), 0, self.nw, self.nh)

    def _body_dir(self) -> int:
        if self._bird is not None:
            return 1 if self._bird._body_dir == "right" else -1
        return self.side

    def _standing_frame(self) -> QRectF:
        """Frame of the bird standing in the notch, leaning out by self.out on self.side."""
        x0, x1, top, feet = GEOMETRY[self._style]
        f = self.frame
        vis_w = (x1 - x0) * f
        n = self._local_notch()
        o = max(0.0, self.out)
        if self.side > 0:
            vis_left = n.right() - vis_w + o * (vis_w + 3)
        else:
            vis_left = n.left() - o * (vis_w + 3)
        fx = vis_left - x0 * f if self._body_dir() > 0 else vis_left - (1 - x1) * f
        return QRectF(fx, n.bottom() - 1.5 - feet * f, f, f)

    def _nest_frame(self) -> QRectF:
        """Frame of the bird sitting on the nest: centred on the rim, feet on it (same as the flyer draws it)."""
        rim = self._rim_now()
        f = self.frame
        return QRectF(rim.x() - f / 2, rim.y() + SIT - GEOMETRY[self._style][3] * f, f, f)

    def _rim_now(self) -> QPointF:
        """Where the nest's rim is right now: behind the notch -> half out -> sliding back in."""
        out = self._nest_rim_local(self.side)
        n = self._local_notch()
        inside_x = n.right() - NEST_ART[0] * NEST_SCALE * 0.6 if self.side > 0 else \
            n.left() + NEST_ART[0] * NEST_SCALE * 0.6
        k = _ease(self.nest_t) * (1 - _ease(self.slide))
        return QPointF(inside_x + (out.x() - inside_x) * k, out.y())

    def _head_point(self) -> QPointF:
        f = self._nest_frame() if self.phase in ("landing", "settling") else self._standing_frame()
        x0, x1, top, feet = GEOMETRY[self._style]
        return QPointF(f.center().x() + self._body_dir() * f.width() * 0.12, f.top() + f.height() * 0.25)

    def _bird_rect(self) -> QRectF:
        f = self._standing_frame()
        x0, x1, top, feet = GEOMETRY[self._style]
        return QRectF(f.left(), f.top() + top * f.height(), f.width(), (feet - top) * f.height())

    # ------------------------------------------------------------------ input
    def mousePressEvent(self, e):
        if self._click_timer.isActive():
            self._click_timer.stop()
            self.double_clicked.emit()
        else:
            self._click_timer.start()

    def _pointer(self) -> QPointF:
        """The mouse pointer, window-local."""
        pos = QCursor.pos()
        return QPointF(pos.x() - self._origin.x(), pos.y() - self._origin.y())

    def _hover(self, dt: float) -> None:
        """Step out while the pointer rests on the notch, go back in a moment after it has left."""
        idle = self.occupied and self.state == "idle" and self.phase in ("home", "peek", "hover")
        if not idle or not self.app.settings.get("notch_hover", True):
            self._hover_for = 0.0
            if self.phase == "hover":
                self.phase = "home"                          # working: the "home" phase keeps it out by itself
            return
        at = self._pointer()
        over = self._local_notch().contains(at)
        if self.phase == "hover" and not over:               # on the bird, or using the menu it opened
            menu = getattr(self.app, "menu", None)
            over = (self.out > 0.15 and self._bird_rect().adjusted(-6, -6, 6, 6).contains(at)) or \
                bool(menu is not None and getattr(menu, "alive", False))
        if over:
            self._away_for = 0.0
            self._hover_for += dt
            if self.phase != "hover" and self._hover_for >= HOVER_DWELL:
                if self.out < 0.06:                          # hidden: come out on the side the pointer is nearer
                    self.side = 1 if at.x() >= self._local_notch().center().x() else -1
                self.phase = "hover"
            return
        self._hover_for = 0.0
        if self.phase == "hover":
            self._away_for += dt
            if self._away_for >= HOVER_LINGER:
                self.phase = "home"
                self._next_peek = max(self._next_peek, time.time() + random.uniform(40, 90))

    def _hit_zone(self) -> QRectF:
        """Only the visible bird takes clicks; everything else (including the notch area) passes through."""
        if self.phase in ("home", "peek", "hover") and self.out > 0.15:
            return self._bird_rect().intersected(QRectF(self.rect()))
        return QRectF()

    # ------------------------------------------------------------------ animation
    def _tick(self):
        now = time.time()
        dt = min(0.05, now - self._last)
        self._last = now
        if self._hide_at and now >= self._hide_at:
            self._hide_at = None
            self.clear_status()
        target = 0.0
        self._hover(dt)
        if self.phase == "hover":
            target = 1.0
        elif self.phase == "landing":
            self.nest_t = min(1.0, self.nest_t + dt / 0.45)
        elif self.phase == "settling":
            if now - self._phase_t0 > 0.45:                         # sits a moment, then slides inside
                self.slide = min(1.0, self.slide + dt / 0.7)
            if self.slide >= 1.0:
                self.phase, self.nest_t, self.slide = "home", 0.0, 0.0
                self._next_peek = now + random.uniform(40, 90)
        elif self.phase == "peek":
            target = PEEK
            if not self._preened and now - self._phase_t0 > 0.55 and self._bird is not None:
                self._bird.do("preen", random.uniform(1.4, 2.0), now)
                self._preened = True
            if now >= self._peek_until:
                self.phase = "home"
        elif self.phase == "home":
            if self.occupied and self.state != "idle":
                target = 1.0                                         # no flying parrot: stand out while working
            elif self.occupied and self.state == "idle" and now >= self._next_peek \
                    and self.app.settings.get("notch_peek", True):
                self.phase = "peek"
                self._phase_t0 = now
                self._preened = False
                self.side = random.choice((-1, 1))
                self._peek_until = now + random.uniform(*PEEK_HOLD)
                self._next_peek = now + random.uniform(50, 120)
        if self._bird is not None and self.out < 0.06 and self.phase in ("home", "peek", "hover"):
            out_dir = "right" if self.side > 0 else "left"
            if self._bird._body_dir != out_dir:
                self._bird._set_facing(out_dir)                   # turn round while hidden: nobody sees it
                self._bird._pending_face = None
        self.out_v += (110 * (target - self.out) - 16 * self.out_v) * dt
        self.out += self.out_v * dt
        self.out = max(-0.03, min(1.05, self.out))
        self.particles.step(dt)
        # the window is wider than the bird (room for the nest and sparkles): it takes clicks only while the
        # pointer is on the bird itself, so the menu bar items beside the notch stay usable while it is out
        zone = self._hit_zone()
        through = zone.isEmpty() or not zone.adjusted(-4, -4, 4, 4).contains(self._pointer())
        if through != self._click_through and native_windows():
            self.plat.set_click_through(self, through)
            self._click_through = through
        moving = self.out > 0.02 or abs(self.out_v) > 0.01 or self.phase in ("landing", "settling") or \
            self.particles.active
        if moving:
            self.update()
        want = 16 if moving else 60
        if self._timer.interval() != want:
            self._timer.setInterval(want)

    # ------------------------------------------------------------------ paint
    def _pose_for(self) -> str:
        ctrl = self.app.controller
        if getattr(ctrl, "speaking", False):
            return "talking"
        return {"listening": "listening", "command": "listening", "handsfree": "listening", "thinking": "thinking",
                "done": "happy", "error": "confused"}.get(self.state, "idle")

    def _draw_bird(self, g: QPainter, frame: QRectF):
        st = self._pose_for()
        ctrl = self.app.controller
        level = ctrl.speak_level if st == "talking" else (ctrl.recorder.level if ctrl.recorder.active else 0.0)
        if self._rig is not None:
            if st != self._pose_state:
                self._rig.set_state(st)
                self._pose_state = st
            self._rig.face(self.side if self.phase != "settling" else -self.side)
            self._rig.paint(g, frame, time.time(), float(level))
            return
        b = self._bird
        if st != self._pose_state:
            b.set_state(st)
            self._pose_state = st
        im = b.frame(time.time(), float(level))
        img = QImage(im.tobytes("raw", "RGBA"), im.width, im.height, im.width * 4,
                     QImage.Format.Format_RGBA8888).copy()
        img.setDevicePixelRatio(self._bird_dpr)
        g.drawImage(frame, img)

    def paintEvent(self, _):
        nesting = self.phase in ("landing", "settling")
        if not nesting and self.out <= 0.01 and not self.particles.active:
            return
        g = QPainter(self)
        g.setRenderHint(QPainter.RenderHint.Antialiasing)
        g.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        # everything lives behind the notch: never draw inside it
        outside = QPainterPath()
        outside.addRect(QRectF(self.rect()))
        hole = QPainterPath()
        hole.addRoundedRect(self._local_notch(), 9, 9)
        clip_out = outside.subtracted(hole)
        g.setClipPath(clip_out)
        if nesting:
            dpr = float(self.devicePixelRatioF() or 2.0)
            back, front = nest.layers(*NEST_ART, dpr)
            nw, nh = self._nest_size()
            rim = self._rim_now()
            target = QRectF(rim.x() - nw / 2, rim.y() - (NEST_ART[2] / 2 + nest.PAD) * NEST_SCALE, nw, nh)
            g.drawPixmap(target, back, QRectF(back.rect()))
            if self.phase == "settling":
                in_nest = QPainterPath()
                in_nest.addRect(QRectF(0, 0, self.width(), rim.y()))
                in_nest = in_nest.united(nest.bowl_path(NEST_ART[0] * NEST_SCALE - 2, NEST_ART[1] * NEST_SCALE)
                                         .translated(rim))
                g.save()
                g.setClipPath(clip_out.intersected(in_nest))
                self._draw_bird(g, self._nest_frame())
                g.restore()
            g.drawPixmap(target, front, QRectF(front.rect()))
        elif self.out > 0.01:
            self._draw_bird(g, self._standing_frame())
        g.setClipping(False)
        self.particles.paint(g)


__all__ = ["NotchIsland"]
