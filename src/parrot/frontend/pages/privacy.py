"""Privacy & permissions: what Parrot may access, live permission status with one-click fixes, data controls."""

from __future__ import annotations

import sys

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QVBoxLayout

from parrot.backend import platform as _platform
from parrot.backend.platform.base import PERMISSIONS
from parrot.backend.storage.history import KEEP_CHOICES
from parrot.frontend import widgets
from parrot.frontend.pages.base import Page
from parrot.frontend.widgets import Button, Pill, SettingRow, Toggle, label

PERM_TITLES = {"microphone": "Microphone", "accessibility": "Accessibility (type for you)",
               "screen": "Screen recording", "automation": "Automation (Excel, Mail…)"}


class PrivacyPage(Page):
    title = "Privacy & permissions"
    subtitle = ("Your data stays on this computer. Audio, text or a screenshot goes only to the AI provider you "
                "connected, and only for the request you made.")
    icon = "shield"

    def build(self):
        s = self.settings
        self.plat = _platform.get()
        perms = self.card("Permissions")
        self.perm_rows = {}
        for name, why in PERMISSIONS.items():
            row = QHBoxLayout()
            row.setSpacing(12)
            col = QVBoxLayout()
            col.setSpacing(1)
            t = label(PERM_TITLES[name])
            t.setStyleSheet("font-weight: 600;")
            col.addWidget(t)
            col.addWidget(label(why, "callout", wrap=True))
            row.addLayout(col, 1)
            pill = Pill("", "neutral")
            btn = Button("Allow", "secondary", None, lambda n=name: self._fix(n))
            row.addWidget(pill)
            row.addWidget(btn)
            perms.add(row)
            self.perm_rows[name] = (pill, btn)
        access = self.card("What Parrot may do")
        access.add(SettingRow("Look at my screen when I ask about it", "Only the window you're in, only for that "
                              "question, never saved.", self.track(Toggle(bool(s.get("screen_context")),
                                                                          lambda on: self._screen(on)),
                                                                   "screen_context")))
        access.add(SettingRow("Read the conversation I'm replying to", "When you ask Parrot to write a reply in a "
                              "chat or email, it reads the visible conversation so the reply fits.",
                              self.setting_toggle("context_replies", True)))
        access.add(SettingRow("Learn from my corrections", "After Parrot types, it re-reads only its own text a "
                              "little later and learns words you fixed.",
                              self.setting_toggle("auto_learn", True)))
        access.add(SettingRow("Put my clipboard back", "Parrot pastes through the clipboard, then restores what "
                              "you had copied.", self.setting_toggle("restore_clipboard", True)))
        data = self.card("Your data")
        keep = QComboBox()
        for days, text in KEEP_CHOICES.items():
            keep.addItem(text, days)
        keep.setCurrentIndex(max(0, keep.findData(int(s.get("history_keep_days", 90) or 0))))
        keep.currentIndexChanged.connect(lambda _i: self._keep_history(keep.currentData()))
        data.add(SettingRow("Keep history for", "What Parrot typed and answered, as text on this computer. Your "
                            "voice is never saved. Older entries are deleted by themselves.", keep))
        row = QHBoxLayout()
        row.addWidget(Button("Show data folder", "secondary", "external",
                             lambda: self.plat.reveal_file(self.app.paths.settings)))
        row.addWidget(Button("Clear history", "danger", "trash", self._clear_history))
        row.addStretch(1)
        data.add(row)
        self._asked: set = set()
        self._ticking = False
        self.refresh()
        self._timer = QTimer(self, interval=2500)
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    def _tick(self):
        """Has a permission changed in System Settings meanwhile? Only worth asking while the page is on screen."""
        if not self.isVisible():
            return
        self._ticking = True
        try:
            self.refresh()
        finally:
            self._ticking = False

    def _screen(self, on):
        self.settings.set("screen_context", on)
        if on and self.plat.permissions().get("screen") == "denied":
            self._asked.add("screen")
            self.plat.request_permission("screen")

    def _fix(self, name):
        self._asked.add(name)
        self.app.request_permission(name)

    def _keep_history(self, days: int):
        self.settings.set("history_keep_days", int(days))
        self.app.history.prune(int(days))
        self.app.refresh_ui()

    def _clear_history(self):
        if widgets.confirm(self, "Clear history", "Delete all of Parrot's history? This can't be undone."):
            self.app.history.clear()
            self.app.refresh_ui()

    def refresh(self):
        if not self.isVisible() and hasattr(self, "_seen"):
            return
        self._seen = True
        if not self._ticking:                    # the timer only watches permissions; switches follow real changes
            self.sync_toggles()
        perms = self.plat.permissions()
        for name, (pill, btn) in self.perm_rows.items():
            st = perms.get(name, "unknown")
            text = {"granted": "Allowed", "denied": "Not allowed", "not_needed": "Not needed",
                    "unknown": "Ask when needed"}.get(st, st)
            if st == "denied" and name == "screen" and name in self._asked and sys.platform == "darwin":
                text = "Turned it on? Restart Parrot"       # macOS applies this one when the app reopens
            pill.setText(text)
            pill.set_tone({"granted": "accent", "denied": "warn"}.get(st, "neutral"))
            btn.setVisible(st == "denied")
