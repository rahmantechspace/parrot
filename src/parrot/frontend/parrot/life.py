"""The parrot's life between jobs: a nest in the notch, and foraging for seeds when you're away.

Nest (Macs with a notch): the notch is home. When you press the shortcut the parrot takes off from beside the
notch, growing to full size as it flies to your cursor. When it's done it flies back: a nest slides half
out from the side of the notch it's coming from, the parrot shrinks as it arrives (flying into the
distance), lands on the nest, and the notch window takes over and slides the nest, bird and all, inside.

Foraging (any OS): after a while with no keyboard / mouse input, it flies down to the bottom of the screen,
scatters a few seeds and hops between them pecking. When the seeds are gone, after ~40 s, or once you've
been back at the computer for a few seconds, it flies home. A dictation interrupts it instantly; it never
forages over full-screen apps.

DesktopParrot owns the window and the flight; this class only decides where to go and draws the seeds.
"""

from __future__ import annotations

import math
import random
import time
from collections.abc import Callable

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QCursor, QPainter, QPen

FORAGE_AFTER_S = 90.0        # no input for this long -> go foraging
FORAGE_GAP_S = 8 * 60        # at most one trip per 8 minutes
FORAGE_MAX_S = 50.0          # longest trip
AWAY_TOO_LONG_S = 30 * 60    # nobody's there to watch: stop going out
PECK_S = 0.50                # head goes down, picks, comes up
HOP_S = 0.30                 # a hop along the ground
PECK_REACH = 0.24            # beak lands this far in front of the feet (fraction of the bird frame)
HUNT_MAX_S = 30.0            # give up on a bug after this long
NEST_RETURN_IDLE_S = 30.0    # dropped somewhere / left out: back to the nest after this long untouched


