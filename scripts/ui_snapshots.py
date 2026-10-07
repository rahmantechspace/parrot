"""Render Parrot's UI pieces offscreen to PNGs for visual review (no real controller needed).

    python scripts/ui_snapshots.py OUT_DIR [--dark]
"""
from __future__ import annotations

import os
import sys
import time
import types

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("PARROT_DATA_DIR", "/tmp/parrot-snap-data")
os.environ.setdefault("PARROT_NO_KEYRING", "1")

from PySide6.QtCore import QPoint
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QApplication

app = QApplication(sys.argv[:1])
from parrot import config  # noqa: E402
from parrot.ui import theme  # noqa: E402

OUT = sys.argv[1] if len(sys.argv) > 1 else "."
DARK = "--dark" in sys.argv
theme.set_mode("dark" if DARK else "light")
theme.apply_palette(app)
os.makedirs(OUT, exist_ok=True)


class FakeRecorder:
    active = True
    level = 0.55


class FakeController:
    enabled = True
    hands_free = False
    listening = False
    speaking = False
    speak_level = 0.0
    caret_at_start = None
    recorder = FakeRecorder()

    def pause_progress(self):
        return 0.4

    def persona_for(self, ctx):
        return None, False


def fake_app():
    s, pers, mem, hist = config.load_all()
    noop = lambda *a, **k: None  # noqa: E731
    return types.SimpleNamespace(settings=s, controller=FakeController(), personas=pers, memory=mem, history=hist,
                                 set_enabled=noop, toggle_parrot=noop, open_main=noop, refresh_ui=noop,
                                 menu_closed=noop, parrot=None)


def grab(widget, name, bg="#E9ECF1"):
    img = QImage(widget.size() * 2, QImage.Format.Format_ARGB32)
    img.setDevicePixelRatio(2)
    img.fill(QColor("#1B1E24" if DARK else bg))
    g = QPainter(img)
    widget.render(g, QPoint(0, 0))
    g.end()
    path = os.path.join(OUT, name + (".dark" if DARK else "") + ".png")
    img.save(path)
    print(path)


def parrot_states():
    from parrot.ui.parrot import DesktopParrot
    a = fake_app()
    w = DesktopParrot(a)
    for _ in range(200):
        if w.bird is not None or w.rig is not None:
            break
        time.sleep(0.05)
    w.badge_persona = a.personas.get("personas")[2]
    w.badge_app = "Outlook"
    for mode, extra in (("idle", {}), ("listening", {}), ("thinking", {}), ("done", {}), ("error", {})):
        w.mode = mode
        w.mode_since = time.time() - 0.3
        w.hover = mode != "idle"
        w.opacity = 1.0
        if mode == "done":
            w.celebrate("done")
            for _ in range(8):
                w.particles.step(0.03)
        for _ in range(3):
            w._tick()
        grab(w, f"parrot_{mode}")


def bubble():
    from parrot.ui.bubble import Bubble
    b = Bubble()
    b.set_anchor(QPoint(0, 100), "right", 30)
    b.show_status("listening", "Listening…", "hey Priya just wanted to say the launch review moved to Thursday at three")
    grab(b, "bubble_listening")
    b.show_status("done", "38 words · 1.4s", "Email style · Outlook")
    grab(b, "bubble_done")


def quickmenu():
    from parrot.ui.quickmenu import QuickMenu
    a = fake_app()
    a.settings.data["pinned_persona"] = None
    m = QuickMenu(a, QPoint(0, 300), "right")
    m.setWindowOpacity(1.0)
    grab(m, "quickmenu")


def card():
    from parrot.ui.answercard import AnswerCard
    a = fake_app()
    a.status = lambda *x, **k: None
    a.controller.stop_speaking = lambda: None
    c = AnswerCard(a)
    c.set_anchor(QPoint(0, 300), "right")
    c.show_thinking("What does this error mean?", "VS Code", "Looking at your screen")
    grab(c, "card_thinking")
    c.show_answer("**`TypeError: NoneType is not subscriptable`** means you indexed something that is `None`.\n\n"
                  "- `user` came back empty from `get_user()`\n- check the id before `user[\"name\"]`\n\n"
                  "Add a guard: `if user is None: return`.")
    grab(c, "card_answer")


def notch():
    from parrot.ui.notch import NotchIsland
    a = fake_app()
    n = NotchIsland(a)
    n.has_notch = True
    n.nx, n.ny, n.nw, n.nh = 668.0, 0.0, 160.0, 32.0
    n._origin = QPoint(int(n.nx - 128 - 20), 0)
    for _ in range(100):
        if n._bird is not None:
            break
        time.sleep(0.05)
    for name, state, title, sub, o, d, pk in (
            ("notch_peek", "idle", "", "", 0, 0, 1),
            ("notch_listening", "listening", "Listening…", "hey team the deploy is done and everything looks green", 1, 1, 0),
            ("notch_done", "done", "38 words · 1.2s", "Email style · Outlook", 1, 1, 0)):
        n.state, n.title, n.sub = state, title, sub
        n.open_t, n.drop_t, n.peek_t = o, d, pk
        n.levels = [0.2 + 0.6 * abs(((i * 37) % 11) / 11 - 0.5) for i in range(18)]
        grab(n, name, bg="#D9DEE6")


if __name__ == "__main__":
    which = [a for a in sys.argv[2:] if not a.startswith("--")] or ["parrot", "bubble"]
    if "parrot" in which:
        parrot_states()
    if "bubble" in which:
        bubble()
    if "menu" in which:
        quickmenu()
    if "card" in which:
        card()
    if "notch" in which:
        notch()
