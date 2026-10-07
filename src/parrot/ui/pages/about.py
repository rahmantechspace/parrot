"""About: version, updates, logs, credits."""

from __future__ import annotations

import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout

from ... import __version__, config
from ..widgets import Button, StatusLine, label
from .base import Page

CREDIT = "Built with ♥ by Rahman"


class AboutPage(Page):
    title = "About"
    icon = "info"

    def build(self):
        c = self.card()
        row = QHBoxLayout()
        row.setSpacing(16)
        art = label()
        pm = QPixmap(str(config.resource_path("app_icon.png")))
        dpr = self.devicePixelRatioF() or 2
        pm = pm.scaled(int(64 * dpr), int(64 * dpr), Qt.AspectRatioMode.KeepAspectRatio,
                       Qt.TransformationMode.SmoothTransformation)
        pm.setDevicePixelRatio(dpr)
        art.setPixmap(pm)
        row.addWidget(art)
        col = QVBoxLayout()
        col.addWidget(label("Parrot", "title"))
        plat = "macOS" if sys.platform == "darwin" else "Windows" if sys.platform == "win32" else sys.platform
        col.addWidget(label(f"Version {__version__} · {plat}", "body2"))
        col.addWidget(label(CREDIT, "callout"))
        row.addLayout(col, 1)
        c.add(row)
        btns = QHBoxLayout()
        btns.addWidget(Button("Check for updates", "secondary", "refresh", self._check))
        btns.addWidget(Button("Open logs", "ghost", "external",
                              lambda: self.ctrl.platform.reveal_file(config.log_dir() / "parrot.log")))
        btns.addStretch(1)
        c.add(btns)
        self.status = StatusLine()
        c.add(self.status)
        credits = self.card("Credits")
        credits.add(label("Parrot is designed and built by Rahman: the parrot, the dictation engine, the voice "
                          "commands, every screen. © Rahman.", "body", wrap=True))
        credits.add(label("Icons follow the Lucide icon set (ISC). The “Hey Parrot” detector uses openWakeWord feature "
                          "models (Apache-2.0). Built with Qt for Python (LGPL).", "callout", wrap=True))

    def _check(self):
        self.status.busy("Checking…")
        self.app.check_updates(manual=True, on_result=self._result)

    def _result(self, ok: bool, msg: str):
        (self.status.ok if ok else self.status.error)(msg)
