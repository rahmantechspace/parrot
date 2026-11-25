"""Home: status, how to use Parrot, what's left to set up, your stats and recent activity."""

from __future__ import annotations

import time

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QVBoxLayout, QWidget

from parrot import config
from parrot.backend import platform as _platform
from parrot.backend.platform.hotkeys import format_combo
from parrot.frontend import icons, theme
from parrot.frontend.pages.base import Page
from parrot.frontend.theme import p
from parrot.frontend.widgets import Button, Card, KeyCaps, Pill, clear_layout, label


def _fmt_minutes(seconds: float) -> str:
    m = seconds / 60
    return f"{m:.0f} min" if m < 90 else f"{m / 60:.1f} h"


class Stat(Card):
    def __init__(self, icon_name: str, value: str, caption: str):
        super().__init__(padding=16, spacing=6)
        ic = label()
        ic.setPixmap(icons.pixmap(icon_name, 18, p().accent))
        self.add(ic)
        self.value = label(value, "title")
        self.add(self.value)
        self.add(label(caption, "callout"))


class HomePage(Page):
    title = ""
    icon = "home"

    def build(self):
        c = p()
        # hero
        hero = QHBoxLayout()
        hero.setSpacing(18)
        art = label()
        pm = QPixmap(str(config.resource_path("poses/toward.png")))
        dpr = self.devicePixelRatioF() or 2
        pm = pm.scaled(int(88 * dpr), int(88 * dpr), Qt.AspectRatioMode.KeepAspectRatio,
                       Qt.TransformationMode.SmoothTransformation)
        pm.setDevicePixelRatio(dpr)
        art.setPixmap(pm)
        hero.addWidget(art)
        col = QVBoxLayout()
        col.setSpacing(6)
        self.greeting = label("", "display")
        col.addWidget(self.greeting)
        self.status_row = QHBoxLayout()
        self.status_row.setSpacing(8)
        self.status_pill = Pill("", "accent")
        self.status_row.addWidget(self.status_pill)
        self.status_text = label("", "body2")
        self.status_row.addWidget(self.status_text)
        self.status_row.addStretch(1)
        col.addLayout(self.status_row)
        hero.addLayout(col, 1)
        self.content.addLayout(hero)
        # setup checklist
        self.todo = Card(spacing=10)
        self.todo.setObjectName("Card")
        self.content.addWidget(self.todo)
        # how to use
        how = self.card("How to use Parrot")
        grid = QGridLayout()
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(12)
        self._how_rows = []
        rows = [
            ("hotkey", "Dictate anywhere", "Tap, speak, pause, and text appears where your cursor is. Hold it for push-to-talk."),
            ("command_hotkey", "Ask or command", "“Make this formal”, “reply saying I'll be late”, “what does this mean?”"),
            (None, "Hands-free", "Double-click the parrot and just talk. Or turn on “Hey Parrot” in Voice."),
            (None, "Click the parrot", "Quick actions on your selection, styles and switches."),
        ]
        for i, (key, title, desc) in enumerate(rows):
            t = QVBoxLayout()
            t.setSpacing(2)
            tl = label(title)
            tl.setStyleSheet("font-weight: 600;")
            t.addWidget(tl)
            t.addWidget(label(desc, "callout", wrap=True))
            grid.addLayout(t, i, 1)
            if key:
                caps = KeyCaps(self.settings.get(key) or "")
                self._how_rows.append((key, caps))
                grid.addWidget(caps, i, 0, Qt.AlignmentFlag.AlignTop)
            else:
                ic = label()
                ic.setPixmap(icons.pixmap("mic" if i == 2 else "feather", 18, c.text2))
                grid.addWidget(ic, i, 0, Qt.AlignmentFlag.AlignTop)
        grid.setColumnStretch(1, 1)
        how.add(grid)
        # stats
        stats = QHBoxLayout()
        stats.setSpacing(12)
        self.s_words = Stat("feather", "0", "words dictated")
        self.s_saved = Stat("zap", "0 min", "time saved vs typing")
        self.s_wpm = Stat("chart", "0", "words per minute")
        self.s_cmds = Stat("sparkles", "0", "commands & answers")
        for s in (self.s_words, self.s_saved, self.s_wpm, self.s_cmds):
            stats.addWidget(s, 1)
        self.content.addLayout(stats)
        # recent
        self.recent = self.card("Recent")
        self.recent_list = QVBoxLayout()
        self.recent_list.setSpacing(8)
        self.recent.add(self.recent_list)
        self.refresh()

    def refresh(self):
        c = p()
        hour = time.localtime().tm_hour
        part = "morning" if hour < 12 else "afternoon" if hour < 18 else "evening"
        name = (self.ctrl.signoff_name() or "").split(" ")[0]
        self.greeting.setText(f"Good {part}{', ' + name if name else ''}")
        enabled = self.ctrl.enabled
        router = self.ctrl.router
        if not router.can("stt"):
            self.status_pill.setText("Setup needed")
            self.status_pill.set_tone("warn")
            self.status_text.setText("Connect an AI provider to start dictating.")
        elif not enabled:
            self.status_pill.setText("Paused")
            self.status_pill.set_tone("neutral")
            self.status_text.setText("Dictation is paused.")
        else:
            self.status_pill.setText("Ready")
            self.status_pill.set_tone("accent")
            self.status_text.setText(f"Press {format_combo(self.settings.get('hotkey') or '')} anywhere and speak.")
        for key, caps in self._how_rows:
            caps.set_combo(self.settings.get(key) or "")
        self._refresh_todo()
        st = self.settings.get("stats") or {}
        words = int(st.get("words", 0))
        secs = float(st.get("seconds_spoken", 0.0))
        self.s_words.value.setText(f"{words:,}")
        saved = max(0.0, words / 40 * 60 - secs)       # typing ~40 wpm
        self.s_saved.value.setText(_fmt_minutes(saved))
        self.s_wpm.value.setText(f"{(words / (secs / 60)):.0f}" if secs > 30 else "0")
        self.s_cmds.value.setText(str(st.get("commands", 0)))
        clear_layout(self.recent_list)
        items = (self.app.history.get("items") or [])[:4]
        if not items:
            self.recent_list.addWidget(label("Nothing yet. Your dictations will show up here.", "callout"))
        for it in items:
            row = QWidget()
            lay = QHBoxLayout(row)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setSpacing(10)
            ic = label()
            ic.setPixmap(icons.pixmap({"dictate": "mic", "command": "sparkles", "answer": "message",
                                       "action": "zap", "transcript": "file-audio"}.get(it.get("mode"), "mic"), 15,
                                      c.text3))
            lay.addWidget(ic)
            t = label((it.get("text") or "").replace("\n", " ")[:110])
            lay.addWidget(t, 1)
            meta = label(f"{it.get('app') or ''} · {time.strftime('%H:%M', time.localtime(it.get('ts', 0)))}",
                         "caption")
            lay.addWidget(meta)
            self.recent_list.addWidget(row)

    def _refresh_todo(self):
        lay = self.todo.lay
        clear_layout(lay)
        todos = []
        if not self.ctrl.router.can("stt"):
            todos.append(("key", "Connect an AI provider", "Paste an API key. It takes 30 seconds.", "Connect",
                          lambda: self.app.open_main("providers")))
        perms = _platform.get().permissions()
        if perms.get("accessibility") == "denied":
            todos.append(("keyboard", "Allow Parrot to type for you", "macOS asks for Accessibility access once.",
                          "Allow", lambda: self.app.request_permission("accessibility")))
        if perms.get("microphone") == "denied":
            todos.append(("mic", "Allow the microphone", "So Parrot can hear you.", "Allow",
                          lambda: self.app.request_permission("microphone")))
        self.todo.setVisible(bool(todos))
        if not todos:
            return
        lay.addWidget(label("Finish setting up", "headline"))
        for icon_name, title, desc, btn, fn in todos:
            row = QHBoxLayout()
            row.setSpacing(12)
            ic = label()
            ic.setPixmap(icons.pixmap(icon_name, 18, p().warn))
            row.addWidget(ic)
            col = QVBoxLayout()
            col.setSpacing(1)
            tl = label(title)
            tl.setStyleSheet("font-weight: 600;")
            col.addWidget(tl)
            col.addWidget(label(desc, "callout"))
            row.addLayout(col, 1)
            row.addWidget(Button(btn, "primary", None, fn))
            lay.addLayout(row)


_ = theme
