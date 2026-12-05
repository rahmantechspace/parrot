"""The Qt interface builds and paints in every state, in light and dark, without errors (offscreen)."""
import os
import time

import pytest
from PySide6.QtCore import QPoint, QRectF
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QApplication

from parrot import qtutil
from parrot.frontend import theme


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    qtutil.install()
    return app


@pytest.fixture(autouse=True)
def _close_windows(qapp):
    """Nothing a test opened may keep animating into the next test: stop timers, close and delete windows."""
    yield
    from PySide6.QtCore import QCoreApplication, QEvent, QTimer
    for w in QApplication.topLevelWidgets():
        for t in w.findChildren(QTimer):
            t.stop()
        w.close()
        w.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    qapp.processEvents()


@pytest.fixture(params=["light", "dark"])
def mode(request, qapp):
    theme.set_mode(request.param)
    theme.apply_palette(qapp)
    yield request.param
    theme.set_mode("light")


class _App:
    """The slice of ParrotApp the UI uses, around a real (fake-backed) controller."""

    def __init__(self, ctrl):
        self.controller = ctrl
        self.settings, self.personas, self.memory, self.history = ctrl.settings, ctrl.personas, ctrl.memory, ctrl.history
        self.paths = ctrl.paths
        self.parrot = None
        self.calls = []

    def apply_settings(self):
        return {}

    def __getattr__(self, name):
        return lambda *a, **k: self.calls.append(name)


def _paint(widget):
    img = QImage(widget.size(), QImage.Format.Format_ARGB32)
    img.fill(QColor("#808080"))
    g = QPainter(img)
    widget.render(g, QPoint(0, 0))
    g.end()
    return img


def test_rig_paints_every_state(qapp):
    from parrot.frontend.parrot.rig import STATES, ParrotRig
    rig = ParrotRig(seed=1)
    img = QImage(200, 200, QImage.Format.Format_ARGB32)
    for st in STATES:
        rig.set_state(st)
        for face in (1, -1):
            rig.face(face)
            rig.look(0.8, -0.5)
            g = QPainter(img)
            for k in range(20):
                rig.paint(g, QRectF(0, 0, 200, 200), 10 + k / 30, 0.6)
            g.end()


def test_desktop_parrot_states(qapp, ctrl, mode):
    from parrot.frontend.parrot.desktop import DesktopParrot
    w = DesktopParrot(_App(ctrl))
    for st in ("listening", "command", "working", "done", "error", "info"):
        w.set_status(st, "Title", "sub", duration=1)
        w._tick()
        _paint(w)
    w.celebrate("thanks")
    w.set_style("classic")
    w._tick()
    w.set_style("modern")
    _paint(w)


def test_bubble_menu_and_card(qapp, ctrl, mode):
    from parrot.frontend.answercard import AnswerCard
    from parrot.frontend.bubble import Bubble
    from parrot.frontend.quickmenu import QuickMenu
    app = _App(ctrl)
    b = Bubble()
    b.set_anchor(QPoint(300, 300), "right")
    b.show_status("listening", "Listening…", "hello there " * 20)
    b.update_live("a much longer live transcript " * 10)
    _paint(b)
    m = QuickMenu(app, QPoint(300, 300), "right")
    _paint(m)
    m.close_menu()
    c = AnswerCard(app)
    c.set_anchor(QPoint(300, 300), "left")
    c.show_thinking("What is this?", "Chrome", "preview")
    c.show_progress("Transcribing · 40%")
    c.show_answer("**Answer** with `code` and\n\n- a\n- b")
    assert c.height() > 150                         # rebuilt card is measured with its new content
    c.show_answer("A transcript", kind="transcript")
    c.show_error("Something failed")
    _paint(c)


def test_notch_island(qapp, ctrl):
    from parrot.frontend.parrot.notch import NotchIsland
    n = NotchIsland(_App(ctrl))
    _paint(n)                                       # hidden: nothing drawn
    for st in ("listening", "working", "done", "error"):
        n.set_status(st, "Title", "words words words")
        for _ in range(40):
            n._last -= 0.02
            n._tick()
        assert n.out > 0.8                          # hanging out of the notch while it works
        _paint(n)
    n.clear_status()
    for _ in range(80):
        n._last -= 0.02
        n._tick()
    assert n.out < 0.1                              # back behind the notch
    n.stop()


def _notch_ticks(n, seconds, step=0.02):
    for _ in range(int(seconds / step)):
        n._last -= step
        n._tick()
        n._phase_t0 -= step
        if n.phase == "peek":
            n._peek_until -= step


def _alpha_inside_notch(n):
    from PySide6.QtGui import QImage
    img = QImage(n.size(), QImage.Format.Format_ARGB32)
    img.fill(0)
    n.render(img)
    r = n._local_notch().toRect()
    inside = max(img.pixelColor(x, y).alpha() for x in range(r.left() + 10, r.right() - 10, 3)   # (rounded
                 for y in range(r.top() + 1, r.bottom() - 1, 3))                                 # corners)
    painted = sum(1 for x in range(0, img.width(), 2) for y in range(0, img.height(), 2)
                  if img.pixelColor(x, y).alpha() > 0)
    return inside, painted


def test_notch_peeks_on_its_own_and_preens_never_from_the_mouse(qapp, ctrl, monkeypatch):
    """The mouse just below the notch must not trigger anything (it would get in the way of the apps there)."""
    from PySide6.QtCore import QPointF

    from parrot.frontend.parrot import notch as N
    n = N.NotchIsland(_App(ctrl))
    monkeypatch.setattr(n, "_pointer", lambda: QPointF(n._local_notch().center().x(), n.nh + 5))
    n._next_peek = time.time() + 1000
    _notch_ticks(n, 0.6)
    assert n.phase == "home" and n.out < 0.05                       # pointer right at the notch: nothing
    n._next_peek = 0                                                # time for a spontaneous peek
    _notch_ticks(n, 0.9)
    assert n.phase == "peek" and n.out > 0.3 and n._preened         # leaning out, preening
    inside, painted = _alpha_inside_notch(n)
    assert inside == 0 and painted > 0                              # only the bird, never inside the notch
    _notch_ticks(n, 5.0)
    assert n.phase == "home" and n.out < 0.05                       # back in
    n.stop()


def test_notch_landing_nest_then_slides_inside(qapp, ctrl):
    from parrot.frontend.parrot.notch import NotchIsland
    n = NotchIsland(_App(ctrl))
    right, left = n.landing_point(1), n.landing_point(-1)
    assert right.x() > n.nx + n.nw - 10 and left.x() < n.nx + 10     # beside the notch, on each side
    n.prepare_landing(1)
    _notch_ticks(n, 0.6)
    assert n.phase == "landing" and n.nest_t == 1.0                 # the nest is half out
    inside, painted = _alpha_inside_notch(n)
    assert inside == 0 and painted > 0
    n.set_occupied(True)                                            # the parrot landed on it
    _notch_ticks(n, 0.3)
    assert n.phase == "settling"
    _notch_ticks(n, 1.5)
    assert n.phase == "home"                                        # slid inside
    _inside, painted = _alpha_inside_notch(n)
    assert painted == 0                                             # nothing left on screen
    n.stop()


