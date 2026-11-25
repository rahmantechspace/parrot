"""Render the main window pages and onboarding steps offscreen with a real controller (no hotkeys/mic)."""
from __future__ import annotations

import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("PARROT_DATA_DIR", "/tmp/parrot-snap-data2")
os.environ.setdefault("PARROT_NO_KEYRING", "1")

from PySide6.QtCore import QPoint
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QApplication

app = QApplication(sys.argv[:1])
from parrot import config, qtutil  # noqa: E402
from parrot.app import Bridge  # noqa: E402
from parrot.backend.platform.base import NullPlatform  # noqa: E402
from parrot.frontend import theme  # noqa: E402

OUT = sys.argv[1]
DARK = "--dark" in sys.argv
qtutil.install()
theme.set_mode("dark" if DARK else "light")
theme.apply_palette(app)


class FakeApp:
    def __init__(self):
        from parrot.backend.core.controller import Controller
        self.paths = config.Paths()
        self.settings, self.personas, self.memory, self.history = config.load_all(self.paths)
        self.bridge = Bridge()
        self.controller = Controller(self.settings, self.personas, self.memory, self.history, self.paths,
                                     self.bridge, NullPlatform())
        self.parrot = None

    def apply_settings(self):
        return {}

    def __getattr__(self, name):
        return lambda *a, **k: None


def grab(w, name):
    w.resize(w.size())
    img = QImage(w.size() * 2, QImage.Format.Format_ARGB32)
    img.setDevicePixelRatio(2)
    img.fill(QColor("#000000"))
    g = QPainter(img)
    w.render(g, QPoint(0, 0))
    g.end()
    p = os.path.join(OUT, name + (".dark" if DARK else "") + ".png")
    img.save(p)
    print(p)


fa = FakeApp()
which = [a for a in sys.argv[2:] if not a.startswith("--")]
if not which or "main" in which:
    from parrot.frontend.main_window import MainWindow
    win = MainWindow(fa)
    win.resize(980, 700)
    for key in ("apps", "home", "providers", "general", "voice", "shortcuts", "privacy", "styles", "dictionary", "history",
                "usage", "about"):
        win.show_page(key)
        win.pages[key].setGraphicsEffect(None)
        grab(win, f"win_{key}")
if not which or "onboarding" in which:
    from parrot.frontend.onboarding import STEPS, Onboarding
    ob = Onboarding(fa)
    for i, key in enumerate(STEPS):
        ob._go(i)
        ob.stack.currentWidget().setGraphicsEffect(None)
        grab(ob, f"ob_{key}")
