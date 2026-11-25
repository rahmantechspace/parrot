"""About: version, updates, logs, credits."""

from __future__ import annotations

import re
import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout

from parrot import __version__, config
from parrot.backend.core import support
from parrot.frontend.pages.base import Page
from parrot.frontend.widgets import Button, StatusLine, label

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
        self.download = Button("Download", "primary", "download", self._download)
        self.download.hide()
        btns.addWidget(self.download)
        btns.addWidget(Button("Check for updates", "secondary", "refresh", self._check))
        if config.HOMEPAGE:                          # a company build reports problems to whoever hands Parrot out
            btns.addWidget(Button("Report a problem", "secondary", "bug", self._report))
        btns.addWidget(Button("Open logs", "ghost", "external",
                              lambda: self.ctrl.platform.reveal_file(config.log_dir() / "parrot.log")))
        btns.addStretch(1)
        c.add(btns)
        self.status = StatusLine()
        c.add(self.status)
        self._download_url = ""
        known = getattr(self.app, "latest_release", None)
        if isinstance(known, tuple) and len(known) == 2 and known[1]:
            self._result(True, f"Parrot {known[0]} is available.", known[1])
        credits = self.card("Credits")
        credits.add(label("Parrot is designed and built by Rahman: the parrot, the dictation engine, the voice "
                          "commands, every screen. © Rahman.", "body", wrap=True))
        credits.add(label("Icons follow the Lucide icon set (ISC). The “Hey Parrot” detector uses openWakeWord feature "
                          "models (Apache-2.0). Built with Qt for Python (LGPL).", "callout", wrap=True))

    def _check(self):
        self.status.busy("Checking…")
        self.app.check_updates(manual=True, on_result=self._result)

    def _result(self, ok: bool, msg: str, url: str = ""):
        (self.status.ok if ok else self.status.error)(msg)
        if ok:                                       # a failed check keeps whatever was known before
            self._download_url = url
            m = re.search(r"\b\d+(?:\.\d+)+\b", msg) if url else None
            self.download.setText(f"Download Parrot {m.group(0)}" if m else "Download update")
            self.download.setVisible(bool(url))

    def _download(self):
        if self._download_url:
            self.ctrl.platform.open_url(self._download_url)

    def _report(self):
        """Open a GitHub issue pre-filled with the version, the system and the end of the log. The user sees the
        whole report in the browser and decides whether to send it; Parrot sends nothing by itself."""
        url = support.issue_url(config.HOMEPAGE, __version__, log_text=support.log_tail(config.log_dir() / "parrot.log"))
        if url and self.ctrl.platform.open_url(url):
            self.status.ok("Your browser opened a report form. Check it over, add what happened, then send it.")
        else:
            self.status.error("Couldn't open the browser. The logs folder is next to the Open logs button.")