def test_main_window_every_page(qapp, ctrl, mode):
    from parrot.frontend.main_window import NAV, MainWindow
    w = MainWindow(_App(ctrl))
    for key, *_ in NAV:
        if key:
            w.show_page(key)
            assert w.current == key, key
    w.rebuild()
    _paint(w)


def test_onboarding_every_step(qapp, ctrl, mode):
    from parrot.frontend.onboarding import STEPS, Onboarding
    o = Onboarding(_App(ctrl))
    for i in range(len(STEPS)):
        o._go(i)
        _paint(o)
    ctrl.router._can = False
    o._go(STEPS.index("connect"))
    assert not o.next_btn.isEnabled()               # can't continue without a working provider


def test_provider_card_detects_and_masks(qapp, ctrl):
    from parrot.backend.ai.models import catalog
    from parrot.frontend.provider_panel import KeyPasteBox, ProviderCard
    got = []
    box = KeyPasteBox(lambda pid, key: got.append(pid))
    box.edit.setText("sk-ant-api03-" + "x" * 40)
    assert got == ["anthropic"] and box.edit.text() == ""      # recognised and moved on, not left in the field
    card = ProviderCard(_App(ctrl), "openai")
    assert card.key_edit.echoMode() == card.key_edit.EchoMode.Password
    card.key_edit.setText('  "sk-proj-abc"  ')
    assert card.key_edit.text() == "sk-proj-abc"                # pasted quotes/spaces are trimmed
    assert catalog.detect_provider("gsk_abc") == "groq"


def test_icons_render(qapp):
    from parrot.frontend import icons
    for name in icons.names():
        assert not icons.pixmap(name, 18, "#000").isNull(), name


_ = (os, time)


def test_menu_bar_mark_is_a_parrot(qapp):
    from parrot.frontend import mark
    pm = mark.pixmap(18, "#000000", 2.0)
    img = pm.toImage()
    filled = sum(1 for x in range(img.width()) for y in range(img.height()) if img.pixelColor(x, y).alpha() > 128)
    assert 0.2 < filled / (img.width() * img.height()) < 0.6


def test_apps_page_tone_and_rules_per_app(qapp, ctrl, mode):
    from parrot.frontend.pages.apps import AppsPage
    page = AppsPage(_App(ctrl))
    names = [page.list.item(i).text() for i in range(page.list.count())]
    assert {"Teams", "Slack", "Outlook"} <= set(names)
    page.sel = "slack"
    page._load()
    assert "Messaging" in page.style_pill.text()
    page._pick_tone("casual")
    page.rules_box.setPlainText("Always add @ before full names.")
    page._save()
    assert ctrl.rules.get("slack") == {"tone": "casual", "rules": "Always add @ before full names."}
    assert "Slack   •" in [page.list.item(i).text() for i in range(page.list.count())]
    # the controller uses it straight away
    from parrot.apps import AppContext
    assert "Always add @" in ctrl.rules.prompt_addendum(AppContext(process="slack.exe"))
    # a website keyword
    page.add_box.setEditText("jira")
    page._add()
    assert page.sel == "jira"
    page._reset()
    page.sel = "slack"
    page._reset()
    assert ctrl.rules.all_apps() == {}
    _paint(page)


def test_parrot_flies_to_the_pointer_when_no_caret_is_known(qapp, ctrl, monkeypatch):
    from PySide6.QtCore import QPoint

    from parrot.frontend.parrot import desktop as P
    monkeypatch.setattr(P.QCursor, "pos", staticmethod(lambda: QPoint(400, 300)))
    bird = P.DesktopParrot(_App(ctrl))
    ctrl.caret_at_start = None
    bird.set_status("listening")
    bird._plan_flight()
    assert bird.flight_target is not None                  # straight away, no waiting
    t = bird.flight_target
    assert abs(t.x() + P.CX - 440) < 80 and abs(t.y() + P.CY - 300) < 120
    # an exact caret shows up a moment later: one hop over to it
    from parrot.backend.platform.base import CaretInfo
    ctrl.caret_at_start = CaretInfo(150, 200, 2, 18, "ax", True)
    bird._plan_flight()
    assert bird.flight_target != t and bird._flew_to_caret
    bird._timer.stop()


def test_hiding_the_parrot_for_the_notch_never_saves_parrot_off(qapp, ctrl):
    from parrot.frontend.parrot.desktop import DesktopParrot
    ctrl.settings.set("desktop_parrot", True)
    bird = DesktopParrot(_App(ctrl))
    bird.set_user_hidden(True, remember=False)
    assert ctrl.settings.get("desktop_parrot") is True
    bird._timer.stop()


def _run(bird, seconds, step=0.02, paint=False):
    """Advance the parrot's clock: frames + flights settle instantly-ish (offscreen). `paint` also draws each
    frame, as the screen does: the illustrated bird moves on (turns, changes pose) only when it is drawn."""
    import time as _t
    end = _t.time() + seconds
    while _t.time() < end:
        bird._last_frame -= step
        bird._tick()
        if paint:
            _paint(bird)
        if bird.flight_target is not None:                    # finish flights quickly in tests
            t = bird.flight_target
            bird.spring.x, bird.spring.y, bird.spring.vx, bird.spring.vy = t.x(), t.y(), 0, 0
        _t.sleep(0.005)


def test_parrot_lives_in_the_notch_nest_and_flies_out_to_work(qapp, ctrl):
    from PySide6.QtCore import QPoint

    from parrot.frontend.parrot.desktop import BIRD, DesktopParrot
    bird = DesktopParrot(_App(ctrl))
    changes, landings = [], []
    bird.nest_changed.connect(changes.append)
    bird.nest_landing.connect(landings.append)
    notch_bird = 38.0

    def nest_fn(side):
        return (QPoint(700, 32) if side == 0 else QPoint(700 + 110 * side, 28)), notch_bird

    bird.set_nest(nest_fn)
    assert bird.life.in_nest and changes == [True] and not bird.isVisible()
    bird.set_status("listening")                              # shortcut pressed: takes off
    _run(bird, 0.1)
    assert not bird.life.in_nest and changes[-1] is False and bird.isVisible()
    bird.clear_status()                                       # done: flies home
    bird.mode_since -= 2
    bird.place_at(QPoint(1200, 500))                          # (somewhere right of the notch)
    bird.flight_target = None
    bird.flown = True
    bird.life.tick(time.time())
    assert landings == [1]                                    # the nest slides out on the right side
    assert abs(bird.life.scale() - 1.0) < 0.01                # far away: full size
    _run(bird, 0.4)
    assert bird.life.in_nest and changes[-1] is True          # landed on the nest
    spot = bird.life.nest_spot(1)
    bird.place_at(spot)
    bird.life.in_nest = False
    assert abs(bird.life.scale() - notch_bird / BIRD) < 0.01  # at the nest: exactly the notch bird's size
    bird.life.in_nest = True


