"""The desktop parrot: a small, living companion that shows what Parrot is doing.

    idle        breathes, preens, looks around; faded until you hover; dozes off after a long idle
    hover       full opacity, turns towards your mouse; the badge shows the style for the app in front
    listening   flies next to your text cursor; voice rings in the state colour; countdown arc when you pause
    thinking    head tilt + bouncing dots
    done        a hop and a burst of sparkles
    error       a shake and a "?"
    paused      grey, asleep, with drifting z's

Gestures: click = menu · double-click = listen hands-free · press and hold = talk while held ·
drag = move (it flaps while carried and lands where you drop it) · drop an audio/video file = transcript.

Rendering: the pose-based Bird engine (13 illustrated poses) renders frames at the screen's real pixel
density; Qt adds the lighting, physics and effects. 60 fps while anything moves, 24 fps when idle.
"""

from __future__ import annotations

import logging
import math
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from PIL import Image, ImageOps
from PySide6.QtCore import QPoint, QPointF, QPropertyAnimation, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QApplication

from parrot.backend import platform as _platform
from parrot.frontend import icons, theme
from parrot.frontend.floating import FloatingWindow
from parrot.frontend.parrot import effects
from parrot.frontend.theme import p, qcolor

log = logging.getLogger(__name__)
_fg_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="fg-poll")   # asks which app is in front

W, H = 216, 204          # window (logical px)
BIRD = 118               # bird frame size
CX, CY = W / 2, 86       # bird centre
FEET_Y = CY - BIRD / 2 + BIRD * 0.905
BADGE_Y = 186
PERCH_RIM_Y = FEET_Y - 10      # rim of the perch nest: the bird's feet and belly sit inside the bowl
PERSONA_ICONS = {"code": "code", "chat": "message", "email": "mail", "docs": "pencil", "ai": "sparkles", None: "sparkles"}
SLEEP_AFTER_S = 15 * 60


def _pil_to_qimage(im: Image.Image, dpr: float) -> QImage:
    data = im.tobytes("raw", "RGBA")
    q = QImage(data, im.width, im.height, im.width * 4, QImage.Format.Format_RGBA8888).copy()
    q.setDevicePixelRatio(dpr)
    return q


class Spring:
    """Critically-damped-ish 2D spring for smooth, natural movement."""

    def __init__(self, x: float, y: float, stiffness: float = 120.0, damping: float = 18.0):
        self.x, self.y, self.vx, self.vy = x, y, 0.0, 0.0
        self.k, self.c = stiffness, damping

    def step(self, tx: float, ty: float, dt: float) -> None:
        ax = self.k * (tx - self.x) - self.c * self.vx
        ay = self.k * (ty - self.y) - self.c * self.vy
        self.vx += ax * dt
        self.vy += ay * dt
        self.x += self.vx * dt
        self.y += self.vy * dt

    def settled(self, tx: float, ty: float) -> bool:
        return abs(tx - self.x) < 0.6 and abs(ty - self.y) < 0.6 and abs(self.vx) + abs(self.vy) < 8