class Life:
    def __init__(self, parrot, rng: random.Random | None = None):
        self.p = parrot
        self.rng = rng or random.Random()
        # nest_fn(side) -> (screen point where the feet land on the nest, notch bird frame size) or None;
        # side 0 gives the notch's bottom centre
        self.nest_fn: Callable[[int], tuple | None] | None = None
        self.side = 1
        self.in_nest = False
        self.going_home = False
        self.foraging = False
        self.seeds: list[QPointF] = []          # screen coordinates
        self.activity = "seeds"                 # "seeds" | "bug"
        self._last_activity = self.rng.choice(("seeds", "bug"))
        self.bug = None                         # the critter.Bug being hunted
        self.carrying: str | None = None     # kind of bug in the beak, on the way home
        self._pending = None                    # (time, "seed"|"bug"|"perch", dir): the beak reaches the ground
        self._eat_at: float | None = None       # no nest: back at the perch with a catch, it pecks it down then
        self.face: int | None = None         # forced facing while foraging (+1 right, -1 left)
        self._forage_t0 = 0.0
        self._last_forage = -FORAGE_GAP_S
        self._next_act = 0.0
        self._active_since: float | None = None
        self._peck: tuple[float, int] | None = None
        self._demo_until = 0.0                  # developer demo: ignore input until then
        self._look_next = False
        self._target = None                     # the seed it is going for
        self.grounded = False                   # standing on the ground (hops, not flight)
        self._hop_t0 = 0.0
        self._cursor = QCursor.pos()
        self._cursor_t = time.time()

    # ------------------------------------------------------------------ helpers
    @property
    def nest_mode(self) -> bool:
        return self.nest_fn is not None and self.nest_fn(1) is not None

    def _landing(self, side: int | None = None):
        got = self.nest_fn(self.side if side is None else side) if self.nest_fn else None
        return got

    def nest_spot(self, side: int | None = None) -> QPoint | None:
        """Window position that puts the bird's feet on the nest beside the notch."""
        got = self._landing(side)
        if got is None:
            return None
        pt, _frame = got
        from parrot.frontend.parrot.desktop import CX, FEET_Y
        return QPoint(int(pt.x() - CX), int(pt.y() - FEET_Y))

    def _side_toward(self, x: float) -> int:
        centre = self.nest_fn(0)[0].x() if self.nest_fn and self.nest_fn(0) else x
        return 1 if x >= centre else -1

    def scale(self) -> float:
        """The parrot's size: full size out in the world, shrinking to the notch bird's size at the nest."""
        if not self.nest_mode or self.in_nest:
            return 1.0
        got = self._landing()
        if got is None:
            return 1.0
        pt, frame = got
        from parrot.frontend.parrot.desktop import BIRD
        small = max(0.2, min(1.0, frame / BIRD))
        f = self._feet()
        d = math.hypot(f.x() - pt.x(), f.y() - pt.y())
        k = min(1.0, d / 300.0)
        k = k * k * (3 - 2 * k)
        return small + (1 - small) * k

    def home(self) -> QPoint:
        return self.nest_spot() or self.p.home

    def idle_seconds(self) -> float:
        """Seconds since the last keyboard/mouse input (from the OS; the mouse alone as a fallback)."""
        try:
            v = self.p.app.controller.platform.idle_seconds()
        except Exception:
            v = None
        if v is not None:
            return float(v)
        cur = QCursor.pos()
        if cur != self._cursor:
            self._cursor, self._cursor_t = cur, time.time()
        return time.time() - self._cursor_t

    def _display_asleep(self) -> bool:
        try:
            return bool(self.p.app.controller.platform.display_asleep())
        except Exception:
            return False

    # ------------------------------------------------------------------ a nest at the perch (no notch)
    @property
    def perch_nest(self) -> bool:
        return not self.nest_mode and bool(self.p.settings.get("perch_nest", True))

    def at_perch(self) -> bool:
        p = self.p
        return (not self.foraging and not self.going_home and p.flight_target is None and not p.flown
                and not p._dragging and abs(p.x() - p.home.x()) < 3 and abs(p.y() - p.home.y()) < 3)

    def _feet(self) -> QPointF:
        from parrot.frontend.parrot.desktop import CX, FEET_Y
        return QPointF(self.p.x() + CX, self.p.y() + FEET_Y)

    # ------------------------------------------------------------------ nest
    def set_nest(self, fn) -> None:
        if fn is None:
            if self.in_nest:                               # no notch any more (lid closed, display changed):
                self.in_nest = False                       # come out at the normal desktop perch
                self.nest_fn = None
                self.p.place_at(self.p.home)
                self.p.nest_changed.emit(False)
                self.p.reappear(True)
            self.nest_fn = None
            return
        self.nest_fn = fn
        if self.p.mode == "idle" and not self.foraging:
            spot = self.nest_spot()
            if spot is not None:
                self.p.place_at(spot)
                self.enter_nest(animate=False)

    def enter_nest(self, animate: bool = True) -> None:
        """Landed on the nest: the notch window takes over (same bird, same spot) and slides it inside."""
        self.in_nest, self.going_home = True, False
        self.p.flight_target, self.p.flown = None, False
        self.p.hide()
        self.p.nest_changed.emit(True)

    def leave_nest(self, animate: bool = True) -> None:
        """Take off from beside the notch, on the side facing the pointer (it grows as it flies away)."""
        if not self.in_nest:
            return
        self.in_nest = False
        self.side = self._side_toward(QCursor.pos().x())
        spot = self.nest_spot()
        if spot is not None:
            self.p.place_at(spot)
        self.p.nest_changed.emit(False)
        self.p.reappear(animate)

    def fly_home(self) -> None:
        self.going_home = True
        if self.nest_mode:
            self.side = self._side_toward(self._feet().x())
            self.p.nest_landing.emit(self.side)          # the nest slides half out on that side
        self.p.flight_target = self.home()
        self.p.flown = False

    def arrived(self, target: QPoint) -> None:
        """Called when a flight settles."""
        if self.foraging:
            self.grounded = True
        if self.going_home and self.nest_mode and target == self.nest_spot():
            self.carrying = None                           # the catch goes into the nest
            self.enter_nest()
        elif self.going_home:
            self.going_home = False
            if self.carrying:                              # no nest: eats it at its perch, once it has landed
                self._eat_at = time.time() + 0.45

    # ------------------------------------------------------------------ foraging & hunting
    def _ground(self):
        """Window y that stands the parrot's feet on the bottom of the usable screen, and the screen rect."""
        from parrot.frontend.parrot.desktop import FEET_Y, H, W
        scr = self.p.screen_rect(self.p.home + QPoint(W // 2, H // 2))
        return int(scr.bottom() - FEET_Y - 3), scr

    def _strike(self) -> tuple[float, float]:
        """Where the beak tip is at the bottom of a peck: (px in front of the feet, px above the feet line)."""
        from parrot.frontend.parrot.desktop import BIRD
        b = getattr(self.p, "bird", None)
        if b is not None and getattr(self.p, "rig", None) is None and "peck" in b.poses:
            from parrot.frontend.parrot.bird import _beak_tips
            tip = _beak_tips(b._art).get("peck")
            if tip:
                return BIRD * max(0.1, tip[0] - 0.5), BIRD * max(0.0, 0.905 - tip[1])
        return BIRD * PECK_REACH, 6.0

    def _reach(self, d: int) -> float:
        return d * self._strike()[0]

    def _allowed(self) -> list[str]:
        st = self.p.settings
        return [a for a, key in (("seeds", "parrot_forages"), ("bug", "parrot_hunts")) if st.get(key, True)]

    def _next_activity(self) -> str:
        allowed = self._allowed() or ["seeds"]
        other = "bug" if self._last_activity == "seeds" else "seeds"
        return other if other in allowed else allowed[0]

    def _start_forage(self, now: float) -> None:
        p = self.p
        from parrot.frontend.parrot.desktop import CX, FEET_Y, W
        y, scr = self._ground()
        x = self.rng.randint(scr.left() + 80, max(scr.left() + 81, scr.right() - W - 80))
        feet_y = y + FEET_Y
        self.grounded = False
        self.activity = self._next_activity()
        self._last_activity = self.activity
        if self.activity == "seeds":
            cx = x + CX
            # a small scatter on both sides, close enough that every seed stays in view as it hops about
            self.seeds = [QPointF(cx + self.rng.choice((-1, 1)) * self.rng.uniform(16, 60),
                                  feet_y - 2 + self.rng.uniform(-1, 1)) for _ in range(self.rng.randint(5, 7))]
        else:
            from parrot.frontend.parrot.critter import Bug
            self.bug = Bug(int(feet_y - 5), scr.left() + 30, scr.right() - 30, rng=self.rng)
            self.bug.start()
        self.foraging, self.going_home = True, False
        self._forage_t0 = now
        self._next_act = now + 1.6
        self._active_since = None
        if self.in_nest:
            self.leave_nest()
        p.flight_target, p.flown = QPoint(x, y), False

    def _end_forage(self, now: float) -> None:
        self.foraging = False
        self.grounded = False
        self.face = None
        self._peck = None
        self._pending = None
        self.seeds = []
        if self.bug is not None and not self.bug.caught:
            self.bug.stop()                                 # it got away
        self.bug = None
        self._last_forage = now
        self.fly_home()

    def _peck_now(self, now: float, d: int) -> None:
        self._peck = (now, d)
        self.face = d
        b = getattr(self.p, "bird", None)
        if b is not None and getattr(self.p, "rig", None) is None:
            b.face("right" if d > 0 else "left")
            b.do("peck", PECK_S, now)

    def _forage_step(self, now: float) -> None:
        p = self.p
        # you touched the mouse or keyboard (or woke the screen): straight home, out of your way
        back = now - self._forage_t0 > 1.0 and self.idle_seconds() < 1.0 and now >= self._demo_until
        # the beak reaches the ground halfway through a peck: eat the seed / catch the bug then
        if self._pending is not None and now >= self._pending[0]:
            _t, what, d = self._pending
            self._pending = None
            beak_x = self._feet().x() + self._reach(d)
            if what == "seed" and self.seeds:
                seed = self._target if self._target in self.seeds else min(self.seeds,
                                                                           key=lambda s: abs(s.x() - beak_x))
                if abs(seed.x() - beak_x) < 16:
                    self._target = None
                    self.seeds.remove(seed)
                    p.crumbs(seed)                           # cracked in the beak: husk falls
            elif what == "bug" and self.bug is not None:
                if abs(self.bug.x - beak_x) < 16:
                    self.bug.catch()
                    self.carrying = self.bug.kind
                    p.celebrate("caught")
                    self._next_act = now + 0.7
                else:
                    self.bug.startle()                       # missed: it scurries off faster
        if self.carrying:
            if now >= self._next_act:
                self._end_forage(now)                        # off home with the catch
            return
        timeout = FORAGE_MAX_S if self.activity == "seeds" else HUNT_MAX_S
        done = (self.activity == "seeds" and not self.seeds) or (self.activity == "bug" and self.bug is None)
        if back or done or now - self._forage_t0 > timeout:
            self._end_forage(now)
            return
        b = getattr(p, "bird", None)
        if b is not None and getattr(p, "rig", None) is None:
            b.hold_still(now, 1.0)                           # no random flapping or turning while it feeds
            if self.face is not None and self._peck is None:
                b.face("right" if self.face > 0 else "left")
        if p.flight_target is not None or now < self._next_act or self._pending is not None or not self.grounded:
            return
        if self._look_next:                                # head up, a look around, then back to the seeds
            self._look_next = False
            b.do(self.rng.choice(("look_back", "tilt")), 1.1, now)
            self._next_act = now + 1.4
            return
        feet = self._feet()
        if self.activity == "seeds":
            if self._target not in self.seeds:               # pick one seed and stay on it until it's eaten
                self._target = min(self.seeds, key=lambda s: abs(s.x() - feet.x()))
            tx_world = self._target.x()
            gap = 0.0
        else:
            bug = self.bug
            tx_world = bug.x + bug.heading * bug.speed * 0.25           # where it will be
            gap = 4.0
        d = 1 if tx_world >= feet.x() else -1
        self.face = d
        if b is not None and getattr(p, "rig", None) is None and not b.faces("right" if d > 0 else "left"):
            b.face("right" if d > 0 else "left")           # turn round first: a peck started mid-turn is drawn
            return                                         # upright, and the seed vanishes with no bend
        beak_x = feet.x() + self._reach(d)
        if abs(tx_world - beak_x) <= 5 + gap:
            self._peck_now(now, d)
            self._pending = (now + PECK_S * 0.45, "seed" if self.activity == "seeds" else "bug", d)
            if self.activity == "bug":
                self._next_act = now + PECK_S + 0.15
            else:                                          # swallow, look up, sometimes look around
                self._next_act = now + PECK_S + self.rng.uniform(0.9, 1.8)
                self._look_next = b is not None and getattr(p, "rig", None) is None and self.rng.random() < 0.3
        else:
            step = max(-70.0, min(70.0, tx_world - beak_x))             # a hop along the ground
            p.flight_target = QPoint(int(round(p.x() + step)), p.y())
            self._hop_t0 = now
            self._next_act = now + (0.34 if self.activity == "bug" else self.rng.uniform(0.55, 0.9))

    def _eat_step(self, now: float) -> None:
        """At the perch with the catch in its beak: head down, the bug is gone and crumbs fall, head up."""
        p = self.p
        b = getattr(p, "bird", None) if getattr(p, "rig", None) is None else None
        if b is not None:
            b.hold_still(now, 1.0)
        if self._pending is not None:                       # head on its way down
            if now >= self._pending[0]:
                d = self._pending[2]
                self._pending = None
                p.crumbs(self._feet() + QPointF(self._reach(d), -6))
                self.carrying = None
            return
        if self.carrying is None:                           # eaten: done once the head is back up
            if self._peck is None or now - self._peck[0] >= PECK_S:
                self._eat_at, self.face = None, None
            return
        if now < self._eat_at:
            return
        if self.face is None:                               # peck the way it already faces
            if b is not None:
                self.face = 1 if b._body_dir == "right" else -1
            else:
                from parrot.frontend.parrot.desktop import CX
                self.face = -1 if p.x() + CX > p.screen_rect(p.pos() + QPoint(int(CX), 0)).center().x() else 1
        d = self.face
        if b is not None and not b.faces("right" if d > 0 else "left"):
            b.face("right" if d > 0 else "left")           # side on first, or the peck is drawn upright
            return
        self._peck_now(now, d)
        self._pending = (now + PECK_S * 0.45, "perch", d)

    # ------------------------------------------------------------------ per frame
    def tick(self, now: float) -> None:
        p = self.p
        busy = p.mode != "idle"
        if busy:
            if self._eat_at is not None:                    # called to work mid-bite: it just swallows
                self._eat_at, self.carrying, self._pending, self._peck, self.face = None, None, None, None, None
            if self.foraging:
                self.foraging, self.face, self._peck, self.seeds, self._pending = False, None, None, [], None
                if self.bug is not None and not self.bug.caught:
                    self.bug.stop()
                self.bug = None
            self.going_home = False
            if self.in_nest:
                self.leave_nest()
            return
        if self.foraging:
            self._forage_step(now)
            return
        if self._eat_at is not None:
            self._eat_step(now)
            return
        if p.hover or p.menu_open or p._dragging:
            return
        # forage?
        if self._allowed() and not p.fullscreen_app and now - self._last_forage > FORAGE_GAP_S \
                and p.app.controller.enabled and FORAGE_AFTER_S < self.idle_seconds() < AWAY_TOO_LONG_S \
                and not self._display_asleep():
            self._start_forage(now)
            return
        # back to the nest after a job, or after being left somewhere for a while
        if self.nest_mode and not self.in_nest and not self.going_home and p.flight_target is None:
            if p.flown and now - p.mode_since > 1.2:
                self.fly_home()
            elif not p.flown and now - p._last_activity > NEST_RETURN_IDLE_S:
                self.fly_home()

    # ------------------------------------------------------------------ drawing
    def peck_tilt(self, now: float) -> tuple[float, float]:
        """(extra rotation in degrees, vertical offset in px) for pecking (down) and ground hops (up)."""
        lift = 0.0
        if self.grounded and now - self._hop_t0 < HOP_S:
            u = (now - self._hop_t0) / HOP_S
            lift = -9.0 * 4 * u * (1 - u)                   # a little arc
        if self._peck is None:
            return 0.0, lift
        t0, d = self._peck
        u = (now - t0) / PECK_S
        if u >= 1:
            self._peck = None
            return 0.0, lift
        k = math.sin(math.pi * u)
        if getattr(self.p, "rig", None) is not None:
            return d * 20 * k, 2 * k                       # cartoon: lean forward
        if "peck" in getattr(self.p.bird, "poses", {}):
            return 0.0, max(0.0, self._strike()[1] - 3.0) * k    # the pose bends down; dip so the beak touches
        return d * 9 * k, 2 * k                            # no pecking art: a small dip, head down

    def paint_carried(self, g: QPainter, now: float) -> None:
        """The caught bug, held crosswise in the beak, legs wriggling."""
        if not self.carrying:
            return
        from parrot.frontend.parrot.critter import paint_bug
        from parrot.frontend.parrot.desktop import BIRD, CX, CY
        b = getattr(self.p, "bird", None)
        if b is not None and getattr(self.p, "rig", None) is None:
            fx, fy = b.beak_tip()
            x, y = CX - BIRD / 2 + fx * BIRD, CY - BIRD / 2 + fy * BIRD
            d = 1 if b._body_dir == "right" else -1
        else:
            d = self.face or 1
            x, y = CX + d * BIRD * 0.27, CY - BIRD * 0.18
        g.save()
        g.translate(x + d * 2, y + 3)
        g.rotate(d * 70)
        paint_bug(g, 0, 0, self.carrying, 1, now * 18, scale=0.8)
        g.restore()

    def paint_seeds(self, g: QPainter) -> None:
        if not self.seeds:
            return
        origin = QPointF(self.p.pos())
        g.save()
        for i, s in enumerate(self.seeds):
            pt = s - origin
            if not QRectF(self.p.rect()).adjusted(-6, -6, 6, 6).contains(pt):
                continue
            g.save()
            g.translate(pt)
            g.setPen(Qt.PenStyle.NoPen)                   # a soft contact shadow so it sits on the ground
            g.setBrush(QColor(0, 0, 0, 40))
            g.drawEllipse(QPointF(0.5, 2.6), 5.0, 1.4)
            if i % 3 == 2:                               # millet: a small golden grain
                g.setBrush(QColor("#E8C45C"))
                g.drawEllipse(QPointF(0, 0), 3.0, 2.5)
                g.setBrush(QColor(255, 255, 255, 110))
                g.drawEllipse(QPointF(-0.8, -0.8), 1.0, 0.8)
            else:                                        # sunflower seed: dark with a pale stripe
                g.rotate(-25 + 50 * ((i * 37) % 10) / 10)
                g.setPen(Qt.PenStyle.NoPen)
                g.setBrush(QColor("#2E2B28"))
                g.drawEllipse(QPointF(0, 0), 5.6, 2.9)
                g.setPen(QPen(QColor("#E6DFCF"), 1.1))
                g.drawLine(QPointF(-4.0, -0.3), QPointF(4.0, -0.3))
                g.setPen(QPen(QColor("#E6DFCF"), 0.7))
                g.drawLine(QPointF(-3.0, 1.0), QPointF(3.0, 1.0))
            g.restore()
        g.restore()