def test_parrot_forages_for_seeds_when_you_are_away(qapp, ctrl, monkeypatch):
    from parrot.frontend.parrot.desktop import DesktopParrot
    idle = {"s": 200.0}
    monkeypatch.setattr(ctrl.platform, "idle_seconds", lambda: idle["s"], raising=False)
    bird = DesktopParrot(_App(ctrl))
    bird.show()
    life = bird.life
    life._last_activity = "bug"                               # next outing: seeds
    _run(bird, 0.05)
    assert life.foraging and 5 <= len(life.seeds) <= 7
    for _ in range(600):                                      # peck until the seeds are gone
        life._next_act = 0
        _run(bird, 0.02, paint=True)
        if not life.foraging:
            break
    assert not life.foraging and not life.seeds              # all eaten, on the way home
    assert not life.grounded
    # a dictation interrupts foraging at once
    life._last_forage = -10_000
    life._last_activity = "bug"
    _run(bird, 0.05)
    assert life.foraging
    bird.set_status("listening")
    _run(bird, 0.02)
    assert not life.foraging and not life.seeds


def test_the_parrot_is_drawn_bending_down_for_every_seed_and_for_the_bug(qapp, ctrl, monkeypatch):
    """What the user sees, not only what is counted: while a peck is under way the frame that is painted is the
    bent-down pose (the illustrated parrot) or a forward lean (the vector parrot)."""
    from parrot.frontend.parrot.desktop import DesktopParrot
    idle = {"s": 3.0}
    monkeypatch.setattr(ctrl.platform, "idle_seconds", lambda: idle["s"], raising=False)
    # dozing: the parrot itself has not been used for a long while (it nods off after 15 minutes), and it still
    # goes out to feed - it has to wake up for that, or the seeds vanish under a bird that stands there asleep
    for style, activity, dozing in (("classic", "seeds", True), ("classic", "bug", False), ("vector", "seeds", True)):
        ctrl.settings.set("parrot_style", style)
        idle["s"] = 3.0                                       # at work: it stays put while its art loads
        bird = DesktopParrot(_App(ctrl))
        bird.show()
        for _ in range(400):                                  # (the art is loaded off the main thread)
            if bird.bird is not None or bird.rig is not None:
                break
            _run(bird, 0.02)
        assert bird.bird is not None or bird.rig is not None
        life = bird.life
        life._last_activity = "bug" if activity == "seeds" else "seeds"
        if dozing:
            bird._last_activity = time.time() - 3600
        idle["s"] = 200.0                                     # away: out it goes
        _run(bird, 0.05, paint=True)
        assert life.foraging and life.activity == activity
        pecks = bent = 0
        was_pecking = False
        for _ in range(900):
            pecking = life._peck is not None
            if pecking:
                tilt, _dip = life.peck_tilt(time.time())
                drawn_bent = (bird.bird.pose_now == "peck") if bird.rig is None else abs(tilt) > 1.0
                bent += drawn_bent and not was_pecking and bird._bird_state != "paused"
                pecks += not was_pecking
            else:
                life._next_act = 0                            # no waiting between pecks
            was_pecking = pecking
            if not life.foraging:
                break
            _run(bird, 0.02, paint=True)
        assert pecks >= 1 and bent == pecks, (style, activity, dozing, pecks, bent)
        bird._timer.stop()
        bird.hide()


def test_the_card_hangs_under_the_notch_while_the_parrot_is_at_its_nest(qapp, ctrl):
    """Seen live with a second display arranged above the laptop: the parrot at its notch nest sits at the very
    top of the screen, its centre fell on the display above, and the answer card opened there."""
    import types

    from PySide6.QtCore import QPoint

    from parrot.app import ParrotApp
    from parrot.frontend.parrot.desktop import DesktopParrot
    bird = DesktopParrot(_App(ctrl))
    bird.set_nest(lambda side: (QPoint(700, 32) if side == 0 else QPoint(700 + 110 * side, 28), 38.0))
    bird.show()
    notch = types.SimpleNamespace(isVisible=lambda: True, anchor=lambda: (QPoint(700, 46), "below"))
    app = types.SimpleNamespace(parrot=bird, notch=notch)
    bird.life.in_nest = False
    bird.place_at(bird.life.nest_spot())                      # just out of the nest, still small
    assert bird.at_notch() and ParrotApp._anchor(app) == (QPoint(700, 46), "below")
    bird.place_at(QPoint(300, 500))                           # out on the screen, full size: the card follows it
    assert not bird.at_notch() and ParrotApp._anchor(app) == bird.anchor()
    app.notch = None                                          # no notch (another Mac, Windows): always the parrot
    bird.place_at(bird.life.nest_spot())
    assert ParrotApp._anchor(app) == bird.anchor()


def test_no_foraging_while_you_work(qapp, ctrl, monkeypatch):
    from parrot.frontend.parrot.desktop import DesktopParrot
    monkeypatch.setattr(ctrl.platform, "idle_seconds", lambda: 3.0, raising=False)
    bird = DesktopParrot(_App(ctrl))
    _run(bird, 0.1)
    assert not bird.life.foraging


def test_parrot_goes_home_even_when_the_pointer_rests_beside_it(qapp, ctrl, monkeypatch):
    """After flying to the pointer, the pointer is near the parrot's window: it must still fly home."""
    from PySide6.QtCore import QPoint

    from parrot.frontend.parrot import desktop as P
    bird = P.DesktopParrot(_App(ctrl))
    bird.set_nest(lambda side: (QPoint(700, 32) if side == 0 else QPoint(700 + 110 * side, 28), 38.0))
    bird.set_status("listening")
    _run(bird, 0.05)
    bird.place_at(QPoint(400, 300))
    near = bird.pos() + QPoint(int(P.CX + P.BIRD * 0.6), int(P.CY - P.BIRD * 0.45))   # inside the window
    monkeypatch.setattr(P.QCursor, "pos", staticmethod(lambda: near))
    bird.flight_target, bird.flown = None, True
    bird.clear_status()
    bird.mode_since -= 2
    _run(bird, 0.4)
    assert not bird.hover
    assert bird.life.in_nest                                    # flew home and landed on the nest