class DesktopParrot(FloatingWindow):
    clicked = Signal()
    double_clicked = Signal()
    hold_started = Signal()
    hold_ended = Signal()
    file_dropped = Signal(str)
    moved = Signal()
    nest_changed = Signal(bool)       # True: the parrot landed on its nest (the notch); False: it came out
    nest_landing = Signal(int)        # flying home: slide the nest out on this side of the notch (+1 / -1)

    HOLD_S = 0.35
    HIDDEN_TICK_MS = 500              # the frame loop while the user has hidden the parrot
    NEST_TICK_MS = 120                # ... and while it sits in its nest with nothing going on
    DOUBLE_MS = 260
    DRAG_PX = 5

    def __init__(self, app):
        super().__init__(interactive=True, level="floating")
        self.app = app
        self.settings = app.settings
        self.setFixedSize(W, H)
        self.setAcceptDrops(True)
        self.setMouseTracking(True)
        self.dpr = max(1.0, (self.screen().devicePixelRatio() if self.screen() else 2.0))
        self.bird = None
        self.rig = None
        self._bird_lock = threading.Lock()
        self.set_style(self.settings.get("parrot_style") or "classic")
        self.particles = effects.Particles()
        # state
        self.mode = "idle"            # idle|listening|command|handsfree|thinking|done|error|info
        self.mode_since = time.time()
        self.hover = False
        self.menu_open = False
        self.user_hidden = not self.settings.get("desktop_parrot", True)
        self.fullscreen_app = False
        self.badge_persona = None
        self.badge_pinned = False
        self.badge_app = ""
        self.opacity = 0.62
        self._last_frame = time.time()
        self._last_activity = time.time()
        self._bird_state = None
        self._tilt = 0.0              # degrees, while carried / flying
        self._squash = 0.0            # landing / click bounce (spring)
        self._squash_v = 0.0
        self._celebrate_kind = None
        # position & flight
        x, y = self._initial_pos()
        self.home = QPoint(x, y)
        self.spring = Spring(x, y)
        self.flight_target: QPoint | None = None
        self.flown = False
        self._flew_to_caret = False
        from parrot.frontend.parrot.life import Life
        self.life = Life(self)
        self._perch_win = None
        self.move(x, y)
        # mouse
        self._press_pos: QPoint | None = None
        self._press_win: QPoint | None = None
        self._press_t = 0.0
        self._dragging = False
        self._manual = False
        self._last_drag = (0.0, QPoint())
        self._hold_timer = QTimer(self, singleShot=True, interval=int(self.HOLD_S * 1000))
        self._hold_timer.timeout.connect(self._hold_start)
        self._click_timer = QTimer(self, singleShot=True, interval=self.DOUBLE_MS)
        self._click_timer.timeout.connect(self.clicked.emit)
        # frame loop
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.timeout.connect(self._tick)
        self._timer.start(16)
        # foreground polling (off the UI thread)
        self._fg_busy = False
        self._fg_timer = QTimer(self, interval=600)
        self._fg_timer.timeout.connect(self._poll_foreground)
        self._fg_timer.start()
        self._fade = QPropertyAnimation(self, b"windowOpacity", self)
        self._fade.setDuration(220)
        if not self.user_hidden:
            self.setWindowOpacity(0.0)
            QTimer.singleShot(400, self._appear)

    # ================================================================== setup
    def set_style(self, style: str) -> None:
        """"modern" = the vector rig (eyes follow you, beak talks); "classic" = the illustrated poses."""
        if style == "classic":
            self.rig = None
            self._bird_state = None
            if self.bird is None:
                threading.Thread(target=self._load_bird, name="bird-load", daemon=True).start()
        else:
            from parrot.frontend.parrot.rig import ParrotRig
            self.rig = ParrotRig()
            self._bird_state = None
        self.update()

    def _load_bird(self):
        try:
            from parrot.frontend.parrot.bird import Bird
            b = Bird(int(round(BIRD * self.dpr)))
            for pose in ("side", "toward", "side_talk", "toward_talk", "happy", "preen", "look_back"):
                for d in ("right", "left"):
                    for head in (-1, 0, 1, 2):
                        if pose in b.poses:
                            b._variant(pose, d, False, head)
            with self._bird_lock:
                self.bird = b
        except Exception:
            log.exception("bird failed to load")

    def _appear(self):
        if self.user_hidden or self.life.in_nest:
            return
        self.show()
        self._fade.stop()
        self._fade.setStartValue(0.0)
        self._fade.setEndValue(1.0)
        self._fade.start()
        self.particles.burst_sparkles(CX, CY - 10, 8)

    def _initial_pos(self) -> tuple[int, int]:
        pos = self.settings.get("parrot_pos")
        if pos:
            pt = QPoint(int(pos[0]), int(pos[1]))
            for s in QApplication.screens():
                if s.availableGeometry().adjusted(-W // 3, -H // 3, W // 3, H // 3).contains(pt + QPoint(W // 2, H // 2)):
                    return pt.x(), pt.y()
        return self._default_perch()

    def _default_perch(self) -> tuple[int, int]:
        r = QApplication.primaryScreen().availableGeometry()
        return r.right() - W - 10, r.bottom() - H + 6

    # ================================================================== nest & foraging
    def set_nest(self, fn) -> None:
        """fn() -> screen point of the notch's bottom centre (the nest), or None for no nest."""
        self.life.set_nest(fn)

    def _update_perch_nest(self) -> None:
        """The empty nest stays at the perch while the parrot is out (flying to you, foraging, being dragged)."""
        want = self.life.perch_nest and not self.user_hidden and not self.life.at_perch() \
            and not (self.fullscreen_app and self.mode == "idle")
        if not want:
            if self._perch_win is not None:
                self._perch_win.hide()
            return
        if self._perch_win is None:
            from parrot.frontend.parrot.nest import PerchNest
            self._perch_win = PerchNest()
        self._perch_win.show_at(self.home.x() + CX, self.home.y() + PERCH_RIM_Y)

    def place_at(self, pt: QPoint) -> None:
        self._place(pt.x(), pt.y())
        self.spring.x, self.spring.y, self.spring.vx, self.spring.vy = pt.x(), pt.y(), 0, 0

    def _place(self, x: int, y: int) -> None:
        """Move the window; next to the notch it reaches into the menu bar, which macOS only allows windows
        above the menu bar's level (set natively)."""
        if self.life.nest_mode and y < self.full_screen_rect(QPoint(x + W // 2, max(y, 0) + H)).top() + 40:
            plat = _platform.get()
            if hasattr(plat, "set_frame_unconstrained") and self.isVisible():
                from parrot.frontend.floating import native_windows
                if native_windows():
                    plat.set_frame_unconstrained(self, x, y, W, H)
                    return
        self.move(x, y)

    def reappear(self, animate: bool = True) -> None:
        if self.user_hidden:
            return
        self.show()
        self._fade.stop()
        if animate:
            self._fade.setStartValue(0.0)
            self._fade.setEndValue(1.0)
            self._fade.start()
        else:
            self.setWindowOpacity(1.0)
        self._kick_squash(0.08)

    def crumbs(self, seed_screen: QPointF) -> None:
        pt = seed_screen - QPointF(self.pos())
        self.particles.husks(pt.x(), pt.y() - 3)

    # ================================================================== status API
    def set_status(self, state: str, title: str = "", sub: str = "", duration=None) -> None:
        ctrl = self.app.controller
        if state == "listening":
            mode = "handsfree" if ctrl.hands_free else "listening"
        elif state == "command":
            mode = "command"
        elif state == "working":
            mode = "thinking"
        elif state in ("done", "error"):
            mode = state
        else:
            mode = "error" if title.startswith("Didn't") else "info"
        if mode != self.mode:
            self.mode_since = time.time()
            if mode == "error":
                self.particles.question(CX + 22, CY - 44)
        self.mode = mode
        self._timer.setInterval(16)                  # something is happening: no waiting for a slow tick
        self._last_activity = time.time()
        if duration:
            QTimer.singleShot(int(duration * 1000), lambda m=self.mode_since: self._expire(m))

    def _expire(self, since: float) -> None:
        if self.mode_since == since and self.mode not in ("listening", "command", "handsfree", "thinking"):
            self.mode = "idle"
            self.mode_since = time.time()

    def clear_status(self) -> None:
        self.mode = "idle"
        self.mode_since = time.time()

    def celebrate(self, kind: str) -> None:
        if kind == "thanks":
            self.particles.hearts(CX, CY - 40)
        elif kind == "learned":
            self.particles.burst_sparkles(CX, CY - 30, 10, colors=("#9B7BFF", "#FFFFFF", effects.GOLD))
        elif kind == "caught":
            self._kick_squash(0.16)                       # a pleased little bounce
            return
        else:
            self.particles.burst_sparkles(CX, CY - 24, 12)
        self._kick_squash(0.10)

    def anchor(self) -> tuple[QPoint, str]:
        """Screen point of the bird's centre, and which side has more room for a bubble/card."""
        c = self.pos() + QPoint(int(CX), int(CY))
        r = self.screen_rect(c)
        return c, ("left" if c.x() > r.center().x() else "right")

    def at_notch(self) -> bool:
        """In the notch nest, or so close to it that it is still drawn small. Its window then sits at the very
        top edge of the screen, which another display arranged above would claim as its own."""
        return self.life.nest_mode and (self.life.in_nest or self.life.scale() < 0.95)

    @property
    def active(self) -> bool:
        return not self.user_hidden

    def set_user_hidden(self, hidden: bool, remember: bool = True) -> None:
        """Hide/show the parrot. `remember=False` for temporary hiding (e.g. while it lives in the notch),
        so the user's own "show the parrot" choice is never overwritten."""
        self.user_hidden = hidden
        self._timer.setInterval(16)                  # awake again at once; the loop slows itself down
        if remember:
            self.settings.set("desktop_parrot", not hidden)
        if hidden:
            self.hide()
            if self._perch_win is not None:
                self._perch_win.hide()
        else:
            self._appear()

    # ================================================================== foreground
    def _poll_foreground(self):
        if self._fg_busy or self.user_hidden:        # hidden: there is no badge to keep up to date
            return
        self._fg_busy = True

        def work():
            try:
                plat = _platform.get()
                ctx = plat.foreground()
                if not plat.is_own_app(ctx) and ctx.process:
                    persona, pinned = self.app.controller.persona_for(ctx)
                    full = plat.is_fullscreen(ctx)
                    self._fg_result = (persona, pinned, ctx.label, full)
            except Exception:
                log.debug("foreground poll failed", exc_info=True)
            finally:
                self._fg_busy = False
        _fg_pool.submit(work)

    # ================================================================== mouse
    def _pointer_on_bird(self) -> bool:
        """Is the pointer over the bird itself? (The window is a big transparent square around it; resting
        the pointer near the bird must not count as 'the user is playing with the parrot'.)"""
        s = self.life.scale()
        local = QPointF(QCursor.pos() - self.pos())
        r = QRectF(CX - BIRD * 0.32 * s, FEET_Y - BIRD * 0.80 * s, BIRD * 0.64 * s, BIRD * 0.84 * s)
        return r.contains(local)

    def enterEvent(self, e):
        self._last_activity = time.time()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self.hover = False
        super().leaveEvent(e)

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.RightButton:
            self.clicked.emit()
            return
        if e.button() != Qt.MouseButton.LeftButton:
            return
        self._press_pos = e.globalPosition().toPoint()
        self._press_win = self.pos()
        self._press_t = time.time()
        self._dragging = False
        self._manual = False
        self._last_drag = (time.time(), self._press_pos)
        self._hold_timer.start()
        self._kick_squash(-0.06)

    def _hold_start(self):
        if self._press_pos is not None and not self._dragging and not self.app.controller.listening:
            self._manual = True
            self.hold_started.emit()

    def mouseMoveEvent(self, e):
        if self._press_pos is None or self._manual:
            return
        g = e.globalPosition().toPoint()
        d = g - self._press_pos
        if not self._dragging and abs(d.x()) + abs(d.y()) > self.DRAG_PX:
            self._dragging = True
            self._hold_timer.stop()
            self._click_timer.stop()
            self.flight_target = None
        if self._dragging:
            now = time.time()
            t0, p0 = self._last_drag
            dt = max(1e-3, now - t0)
            vx = (g.x() - p0.x()) / dt
            self._tilt += (max(-18.0, min(18.0, vx * 0.025)) - self._tilt) * 0.35
            self._last_drag = (now, g)
            new = self._press_win + d
            self.move(new)
            self.spring.x, self.spring.y, self.spring.vx, self.spring.vy = new.x(), new.y(), 0, 0
            if self.bird is not None and self.rig is None:
                self.bird.face("right" if vx > 40 else "left" if vx < -40 else self.bird.facing)

    def mouseReleaseEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton:
            return
        self._hold_timer.stop()
        pressed, self._press_pos = self._press_pos, None
        if self._manual:
            self._manual = False
            self.hold_ended.emit()
            return
        if self._dragging:
            self._dragging = False
            self._land()
            return
        if pressed is None:
            return
        if self.app.controller.listening:
            self._click_timer.stop()
            self.hold_ended.emit()             # a click while listening finishes
            return
        if self._click_timer.isActive():
            self._click_timer.stop()
            self.double_clicked.emit()
            return
        self._click_timer.start()

    def _land(self):
        """After a drag: settle on screen (snapping near edges), remember the spot, little landing squash."""
        x, y = self.pos().x(), self.pos().y()
        r = self.screen_rect(self.pos() + QPoint(W // 2, H // 2))
        cx = x + CX
        if cx - r.left() < 70:
            x = int(r.left() - (CX - BIRD / 2) + 6)
        elif r.right() - cx < 70:
            x = int(r.right() - CX - BIRD / 2 - 6)
        x = int(max(r.left() - (CX - BIRD / 2), min(x, r.right() - CX - BIRD / 2)))
        y = int(max(r.top() - 20, min(y, r.bottom() - H + 10)))
        self.flown = False
        if self.life.nest_mode:
            self.flight_target = QPoint(x, y)            # rests here a while, then flies back to the nest
            self._last_activity = time.time()
        else:
            self.home = QPoint(x, y)
            self.flight_target = self.home
            self.settings.set("parrot_pos", [x, y])
        self._kick_squash(0.12)
        self.moved.emit()

    # drag & drop files
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
            self.mode = "info"
            self.mode_since = time.time()
            if self.rig is not None:
                self.rig.set_state("happy")
            elif self.bird is not None:
                self.bird.set_state("happy")

    def dragLeaveEvent(self, e):
        self.mode = "idle"

    def dropEvent(self, e):
        urls = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        self.mode = "idle"
        if urls:
            e.acceptProposedAction()
            self.file_dropped.emit(urls[0])

    def _kick_squash(self, amount: float):
        self._squash_v += amount * 30

    # ================================================================== flight
    def _plan_flight(self):
        """On every shortcut press: fly next to the text caret, or to the mouse pointer when the caret is unknown."""
        if self._dragging or not self.settings.get("parrot_follows_cursor", True):
            return
        c = self.app.controller.caret_at_start
        exact = c is not None and c.source != "mouse" and getattr(c, "exact", True)
        if self.flown:
            # already on its way to the pointer: hop over to the text caret once it's known
            if not exact or self._flew_to_caret:
                return
        if not exact:
            from parrot.backend.platform.base import CaretInfo
            m = QCursor.pos()
            c = CaretInfo(m.x(), m.y(), 2, 18, "mouse", False)
        self._flew_to_caret = exact
        r = self.screen_rect(QPoint(c.x, c.y))
        line_h = max(c.h, 18)
        cx = c.x + 40
        cy = c.y + line_h + BIRD / 2 + 4
        if cy + BIRD / 2 + 40 > r.bottom():
            cy = c.y - BIRD / 2 - 14
        x = int(cx - CX)
        y = int(cy - CY)
        x = max(r.left() - int(CX - BIRD / 2), min(x, r.right() - int(CX + BIRD / 2)))
        y = max(r.top() - 20, min(y, r.bottom() - H))
        self.flight_target, self.flown = QPoint(x, y), True

    def _fly(self, dt: float):
        if (self.mode == "idle" and self.flown and not self.menu_open and not self.life.nest_mode
                and not self.life.foraging):
            self.flight_target, self.flown, self._flew_to_caret = self.home, False, False
        if self.flight_target is None or self._dragging:
            return
        tx, ty = self.flight_target.x(), self.flight_target.y()
        s = self.spring
        s.step(tx, ty, dt)
        speed = math.hypot(s.vx, s.vy)
        lean = 0.0 if self.life.grounded else max(-14.0, min(14.0, s.vx * 0.02))   # hops stay upright
        self._tilt += (lean - self._tilt) * 0.2
        if s.settled(tx, ty):
            s.x, s.y, s.vx, s.vy = tx, ty, 0, 0
            target, self.flight_target = self.flight_target, None
            if speed > 0:
                self._kick_squash(0.10)
            self._place(int(round(s.x)), int(round(s.y)))
            self.life.arrived(target)
            return
        self._place(int(round(s.x)), int(round(s.y)))

    # ================================================================== frame
    def _out_feeding(self) -> bool:
        """Out after seeds or a bug, or on the way home with one: awake for that, however long it has been
        left alone. A dozing bird is drawn asleep whatever it is doing, so its pecks would not show."""
        return self.life.foraging or self.life.going_home or bool(self.life.carrying)

    def _rig_mode(self, paused: bool, level: float) -> float:
        """Drive the vector rig: state, facing and where its eyes look."""
        r = self.rig
        ctrl = self.app.controller
        flying = self._dragging or (self.flight_target is not None and not self.life.grounded
                                    and math.hypot(self.spring.vx, self.spring.vy) > 60)
        center = self.pos() + QPoint(int(CX), int(CY))
        screen_mid = self.screen_rect(center).center().x()
        facing = -1 if center.x() > screen_mid else 1
        look_pt = None
        if paused:
            st = "paused"
        elif flying:
            st = "flying"
            vx = self.spring.vx if not self._dragging else self._tilt * 10
            facing = 1 if vx >= 0 else -1
        elif getattr(ctrl, "speaking", False):
            st = "talking"
        elif self.mode in ("listening", "command", "handsfree"):
            st = "listening"
            c = ctrl.caret_at_start
            if c is not None and c.source != "mouse":
                look_pt = QPoint(c.x, c.y)
        elif self.mode == "thinking":
            st = "thinking"
        elif self.mode == "done":
            st = "happy"
        elif self.mode == "error":
            st = "confused"
        elif time.time() - self._last_activity > SLEEP_AFTER_S and not self.hover and not self._out_feeding():
            st = "paused"
        else:
            st = "idle"
            if self.hover or self.menu_open:
                look_pt = QCursor.pos()
        if self.life.face is not None and st == "idle":
            facing = self.life.face
        if look_pt is not None:
            dx, dy = look_pt.x() - center.x(), look_pt.y() - (center.y() - BIRD * 0.25)
            if abs(dx) > 30:
                facing = 1 if dx > 0 else -1
            r.look(max(-1.0, min(1.0, dx / 220.0)) * facing, max(-1.0, min(1.0, dy / 220.0)))
        else:
            r.look(0.0, 0.0)
        r.face(facing)
        if st != self._bird_state:
            r.set_state(st)
            self._bird_state = st
        return float(getattr(ctrl, "speak_level", 0.0)) if st == "talking" else level

    def _bird_mode(self, paused: bool, level: float) -> float:
        b = self.bird
        ctrl = self.app.controller
        flying = self._dragging or (self.flight_target is not None and not self.life.grounded and
                                    math.hypot(self.spring.vx, self.spring.vy) > 60)
        if paused:
            st = "paused"
        elif flying:
            st = "flying"
            if not self._dragging:
                b.face("right" if self.spring.vx > 0 else "left")
        elif getattr(ctrl, "speaking", False):
            st = "talking"
        elif self.mode in ("listening", "command", "handsfree"):
            st = "listening"
            c = ctrl.caret_at_start
            if c is not None and c.source != "mouse":
                half = BIRD / 2
                b.look_at((c.x - (self.x() + CX - half)) * self.dpr, (c.y - (self.y() + CY - half)) * self.dpr)
        elif self.mode == "thinking":
            st = "thinking"
        elif self.mode == "done":
            st = "happy"
        elif self.mode == "error":
            st = "confused"
        elif time.time() - self._last_activity > SLEEP_AFTER_S and not self.hover and not self._out_feeding():
            st = "paused"                     # dozing off
        else:
            st = "idle"
            if self.life.face is not None:
                b.face("right" if self.life.face > 0 else "left")
            elif self.hover:
                m = QCursor.pos() - self.pos()
                b.look_at((m.x() - (CX - BIRD / 2)) * self.dpr, (m.y() - (CY - BIRD / 2)) * self.dpr)
        if st != self._bird_state:
            b.set_state(st)
            self._bird_state = st
        if st == "talking":
            return float(getattr(ctrl, "speak_level", 0.0))
        return level

    def _tick(self):
        now = time.time()
        dt = min(0.05, now - self._last_frame)
        self._last_frame = now
        try:
            fr = getattr(self, "_fg_result", None)
            if fr is not None:
                self._fg_result = None
                self.badge_persona, self.badge_pinned, self.badge_app, self.fullscreen_app = fr
            if self.user_hidden:
                return
            self.hover = self.isVisible() and self._pointer_on_bird()
            self.life.tick(now)
            self._update_perch_nest()
            if self.life.in_nest:
                if self.isVisible():
                    self.hide()
                return
            hide_full = self.fullscreen_app and self.mode == "idle" and not self.menu_open
            if hide_full and self.isVisible():
                self.hide()
                return
            if not hide_full and not self.isVisible():
                self.show()
            if self.mode in ("listening", "command", "handsfree"):
                self._plan_flight()
            self._fly(dt)
            # springy squash
            self._squash_v += (-180 * self._squash - 14 * self._squash_v) * dt
            self._squash += self._squash_v * dt
            if not self._dragging and self.flight_target is None:
                self._tilt *= 0.86
            self.particles.step(dt)
            lively = self._out_feeding()
            target = 1.0 if (self.hover or self.mode != "idle" or self.menu_open or self._dragging or lively) else 0.62
            if not self.app.controller.enabled and not self.hover:
                target = 0.5
            self.opacity += (target - self.opacity) * min(1.0, dt * 8)
            self.update()
        finally:
            busy = (self.mode != "idle" or self.hover or self.flight_target is not None or self._dragging
                    or self.life.foraging or self.life.going_home
                    or self.particles.active or abs(self._squash) > 0.002 or self.menu_open)
            want = 16 if busy else 42
            if self.user_hidden:
                want = self.HIDDEN_TICK_MS           # nothing to draw: only watch for being shown again
            elif self.life.in_nest and not busy:
                want = self.NEST_TICK_MS             # asleep in the nest: its life goes on, no frames are drawn
            if self._timer.interval() != want:
                self._timer.setInterval(want)

    def paintEvent(self, _):
        g = QPainter(self)
        g.setRenderHint(QPainter.RenderHint.Antialiasing)
        g.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        g.setOpacity(self.opacity)
        scale = self.life.scale()
        if scale < 0.999:                                 # shrinking into / growing out of the notch nest
            g.translate(CX, FEET_Y)
            g.scale(scale, scale)
            g.translate(-CX, -FEET_Y)
        c = p()
        ctrl = self.app.controller
        now = time.time()
        paused = not ctrl.enabled
        level = ctrl.recorder.level if ctrl.recorder.active else 0.0
        color = self._state_color()
        listening = self.mode in ("listening", "command", "handsfree")
        flying = (self.flight_target is not None and not self.life.grounded) or self._dragging
        # aura + voice rings
        if color and not flying and scale > 0.95:
            strength = 0.65 + 0.35 * math.sin(now * 2.2) if not listening else 0.7 + level * 0.8
            effects.aura(g, CX, CY + 4, BIRD * 0.62, color, strength)
            if listening:
                effects.voice_rings(g, CX, CY + 4, BIRD * 0.40, level, color, now)
                prog = ctrl.pause_progress()
                effects.countdown_arc(g, CX, CY + 4, BIRD * 0.47, prog, color)
        # contact shadow
        lift = 0.0
        b = self.bird
        if self.rig is not None and self.rig._act is not None and self.rig._act.name == "hop":
            u = self.rig._act.u(now)
            lift = 4 * u * (1 - u) * 0.6
        elif b is not None and b._act is not None and b._act.name in ("hop",):
            u = min(1.0, max(0.0, (now - b._act.start) / max(1e-3, b._act.end - b._act.start)))
            lift = 4 * u * (1 - u) * b._act.data.get("h", 0.08) * 3
        if flying:
            lift = 1.0
        if scale > 0.95 and not (self.life.perch_nest and self.life.at_perch()):
            effects.contact_shadow(g, CX, FEET_Y + 2, BIRD * 0.30, lift, c.dark)
        self.life.paint_seeds(g)
        peck, dip = self.life.peck_tilt(now)
        # sitting in its nest at the perch (no notch): far rim behind the bird, bowl in front of it
        in_perch_nest = self.life.perch_nest and self.life.at_perch()
        if in_perch_nest:
            from parrot.frontend.parrot import nest as _nest
            nb, nf = _nest.layers(*_nest.PERCH, float(self.devicePixelRatioF() or 2.0))
            nest_pos = QPointF(CX - _nest.PERCH[0] / 2 - _nest.PAD, PERCH_RIM_Y - _nest.PERCH[2] / 2 - _nest.PAD)
            g.drawPixmap(nest_pos, nb)
        # the bird
        if self.rig is not None:
            lvl = self._rig_mode(paused, level)
            r = self.rig
            r.extra_tilt = 0.0
            g.save()
            if paused:
                g.setOpacity(self.opacity * 0.75)
            g.translate(CX, FEET_Y + dip)
            g.rotate(self._tilt + peck)
            sq = max(-0.2, min(0.2, self._squash))
            g.scale(1 + sq * 0.6, 1 - sq)
            g.translate(-CX, -FEET_Y)
            size = BIRD * 1.22
            r.paint(g, QRectF(CX - size / 2, FEET_Y - size * 0.95, size, size), now, lvl,
                    dt=min(0.05, max(0.001, now - getattr(self, "_rig_t", now - 0.016))))
            self._rig_t = now
            g.restore()
        elif b is not None:
            with self._bird_lock:
                frame = b.frame(now, self._bird_mode(paused, level))
            if paused:
                gray = ImageOps.grayscale(frame).convert("RGBA")
                gray.putalpha(frame.getchannel("A"))
                frame = gray
            img = _pil_to_qimage(frame, self.dpr)
            g.save()
            g.translate(CX, FEET_Y + dip)
            g.rotate(self._tilt + peck)
            sq = max(-0.2, min(0.2, self._squash))
            g.scale(1 + sq * 0.6, 1 - sq)
            g.translate(-CX, -FEET_Y)
            g.drawImage(QRectF(CX - BIRD / 2, CY - BIRD / 2, BIRD, BIRD), img)
            g.restore()
        if in_perch_nest:
            g.drawPixmap(nest_pos, nf)
        self.life.paint_carried(g, now)
        # marks
        if self.mode == "thinking":
            effects.thinking_dots(g, CX + 26, CY - BIRD / 2 + 8, now, c.accent)
        elif self.mode == "done" and now - self.mode_since < 2.2:
            self._check_badge(g, CX + 30, CY + 26, min(1.0, (now - self.mode_since) / 0.25))
        if paused or self._bird_state == "paused":
            self.particles.sleepy(now, CX + 24, CY - BIRD / 2 + 14)
        self.particles.paint(g)
        if scale > 0.95 and not self.life.foraging and not self.life.going_home:
            self._draw_badge(g, expanded=self.hover or self.menu_open or (self.mode != "idle"))

    def _state_color(self) -> str | None:
        c = p()
        return {"listening": c.listen, "command": c.command, "handsfree": c.handsfree, "thinking": c.accent,
                "error": c.warn, "done": c.accent}.get(self.mode)

    def _check_badge(self, g: QPainter, x: float, y: float, t: float):
        c = p()
        s = 11 * (0.6 + 0.4 * min(1.0, t * 1.2)) + (1.5 * math.sin(t * math.pi) if t < 1 else 0)
        g.setPen(QPen(QColor("#FFFFFF"), 2))
        g.setBrush(qcolor(c.accent))
        g.drawEllipse(QPointF(x, y), s, s)
        icons.paint(g, "check", QRectF(x - s * 0.62, y - s * 0.62, s * 1.24, s * 1.24), "#FFFFFF", 3.0)

    def _draw_badge(self, g: QPainter, expanded: bool):
        c = p()
        pid = self.badge_persona.get("id") if self.badge_persona else None
        icon_name = PERSONA_ICONS.get(pid, "sparkles")
        name = self.badge_persona["name"] if self.badge_persona else "Auto"
        text = f"{name} · {self.badge_app}" if expanded and self.badge_app else (name if expanded else "")
        g.setFont(theme.font(11.5, theme.QFont.Weight.DemiBold))
        fm = g.fontMetrics()
        tw = fm.horizontalAdvance(text) if text else 0
        h = 24
        w = 26 + (tw + 8 if text else 0) + (14 if self.badge_pinned else 0)
        x0 = CX - w / 2
        rect = QRectF(x0, BADGE_Y - h / 2, w, h)
        path = QPainterPath()
        path.addRoundedRect(rect, h / 2, h / 2)
        g.setPen(QPen(qcolor(c.float_border), 1))
        g.setBrush(qcolor(c.float_bg))
        g.drawPath(path)
        icons.paint(g, icon_name, QRectF(x0 + 7, BADGE_Y - 7, 14, 14), c.accent, 2.0)
        if text:
            g.setPen(qcolor(c.text))
            g.drawText(QRectF(x0 + 26, BADGE_Y - h / 2, tw + 4, h), Qt.AlignmentFlag.AlignVCenter, text)
        if self.badge_pinned:
            icons.paint(g, "pin", QRectF(x0 + w - 18, BADGE_Y - 6, 12, 12), c.text2, 2.0)


__all__ = ["DesktopParrot", "Spring", "W", "H", "CX", "CY"]