def test_parrot_hunts_a_bug_and_carries_it_home(qapp, ctrl, monkeypatch):
    from PySide6.QtCore import QPoint

    from parrot.frontend.parrot.desktop import DesktopParrot
    monkeypatch.setattr(ctrl.platform, "idle_seconds", lambda: 200.0, raising=False)
    bird = DesktopParrot(_App(ctrl))
    bird.show()
    bird.set_nest(lambda side: (QPoint(700, 32) if side == 0 else QPoint(700 + 110 * side, 28), 38.0))
    life = bird.life
    life._last_activity = "seeds"                             # next outing: a bug
    life._last_forage = -10_000
    _run(bird, 0.05)
    assert life.foraging and life.activity == "bug" and life.bug is not None
    bug = life.bug
    bug._timer.stop()                                         # hold it still so the test is deterministic
    bug.speed = 0.0
    bug.x = bird.x() + 400.0
    caught = False
    for _ in range(200):
        life._next_act = min(life._next_act, time.time())
        _run(bird, 0.02)
        if life.carrying:
            caught = True
            break
    assert caught and bug.caught                              # pecked it with the beak
    life._next_act = 0
    _run(bird, 0.6)
    assert life.in_nest and life.carrying is None             # carried it home into the nest


def test_without_a_nest_the_parrot_pecks_its_catch_down_at_the_perch(qapp, ctrl, monkeypatch):
    """No notch nest: it carries the bug back to its perch and eats it there, bending down for it like for any
    other bite, in both looks. The bug stays in the beak until the head is down."""
    from parrot.frontend.parrot.desktop import DesktopParrot
    monkeypatch.setattr(ctrl.platform, "idle_seconds", lambda: 3.0, raising=False)
    for style in ("classic", "vector"):
        ctrl.settings.set("parrot_style", style)
        bird = DesktopParrot(_App(ctrl))
        bird.show()
        for _ in range(400):                                  # (the art is loaded off the main thread)
            if bird.bird is not None or bird.rig is not None:
                break
            _run(bird, 0.02)
        life = bird.life
        assert not life.nest_mode
        bird.place_at(bird.home + QPoint(-300, 200))          # away from the perch, a bug in its beak
        life.carrying = "ladybird"
        life.fly_home()
        bent = False
        for _ in range(300):
            _run(bird, 0.02, paint=True)
            if life._peck is not None and life.carrying:
                tilt, _dip = life.peck_tilt(time.time())
                bent = bent or ((bird.bird.pose_now == "peck") if bird.rig is None else abs(tilt) > 1.0)
            if life._eat_at is None and not life.going_home:
                break
        assert bent and life.carrying is None and life.face is None, style
        assert bird.pos() == bird.home
        bird._timer.stop()
        bird.hide()


# Notch sizes (points) across MacBook models and display scalings: (screen width, notch width, notch height)
NOTCHES = {
    "Air 13 in": (1470, 180, 32),
    "Pro 14 in": (1512, 188, 38),
    "Air 15 in": (1710, 190, 33),
    "Pro 16 in": (1728, 200, 38),
    "Pro 16 in, More Space": (2056, 168, 32),
    "Pro 14 in, Larger Text": (1147, 228, 44),
}


@pytest.mark.parametrize("model", list(NOTCHES))
def test_notch_works_on_every_macbook(qapp, ctrl, model):
    from parrot.frontend.parrot.notch import GEOMETRY, NotchIsland
    sw, w, h = NOTCHES[model]
    notch = ((sw - w) / 2, 0.0, float(w), float(h))
    n = NotchIsland(_App(ctrl), notch=notch)
    x0, x1, top, feet = GEOMETRY["classic"]
    assert abs((feet - top) * n.frame - (h - 3)) < 0.5                       # the bird is as tall as the notch
    right, left = n.landing_point(1), n.landing_point(-1)
    assert right.x() > notch[0] + w - 5 and left.x() < notch[0] + 5          # nests sit beside the notch
    assert 0 < right.y() <= h + 2                                             # at menu-bar level
    n._next_peek = 0
    _notch_ticks(n, 0.9)
    assert n.phase == "peek" and n.out > 0.3
    inside, painted = _alpha_inside_notch(n)
    assert inside == 0 and painted > 0                                         # never drawn inside the notch
    n.prepare_landing(1)
    _notch_ticks(n, 0.6)
    n.set_occupied(True)
    _notch_ticks(n, 1.8)
    assert n.phase == "home"
    n.stop()


def test_no_notch_any_more_brings_the_parrot_out_to_its_perch(qapp, ctrl):
    """Lid closed / external display only: the nest disappears, the parrot appears at its desktop perch."""
    from PySide6.QtCore import QPoint

    from parrot.frontend.parrot.desktop import DesktopParrot
    bird = DesktopParrot(_App(ctrl))
    bird.set_nest(lambda side: (QPoint(700, 32) if side == 0 else QPoint(700 + 110 * side, 28), 38.0))
    assert bird.life.in_nest and not bird.isVisible()
    bird.set_nest(None)
    assert not bird.life.in_nest and bird.isVisible() and bird.pos() == bird.home


def test_pecking_beak_reaches_the_seed_on_the_ground(qapp):
    """The beak tip of the pecking pose is the lowest point in front of the feet, close to the ground."""
    from parrot.frontend.parrot import bird as B
    b = B.Bird(120)
    x, y = B._beak_tips(b._art)["peck"]
    assert 0.62 < x < 0.85                                    # in front of the feet (feet are at the centre)
    assert 0.82 < y <= 0.905                                  # down at the ground, not at head height


def test_any_input_sends_the_foraging_parrot_straight_home(qapp, ctrl, monkeypatch):
    """Touch the mouse or keyboard (or wake the screen) and the parrot gets out of the way at once."""
    from parrot.frontend.parrot.desktop import DesktopParrot
    idle = {"s": 200.0}
    monkeypatch.setattr(ctrl.platform, "idle_seconds", lambda: idle["s"], raising=False)
    bird = DesktopParrot(_App(ctrl))
    bird.show()
    life = bird.life
    life._last_activity = "bug"
    _run(bird, 0.05)
    assert life.foraging and life.seeds
    life._forage_t0 -= 2                                      # (it has been out for a moment)
    idle["s"] = 0.2                                           # the user moves the mouse
    _run(bird, 0.05)
    assert not life.foraging and not life.seeds and not life.grounded


def test_seed_and_bug_outings_follow_their_switches(qapp, ctrl, monkeypatch):
    from parrot.frontend.parrot.desktop import DesktopParrot
    monkeypatch.setattr(ctrl.platform, "idle_seconds", lambda: 200.0, raising=False)
    bird = DesktopParrot(_App(ctrl))
    bird.show()
    life = bird.life
    ctrl.settings.set("parrot_hunts", False)
    for last in ("seeds", "bug"):
        life._last_activity = last
        assert life._next_activity() == "seeds"               # bugs off: always seeds
    ctrl.settings.set("parrot_hunts", True)
    ctrl.settings.set("parrot_forages", False)
    assert life._next_activity() == "bug"
    ctrl.settings.set("parrot_hunts", False)                  # both off: it never goes out
    _run(bird, 0.1)
    assert not life.foraging
    # nobody there (away for hours) or the screen asleep: it stays home too
    ctrl.settings.set("parrot_forages", True)
    monkeypatch.setattr(ctrl.platform, "idle_seconds", lambda: 3 * 3600.0, raising=False)
    _run(bird, 0.1)
    assert not life.foraging
    monkeypatch.setattr(ctrl.platform, "idle_seconds", lambda: 200.0, raising=False)
    monkeypatch.setattr(ctrl.platform, "display_asleep", lambda: True, raising=False)
    _run(bird, 0.1)
    assert not life.foraging


def test_perch_nest_for_windows_and_macs_without_a_notch(qapp, ctrl):
    """No notch: the parrot sits in a nest at its perch; the empty nest stays there while it's out."""
    from PySide6.QtCore import QPoint

    from parrot.frontend.parrot.desktop import DesktopParrot
    bird = DesktopParrot(_App(ctrl))
    bird.show()
    life = bird.life
    assert life.perch_nest and life.at_perch()
    _run(bird, 0.05)
    assert bird._perch_win is None or not bird._perch_win.win.isVisible()     # sitting in it: drawn around the bird
    _paint(bird)
    bird.set_status("listening")                              # flies to the cursor
    _run(bird, 0.1)
    assert not life.at_perch() and bird._perch_win.win.isVisible()             # the nest stays behind
    home_rim = bird.home + QPoint(108, 0)
    assert abs(bird._perch_win.win.geometry().center().x() - home_rim.x()) < 12
    bird.clear_status()
    bird.mode_since -= 2
    _run(bird, 0.3)
    assert life.at_perch() and not bird._perch_win.win.isVisible()
    ctrl.settings.set("perch_nest", False)                    # the user switches the nest off
    assert not life.perch_nest
    bird.set_status("listening")
    _run(bird, 0.1)
    assert not bird._perch_win.win.isVisible()
    # nest off on a notch Mac too: it rests at its saved spot
    bird.clear_status()


def test_parrot_life_settings_exist_for_notch_and_no_notch(qapp, ctrl, monkeypatch):
    from parrot.frontend.pages.general import GeneralPage
    page = GeneralPage(_App(ctrl))
    text = " | ".join(lbl.text() for lbl in page.findChildren(__import__("PySide6.QtWidgets").QtWidgets.QLabel))
    assert "A nest at its perch" in text and "Eat seeds when I'm away" in text and "Chase bugs when I'm away" in text
    monkeypatch.setattr(ctrl.platform, "notch", lambda screen=None: (668.0, 0.0, 160.0, 28.0), raising=False)
    monkeypatch.setattr("parrot.config.IS_MAC", True)
    page = GeneralPage(_App(ctrl))
    text = " | ".join(lbl.text() for lbl in page.findChildren(__import__("PySide6.QtWidgets").QtWidgets.QLabel))
    assert "Nest in the notch" in text and "Peek out of the notch" in text
    assert "Come out when I point at the notch" in text
    assert "A nest at its perch" in text             # a notch Mac too: for when the parrot lives on the desktop


def test_pointing_at_the_notch_brings_the_parrot_out_and_it_can_be_clicked(qapp, ctrl):
    from PySide6.QtCore import QPointF

    from parrot.frontend.parrot.notch import NotchIsland
    n = NotchIsland(_App(ctrl))
    n._next_peek = time.time() + 1000
    notch = n._local_notch()
    at = [QPointF(notch.right() - 10, notch.center().y())]
    n._pointer = lambda: at[0]
    _notch_ticks(n, 0.2)
    assert n.phase == "home" and n.out < 0.05                       # only passing over it: nothing yet
    _notch_ticks(n, 0.8)
    assert n.phase == "hover" and n.side == 1 and n.out > 0.9       # out, on the side the pointer is on
    assert not n._hit_zone().isEmpty()                              # so it takes clicks
    inside, painted = _alpha_inside_notch(n)
    assert inside == 0 and painted > 0
    at[0] = n._bird_rect().center()                                 # the pointer goes to the bird: it stays
    _notch_ticks(n, 3.0)
    assert n.phase == "hover" and n.out > 0.9
    at[0] = QPointF(notch.center().x(), n.nh + 40)                  # the pointer leaves
    _notch_ticks(n, 0.6)
    assert n.phase == "hover"                                       # it lingers a moment
    _notch_ticks(n, 1.6)
    assert n.phase == "home" and n.out < 0.05 and n._hit_zone().isEmpty()
    at[0] = QPointF(notch.left() + 10, notch.center().y())          # from the other end: the other side
    _notch_ticks(n, 0.8)
    assert n.phase == "hover" and n.side == -1
    n.set_status("listening")                                       # dictation starts: no longer a hover
    _notch_ticks(n, 0.1)
    assert n.phase == "home" and n.out > 0.5                        # it stays out because it is working
    n.stop()


def test_coming_out_on_hover_can_be_switched_off(qapp, ctrl):
    from PySide6.QtCore import QPointF

    from parrot.frontend.parrot.notch import NotchIsland
    ctrl.settings.set("notch_hover", False)
    n = NotchIsland(_App(ctrl))
    n._next_peek = time.time() + 1000
    n._pointer = lambda: QPointF(n._local_notch().center())
    _notch_ticks(n, 1.5)
    assert n.phase == "home" and n.out < 0.05
    n.stop()


def test_notch_peek_can_be_switched_off(qapp, ctrl):
    from parrot.frontend.parrot.notch import NotchIsland
    ctrl.settings.set("notch_peek", False)
    n = NotchIsland(_App(ctrl))
    n._next_peek = 0
    _notch_ticks(n, 1.0)
    assert n.phase == "home" and n.out < 0.05
    n.stop()


def test_default_provider_can_be_chosen_in_settings(qapp, ctrl, monkeypatch):
    """With several keys connected, the user picks which one Parrot uses (and can switch back to Automatic)."""
    from parrot.backend.ai.router import AIRouter
    from parrot.frontend.pages.providers import ProvidersPage
    for var, val in (("OPENAI_API_KEY", "sk-test-openai-000000000000"), ("GROQ_API_KEY", "gsk_test_groq_0000000000")):
        monkeypatch.setenv(var, val)
    ctrl.settings.set("providers", {"openai": {"enabled": True}, "groq": {"enabled": True}})
    real = AIRouter(ctrl.settings)
    monkeypatch.setattr(ctrl, "router", real, raising=False)
    fake_app = _App(ctrl)
    fake_app.set_default_provider = lambda pid: ctrl.settings.set("default_provider", pid)
    page = ProvidersPage(fake_app)
    names = [page.default_box.itemText(i) for i in range(page.default_box.count())]
    assert names == ["Automatic", "OpenAI", "Groq"]
    assert page.default_box.currentText() == "Automatic" and page.hedge.isEnabled()
    page.default_box.setCurrentIndex(names.index("Groq"))
    page._default_picked(0)
    assert ctrl.settings.get("default_provider") == "groq"
    assert real.chain("polish")[0].provider == "groq"
    assert page.cards["groq"]._is_default and not page.cards["openai"]._is_default
    assert not page.hedge.isEnabled()                              # racing is off while one provider is chosen
    page.cards["openai"]._make_default()                           # "Use this one" on a card
    assert ctrl.settings.get("default_provider") == "openai"
    _paint(page)


def test_user_can_choose_the_provider_and_model_for_each_job(qapp, ctrl, monkeypatch, tmp_path):
    from parrot.backend.ai.models import model_cache
    from parrot.backend.ai.providers.base import ModelInfo
    from parrot.backend.ai.router import AIRouter
    from parrot.frontend.pages.providers import ProvidersPage
    monkeypatch.setenv("PARROT_DATA_DIR", str(tmp_path))
    for var, val in (("OPENAI_API_KEY", "sk-test-openai-000000000000"), ("GROQ_API_KEY", "gsk_test_groq_0000000000")):
        monkeypatch.setenv(var, val)
    ctrl.settings.set("providers", {"openai": {"enabled": True}, "groq": {"enabled": True}})
    ctrl.settings.set("routes", {})
    ctrl.settings.set("default_provider", None)
    model_cache.save("openai", [ModelInfo("gpt-4.1-mini", "", frozenset({"polish", "command"})),
                                ModelInfo("gpt-6-sol", "", frozenset({"polish", "command"})),
                                ModelInfo("gpt-4o-transcribe", "", frozenset({"stt"}))])
    real = AIRouter(ctrl.settings)
    monkeypatch.setattr(ctrl, "router", real, raising=False)
    fake_app = _App(ctrl)
    fake_app.apply_settings = lambda: real.reload()
    page = ProvidersPage(fake_app)
    prov, model = page._job_rows["polish"]
    items = [model.itemText(i) for i in range(model.count())]
    assert "gpt-6-sol" in items                                        # the account's own models are offered
    assert prov.itemText(0) == "Default (OpenAI)" and prov.currentIndex() == 0
    # choose a model for dictation clean-up
    model.setCurrentText("gpt-6-sol")
    page._job_model_picked("polish")
    assert real.chain("polish")[0].model == "gpt-6-sol"
    assert page.cards["openai"].combos["polish"].currentText() == "gpt-6-sol"       # the card shows the same
    # a model typed by hand
    prov, model = page._job_rows["command"]
    model.setEditText("my-custom-model")
    page._job_model_picked("command")
    assert real.chain("command")[0].model == "my-custom-model"
    # speech to text on Groq, everything else stays on OpenAI
    prov, model = page._job_rows["stt"]
    prov.setCurrentIndex(prov.findData("groq"))
    page._job_provider_picked("stt")
    assert real.chain("stt")[0].provider == "groq" and real.chain("polish")[0].provider == "openai"
    prov, model = page._job_rows["stt"]
    assert prov.currentData() == "groq" and model.currentText() == real.chain("stt")[0].model
    prov.setCurrentIndex(0)                                            # back to the default provider
    page._job_provider_picked("stt")
    assert real.chain("stt")[0].provider == "openai"
    _paint(page)


def test_every_switch_from_the_original_settings_page_exists(qapp, ctrl):
    """Earlier versions had these switches; each must be reachable in 2.0's settings."""
    from PySide6.QtWidgets import QLabel

    from parrot.frontend.pages.general import GeneralPage
    from parrot.frontend.pages.privacy import PrivacyPage
    from parrot.frontend.pages.voice import VoicePage
    text = ""
    for cls in (GeneralPage, VoicePage, PrivacyPage):
        text += " | ".join(lbl.text() for lbl in cls(_App(ctrl)).findChildren(QLabel)) + " | "
    for title in ("Clean up with AI", "Remove filler words", "Instant short phrases", "Finish when I pause",
                  "Type as I speak", "Listen for “Hey Parrot”", "Read answers aloud", "Expressive",
                  "Show the desktop parrot", "Fly to my cursor", "Status bubble", "Daily usage note",
                  "Put my clipboard back", "Look at my screen when I ask about it"):
        assert title in text, title


def _two_providers(ctrl, monkeypatch, tmp_path):
    from parrot.backend.ai.router import AIRouter
    monkeypatch.setenv("PARROT_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-openai-000000000000")
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaTestKey0000000000000000000000000000")
    ctrl.settings.update({"providers": {"openai": {"enabled": True}, "gemini": {"enabled": True}}, "routes": {},
                          "default_provider": "gemini", "voice_engine": "cloud", "cloud_voices": {},
                          "cloud_voice": "alloy"})
    real = AIRouter(ctrl.settings)
    monkeypatch.setattr(ctrl, "router", real, raising=False)
    fake_app = _App(ctrl)
    fake_app.apply_settings = lambda: real.reload()
    return real, fake_app


def test_read_aloud_voice_can_be_chosen_per_provider(qapp, ctrl, monkeypatch, tmp_path):
    """The voice list follows the provider that reads aloud, and each provider keeps its own favourite."""
    from parrot.frontend.voice_picker import VoicePicker
    real, fake_app = _two_providers(ctrl, monkeypatch, tmp_path)
    previews = []
    monkeypatch.setattr(ctrl, "speaker", lambda: type("S", (), {"preview": lambda self, v, e: previews.append((v, e))})(),
                        raising=False)
    picker = VoicePicker(fake_app)
    names = [picker.box.itemText(i) for i in range(picker.box.count())]
    assert picker.engine() == ("cloud", "gemini") and "Kore" in names and "alloy" not in names
    assert picker.box.currentText() == "Kore"                       # "alloy" was saved: its closest Gemini voice
    picker.box.setCurrentIndex(names.index("Puck"))
    picker._picked()
    assert ctrl.settings.get("cloud_voices") == {"gemini": "Puck"}
    picker._preview()
    assert previews == [("Puck", "cloud")]
    # the router speaks with that voice
    spoken = {}
    monkeypatch.setattr(type(real.provider("gemini")), "speak",
                        lambda self, text, model, voice=None, speed=1.0, timeout=30: (spoken.update(voice=voice), (b"x", "audio/wav"))[1])
    real.speak("hello")
    assert spoken["voice"] == "Puck"
    # switch read-aloud to OpenAI: its own voices, its own choice
    ctrl.settings.set("default_provider", "openai")
    real.reload()
    picker.reload()
    names = [picker.box.itemText(i) for i in range(picker.box.count())]
    assert picker.engine() == ("cloud", "openai") and "alloy" in names and "Puck" not in names
    assert ctrl.settings.get("cloud_voices")["gemini"] == "Puck"    # Gemini's choice is remembered


def test_read_aloud_can_use_the_built_in_voice_or_a_cloud_provider(qapp, ctrl, monkeypatch, tmp_path):
    from parrot.frontend.pages.providers import BUILT_IN, ProvidersPage
    real, fake_app = _two_providers(ctrl, monkeypatch, tmp_path)
    page = ProvidersPage(fake_app)
    prov, model = page._job_rows["tts"]
    assert prov.findData(BUILT_IN) >= 0 and prov.currentData() != BUILT_IN and model.isEnabled()
    assert page.voice_picker.engine() == ("cloud", "gemini")
    prov.setCurrentIndex(prov.findData(BUILT_IN))                   # use the computer's own voices
    page._job_provider_picked("tts")
    assert ctrl.settings.get("voice_engine") == "system"
    prov, model = page._job_rows["tts"]
    assert prov.currentData() == BUILT_IN and not model.isEnabled()
    assert page.voice_picker.engine()[0] == "system"
    prov.setCurrentIndex(prov.findData("openai"))                   # choosing a cloud provider turns cloud on
    page._job_provider_picked("tts")
    assert ctrl.settings.get("voice_engine") == "cloud" and real.chain("tts")[0].provider == "openai"
    assert page.voice_picker.engine() == ("cloud", "openai")
    _paint(page)


def test_quick_menu_keeps_everything_the_first_version_had(qapp, ctrl):
    """Copy last, the Hey Parrot switch and Quit were in the earlier quick menu: they must stay."""
    from PySide6.QtWidgets import QPushButton

    from parrot.frontend.quickmenu import QuickMenu
    from parrot.frontend.widgets import Toggle
    app = _App(ctrl)
    ctrl.settings.set("wake_word", False)
    m = QuickMenu(app, QPoint(300, 300), "right")
    buttons = {b.text().strip(): b for b in m.findChildren(QPushButton)}
    assert {"Copy last", "Hide parrot", "Dictate", "Ask or command"} <= set(buttons)
    from parrot.frontend.widgets import IconButton
    assert "Quit Parrot" in {b.toolTip() for b in m.findChildren(IconButton)}
    assert "Pause" in buttons or "Resume" in buttons
    assert len(m.findChildren(Toggle)) == 4                   # read aloud, see screen, Hey Parrot, sounds
    m._copy_last()
    assert ctrl.ui.shown("info")[-1][2] == "Nothing dictated yet"
    ctrl.history.add({"mode": "dictate", "text": "Ship it on Friday."})
    m._copy_last()
    assert ctrl.plat.clipboard == "Ship it on Friday."
    m._toggle("wake_word", True)
    assert ctrl.settings.get("wake_word") is True
    m.close_menu()


def test_about_page_download_and_report_buttons(qapp, ctrl, mode, monkeypatch, tmp_path):
    """Check for updates shows a Download button when something newer exists; Report a problem opens a pre-filled
    issue with the version and the (scrubbed) end of the log, through the user's browser."""
    from parrot import config
    from parrot.backend.core import support
    from parrot.frontend.pages.about import AboutPage
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / "parrot.log").write_text("INFO started\nERROR mic failed sk-ant-api03-abcdefghijklmnop\n", encoding="utf-8")
    monkeypatch.setattr(config, "log_dir", lambda: logs)
    monkeypatch.setattr(config, "HOMEPAGE", "https://github.com/o/parrot")
    app = _App(ctrl)
    app.check_updates = lambda manual, on_result: on_result(True, "Parrot 9.9.9 is available.",
                                                            "https://github.com/o/parrot/releases/tag/v9.9.9")
    page = AboutPage(app)
    page.resize(700, 500)
    assert not page.download.isVisibleTo(page)
    page._check()
    assert page.download.isVisibleTo(page) and page.download.text() == "Download Parrot 9.9.9"
    page._download()
    assert ctrl.platform.opened[-1].endswith("/tag/v9.9.9")
    page._result(False, "Couldn't check for updates right now.")
    assert page.download.isVisibleTo(page)                       # a failed re-check keeps the known download
    page._result(True, "You're on the latest version (9.9.9).", "")
    assert not page.download.isVisibleTo(page)
    page._check()
    page._report()
    issue = ctrl.platform.opened[-1]
    assert issue.startswith("https://github.com/o/parrot/issues/new?") and len(issue) <= support.MAX_URL
    from urllib.parse import parse_qs, urlsplit
    body = parse_qs(urlsplit(issue).query)["body"][0]
    assert "ERROR mic failed" in body and "abcdefghijklmnop" not in body and __import__("parrot").__version__ in body
    _paint(page)


def test_about_page_shows_a_known_update_on_open(qapp, ctrl, mode):
    from parrot.frontend.pages.about import AboutPage
    app = _App(ctrl)
    app.latest_release = ("9.9.9", "https://example.org/dl")
    page = AboutPage(app)
    assert page.download.isVisibleTo(page) and "9.9.9" in page.download.text()


def test_about_page_in_a_company_build_has_no_report_button(qapp, ctrl, mode, monkeypatch):
    from parrot import config
    from parrot.frontend.pages.about import AboutPage
    from parrot.frontend.widgets import Button
    monkeypatch.setattr(config, "HOMEPAGE", "")
    page = AboutPage(_App(ctrl))
    assert "Report a problem" not in [b.text() for b in page.findChildren(Button)]


def test_a_background_refresh_never_wipes_what_the_user_is_typing(qapp, ctrl):
    """A finished dictation refreshes the window. Text typed (or just dictated) into a settings field and not
    saved yet must survive that, and a theme change too."""
    from PySide6.QtTest import QTest

    from parrot.frontend.main_window import MainWindow
    w = MainWindow(_App(ctrl))
    w.show_page("apps")
    page = w.pages["apps"]
    assert not page.has_unsaved_edits()
    page.rules_box.setFocus()
    QTest.keyClicks(page.rules_box, "Always sign with my initials")
    assert page.has_unsaved_edits()
    w.refresh()                                         # what a finished dictation does
    assert page.rules_box.toPlainText() == "Always sign with my initials"
    w.rebuild()                                         # the system switching to dark mode
    assert w.pages["apps"] is page and page.rules_box.toPlainText() == "Always sign with my initials"
    page._save()
    assert not page.has_unsaved_edits()
    w.refresh()                                         # saved: the colours follow now
    assert w.pages["apps"] is not page

    w.show_page("styles")
    styles = w.pages["styles"]
    QTest.keyClicks(styles.instructions, " Keep it short.")
    typed = styles.instructions.toPlainText()
    w.refresh()
    assert styles.instructions.toPlainText() == typed


def test_onboarding_is_never_a_dead_end(qapp, ctrl):
    """Connected to a provider that cannot hear: the step says what is missing and offers to set it up later."""
    from parrot.frontend.onboarding import STEPS, Onboarding
    done = []
    o = Onboarding(_App(ctrl), on_done=lambda: done.append(1))
    o._go(STEPS.index("connect"))
    assert o.skip_btn.isVisibleTo(o) and o.skip_btn.text() == "Set up later"
    o.close()
    assert done == [1] and not o._poll.isActive()


def test_a_card_closed_while_the_answer_is_coming_stays_closed(qapp, ctrl):
    from parrot.frontend.answercard import AnswerCard
    c = AnswerCard(_App(ctrl))
    c.show_thinking("What is this?")
    assert c.alive
    c.close_card()
    c.show_answer("The answer nobody is waiting for")
    assert not c.alive and c.state == "thinking"
    c.show_answer("A transcript of a dropped file", kind="transcript")     # something new, not that answer
    assert c.alive and c.state == "answer"
    c.close_card()                                                          # closing a finished card: nothing held
    c.show_thinking("Next question")
    c.show_answer("Next answer")
    assert c.alive and c.answer == "Next answer"


def test_settings_pages_show_what_was_changed_elsewhere(qapp, ctrl):
    """A switch flipped from the parrot's menu, a word Parrot learned, a headset plugged in: the open page follows."""
    from parrot.frontend.pages.dictionary import DictionaryPage
    from parrot.frontend.pages.voice import VoicePage
    app = _App(ctrl)
    voice = VoicePage(app)
    switch = next(t for t, key, _d in voice._toggles if key == "speak_answers")
    was = switch.isChecked()
    ctrl.settings.set("speak_answers", not was)
    voice.refresh()
    assert switch.isChecked() is (not was)
    words = DictionaryPage(app)
    ctrl.memory.data.setdefault("terms", []).append("Siobhan")
    words.refresh()
    from PySide6.QtWidgets import QLabel
    shown = [w.text() for w in words.findChildren(QLabel)]
    assert "Siobhan" in shown


def test_the_microphone_is_remembered_by_name(monkeypatch):
    from parrot.backend.voice.stt import audio
    monkeypatch.setattr(audio, "list_input_devices", lambda: [(2, "Built-in"), (5, "Headset")])
    assert audio.input_device("Headset") == 5 and audio.input_device(None) is None
    assert audio.input_device("Unplugged mic") is None          # falls back to the system's default
    assert audio.input_device(2) == 2 and audio.input_device(9) is None


def test_the_answer_card_opens_web_links_only(qapp, monkeypatch):
    from PySide6.QtCore import QUrl

    from parrot.frontend import answercard
    opened = []
    monkeypatch.setattr(answercard.QDesktopServices, "openUrl", lambda url: opened.append(url.toString()))
    for link in ("https://example.com/a", "file:///etc/passwd", "ms-settings:privacy", "HTTP://example.com"):
        answercard._open_web_link(QUrl(link))
    assert opened == ["https://example.com/a", "http://example.com"]


def test_scrolling_over_a_picker_or_slider_does_not_change_it(qapp):
    """Found live on 4 Dec: scrolling the General page could move a picker such as the dictation language."""
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtWidgets import QApplication, QComboBox, QSlider, QWidget

    from parrot.frontend.widgets import WheelGuard

    guard = WheelGuard()
    qapp.installEventFilter(guard)
    try:
        page = QWidget()
        box = QComboBox(page)
        box.addItems(["Same as spoken", "English", "Spanish"])
        slider = QSlider(Qt.Orientation.Horizontal, page)
        slider.setRange(0, 100)
        slider.setValue(50)
        for w in (box, slider):
            for delta in (-120, 120):
                e = QWheelEvent(QPointF(5, 5), QPointF(5, 5), QPoint(0, 0), QPoint(0, delta),
                                Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                                Qt.ScrollPhase.NoScrollPhase, False)
                QApplication.sendEvent(w, e)
        assert box.currentText() == "Same as spoken"
        assert slider.value() == 50
    finally:
        qapp.removeEventFilter(guard)


def test_translating_dictation_is_off_unless_chosen_and_says_so(qapp, ctrl):
    """Seen live on 4 Dec: "Write my text in: English" was read as "in English letters" and every Hindi and
    Tamil dictation came out translated. The picker now says what it does, and the first choice is no translation."""
    from PySide6.QtWidgets import QComboBox, QLabel

    from parrot.frontend.pages.general import GeneralPage
    page = GeneralPage(_App(ctrl))
    text = " | ".join(lbl.text() for lbl in page.findChildren(QLabel))
    assert "Translate what I dictate" in text and "Write my text in" not in text
    box = next(b for b in page.findChildren(QComboBox) if b.findText("Don't translate") >= 0)
    assert box.currentText() == "Don't translate" and box.itemText(1) == "Translate to English"
    box.setCurrentIndex(1)
    assert ctrl.settings.get("output_language") == "English"            # saved the way the pipeline reads it
    box.setCurrentIndex(0)
    assert ctrl.settings.get("output_language") == "Same as spoken"


def test_the_parrots_menu_has_a_close_button_and_a_quick_click_elsewhere_closes_it(qapp, ctrl, monkeypatch):
    """Asked for on 5 Dec: a new user saw no way to close the menu. A click elsewhere was meant to close it, but
    a quick click or a trackpad tap was over between two looks at the mouse button and went unseen."""
    from PySide6.QtGui import QCursor

    from parrot.backend import platform as _platform
    from parrot.frontend.quickmenu import QuickMenu
    from parrot.frontend.widgets import IconButton
    app = _App(ctrl)
    m = QuickMenu(app, QPoint(300, 300), "right")
    tips = [b.toolTip() for b in m.findChildren(IconButton)]
    assert tips[-1] == "Close this menu"                              # last in the row, in the corner
    m.close_button.click()
    assert not m.alive

    plat = _platform.get()
    count = [100]
    monkeypatch.setattr(plat, "mouse_presses", lambda: count[0], raising=False)
    monkeypatch.setattr(plat, "mouse_down_anywhere", lambda: False, raising=False)      # the button is up again
    m = QuickMenu(app, QPoint(300, 300), "right")
    m._arm()
    monkeypatch.setattr(QCursor, "pos", staticmethod(lambda: m.geometry().center()))
    count[0] += 1                                                     # a click on the menu itself
    m._check_outside()
    assert m.alive
    monkeypatch.setattr(QCursor, "pos", staticmethod(lambda: m.geometry().bottomRight() + QPoint(200, 200)))
    m._check_outside()                                                # the pointer moved away, no new click
    assert m.alive
    count[0] += 1                                                     # a tap somewhere else, already over
    m._check_outside()
    assert not m.alive
