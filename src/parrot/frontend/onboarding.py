"""First-run guide: welcome → connect AI (paste a key) → languages → shortcut → permissions → try it.

Every step has one clear action, can be finished in seconds, and nothing is a dead end: you can skip optional
steps and come back from Settings.
"""

from __future__ import annotations

import sys

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, QRectF, Qt, QTimer
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLineEdit,
    QPlainTextEdit,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from parrot import config
from parrot.backend import platform as _platform
from parrot.backend.ai.models import catalog
from parrot.backend.core import lang
from parrot.backend.platform.hotkeys import format_combo
from parrot.frontend.pages.general import LanguageChips
from parrot.frontend.provider_panel import KeyPasteBox, ProviderCard
from parrot.frontend.theme import p, qcolor
from parrot.frontend.widgets import Button, KeyCaps, Pill, ShortcutField, StatusLine, label

STEPS = ("welcome", "connect", "languages", "shortcut", "permissions", "try")


class Dots(QWidget):
    def __init__(self, n: int):
        super().__init__()
        self.n, self.i = n, 0
        self.setFixedSize(n * 18, 10)

    def set(self, i):
        self.i = i
        self.update()

    def paintEvent(self, _):
        g = QPainter(self)
        g.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = p()
        x = 0.0
        for k in range(self.n):
            w = 18 if k == self.i else 7
            g.setPen(Qt.PenStyle.NoPen)
            g.setBrush(qcolor(c.accent if k <= self.i else c.border_strong))
            g.drawRoundedRect(QRectF(x, 1.5, w, 7), 3.5, 3.5)
            x += w + 5


def _art(name: str, size: int, dpr: float) -> QPixmap:
    pm = QPixmap(str(config.resource_path(name)))
    pm = pm.scaled(int(size * dpr), int(size * dpr), Qt.AspectRatioMode.KeepAspectRatio,
                   Qt.TransformationMode.SmoothTransformation)
    pm.setDevicePixelRatio(dpr)
    return pm


class Onboarding(QWidget):
    HEIGHT = 640
    def __init__(self, app, on_done=None):
        super().__init__()
        self.app = app
        self.on_done = on_done
        self.settings = app.settings
        self.setObjectName("Root")
        self.setWindowTitle("Welcome to Parrot")
        self.setWindowIcon(QIcon(str(config.resource_path("app_icon.png"))))
        # its own size, or as much of it as the screen has (a small laptop at 150% has under 640 points of
        # height, and a window that cannot be resized would put Continue off the screen)
        room = self.screen().availableGeometry().height() - 60 if self.screen() else self.HEIGHT
        self.setFixedSize(680, max(520, min(self.HEIGHT, room)))
        self.dpr = self.devicePixelRatioF() or 2
        root = QVBoxLayout(self)
        root.setContentsMargins(40, 34, 40, 28)
        root.setSpacing(14)
        self.stack = QStackedWidget()
        root.addWidget(self.stack, 1)
        nav = QHBoxLayout()
        self.dots = Dots(len(STEPS))
        nav.addWidget(self.dots)
        nav.addStretch(1)
        self.back_btn = Button("Back", "ghost", "chevron-left", self.back)
        self.skip_btn = Button("Skip", "ghost", None, self.next)
        self.next_btn = Button("Continue", "primary", None, self.next)
        self.next_btn.setMinimumWidth(130)
        nav.addWidget(self.back_btn)
        nav.addWidget(self.skip_btn)
        nav.addWidget(self.next_btn)
        root.addLayout(nav)
        self.builders = {"welcome": self._welcome, "connect": self._connect, "languages": self._languages,
                         "shortcut": self._shortcut, "permissions": self._permissions, "try": self._try}
        for key in STEPS:
            page = QWidget()
            lay = QVBoxLayout(page)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setSpacing(12)
            self.builders[key](lay)
            if key != "connect":                # the provider list takes all the room that step has
                lay.addStretch(1)
            self.stack.addWidget(page)
        self.idx = 0
        self._go(0)
        self._poll = QTimer(self, interval=1200)
        self._poll.timeout.connect(self._refresh_step)
        self._poll.start()

    # ------------------------------------------------------------------ steps
    def _hero(self, lay, title, sub, art="poses/toward.png", size=96):
        a = label()
        a.setPixmap(_art(art, size, self.dpr))
        lay.addWidget(a, 0, Qt.AlignmentFlag.AlignLeft)
        t = label(title, "display")
        lay.addWidget(t)
        s = label(sub, "body2", wrap=True)
        s.setStyleSheet("font-size: 14px;")
        lay.addWidget(s)
        lay.addSpacing(6)

    def _welcome(self, lay):
        self._hero(lay, "Hi, I'm Parrot.", "Talk, and polished text appears wherever your cursor is, in any app. "
                   "Ask me questions, edit text by voice, fill spreadsheets, open apps. Let's set me up; it takes a "
                   "minute.", "poses/happy.png", 120)
        for icon_name, text in (("mic", "Speak naturally. I remove the ums and fix the punctuation"),
                                ("palette", "I write like you would in each app: email, chat, code…"),
                                ("lock", "Your keys stay on this computer. Your words go only to the AI you choose")):
            row = QHBoxLayout()
            row.setSpacing(12)
            from parrot.frontend import icons
            ic = label()
            ic.setPixmap(icons.pixmap(icon_name, 18, p().accent))
            row.addWidget(ic)
            row.addWidget(label(text, "body"), 1)
            lay.addLayout(row)
        lay.addSpacing(10)
        lay.addWidget(label("What should I call you?", "body"))
        name = QLineEdit(self.settings.get("signoff_name") or "")
        name.setPlaceholderText(_platform.get().user_full_name() or "Your name")
        name.setFixedWidth(260)
        name.editingFinished.connect(lambda: self.settings.set("signoff_name", name.text().strip() or None))
        lay.addWidget(name)
        lay.addWidget(label("For the greeting and under your emails. You can change it later in Settings → General.",
                            "caption", wrap=True))

    def _connect(self, lay):
        self._hero(lay, "Connect your AI", "Paste an API key from any provider. I'll recognize it and check it. "
                   "Don't have one? Pick a provider below and click “Get a key”.", "poses/side.png", 64)
        lay.addWidget(KeyPasteBox(self._detected))
        self.connect_note = label("", "callout", wrap=True)
        self.connect_note.hide()
        lay.addWidget(self.connect_note)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        host = QWidget()
        hl = QVBoxLayout(host)
        hl.setContentsMargins(0, 0, 4, 0)
        hl.setSpacing(8)
        self.cards = {}
        for pid in catalog.ONBOARDING:
            card = ProviderCard(self.app, pid, compact=True)
            card.changed.connect(lambda _p: self._refresh_step())
            self.cards[pid] = card
            hl.addWidget(card)
        hl.addStretch(1)
        scroll.setWidget(host)
        lay.addWidget(scroll, 1)
        self._connect_scroll = scroll

    def _detected(self, pid, key):
        card = self.cards.get(pid)
        if card is None:
            return
        card.expand()
        card.key_edit.setText(key)
        QTimer.singleShot(60, lambda: self._connect_scroll.ensureWidgetVisible(card, 0, 40))

    def _languages(self, lay):
        self._hero(lay, "Which languages do you speak?", "Pick all you dictate in. Mixing them in one sentence is "
                   "fine. I'll keep it exactly as you speak.", "poses/toward.png", 64)
        sel = lang.spoken_languages(self.settings) or ["en"]
        if not self.settings.get("spoken_languages"):
            self.settings.set("spoken_languages", sel)
        lay.addWidget(LanguageChips(sel, lambda s: self.settings.set("spoken_languages", list(s))))

    def _shortcut(self, lay):
        self._hero(lay, "Your dictation shortcut", "Tap it, talk, pause, done. Or hold it while you talk.",
                   "poses/look_back.png", 64)
        self.caps = KeyCaps(self.settings.get("hotkey") or "", size="lg")
        lay.addWidget(self.caps)
        row = QHBoxLayout()
        row.addWidget(label("Prefer another one?", "body2"))
        self.sc_field = ShortcutField(self.settings.get("hotkey") or "")
        self.sc_field.captured.connect(self._set_shortcut)
        row.addWidget(self.sc_field)
        row.addStretch(1)
        lay.addLayout(row)
        self.sc_status = StatusLine()
        lay.addWidget(self.sc_status)
        tip = label(f"Ask or command: {format_combo(self.settings.get('command_hotkey') or '')}  ·  "
                    "or double-click the parrot to talk hands-free.", "callout", wrap=True)
        lay.addWidget(tip)

    def _set_shortcut(self, combo):
        from parrot.frontend.pages.shortcuts import set_shortcut
        old = self.settings.get("hotkey")
        error = set_shortcut(self.app, "hotkey", "dictate", combo)     # the same checks as the Shortcuts page
        if error:
            self.sc_field.set_combo(old)
            self.sc_status.error(error)
            return
        self.caps.set_combo(combo, "lg")
        self.sc_status.ok(f"{format_combo(combo)} is ready.")

    def _permissions(self, lay):
        self._hero(lay, "Two quick permissions", "So I can hear you and type into your apps. "
                   + ("macOS asks once for each." if sys.platform == "darwin"
                      else "Windows asks for the microphone the first time you dictate."), "poses/preen.png", 64)
        self.perm_widgets = {}
        from parrot.backend.platform.base import PERMISSIONS
        from parrot.frontend.pages.privacy import PERM_TITLES
        for name in ("microphone", "accessibility"):
            row = QHBoxLayout()
            row.setSpacing(12)
            col = QVBoxLayout()
            col.setSpacing(1)
            t = label(PERM_TITLES[name])
            t.setStyleSheet("font-weight: 600;")
            col.addWidget(t)
            col.addWidget(label(PERMISSIONS[name], "callout", wrap=True))
            row.addLayout(col, 1)
            pill = Pill("", "neutral")
            btn = Button("Allow", "primary", None, lambda n=name: self.app.request_permission(n))
            row.addWidget(pill)
            row.addWidget(btn)
            lay.addLayout(row)
            self.perm_widgets[name] = (pill, btn)
        if sys.platform == "darwin":
            lay.addWidget(label("After allowing Accessibility, you may need to switch Parrot on in the list that "
                                "opens.", "caption", wrap=True))

    def _try(self, lay):
        self._hero(lay, "Try it!", "Click in the box, press your shortcut and say something like "
                   "“hey, can we move the meeting to three, no wait, four o'clock”.", "poses/happy.png", 72)
        self.try_caps = KeyCaps(self.settings.get("hotkey") or "", size="lg")
        lay.addWidget(self.try_caps)
        self.try_box = QPlainTextEdit()
        self.try_box.setPlaceholderText("Your words will appear here…")
        self.try_box.setMinimumHeight(140)
        lay.addWidget(self.try_box)
        lay.addWidget(label("Tip: click the parrot on your screen any time for quick actions and settings.",
                            "callout", wrap=True))
        lay.addStretch(1)
        made = label("Built with ♥ by Rahman", "callout")
        made.setAlignment(Qt.AlignmentFlag.AlignRight)
        lay.addWidget(made)

    # ------------------------------------------------------------------ flow
    def _refresh_step(self):
        key = STEPS[self.idx]
        if key == "connect":
            router = self.app.controller.router
            ok = router.can("stt")
            connected = [catalog.SPECS[pid].name for pid in router.configured() if pid in catalog.SPECS]
            self.next_btn.setEnabled(ok)
            self.next_btn.setText("Continue" if ok else "Connect a provider to continue")
            # connected, but nothing that hears: say what is missing, never leave a disabled button unexplained
            lacking = bool(connected) and not ok
            if lacking:
                self.connect_note.setText(
                    f"{' and '.join(connected)} can write, but cannot turn speech into text. Add one that can "
                    "(Google Gemini, OpenAI, Grok or Groq), or set it up later in Settings.")
            self.connect_note.setVisible(lacking)
        elif key == "permissions":
            perms = _platform.get().permissions()
            for name, (pill, btn) in self.perm_widgets.items():
                st = perms.get(name, "unknown")
                pill.setText({"granted": "Allowed", "denied": "Not allowed", "not_needed": "Not needed"}.get(st, "Ask when needed"))
                pill.set_tone("accent" if st in ("granted", "not_needed") else "warn" if st == "denied" else "neutral")
                btn.setVisible(st == "denied")
        else:
            self.next_btn.setEnabled(True)
            self.next_btn.setText("Start using Parrot" if key == "try" else "Continue")

    def _go(self, i):
        self.idx = max(0, min(len(STEPS) - 1, i))
        page = self.stack.widget(self.idx)
        self.stack.setCurrentIndex(self.idx)
        eff = QGraphicsOpacityEffect(page)
        page.setGraphicsEffect(eff)
        a = QPropertyAnimation(eff, b"opacity", page)
        a.setDuration(200)
        a.setStartValue(0.0)
        a.setEndValue(1.0)
        a.setEasingCurve(QEasingCurve.Type.OutCubic)
        a.finished.connect(lambda: page.setGraphicsEffect(None))
        a.start()
        self._anim = a
        self.dots.set(self.idx)
        key = STEPS[self.idx]
        self.back_btn.setVisible(self.idx > 0)
        self.skip_btn.setVisible(key in ("connect", "languages", "shortcut", "permissions"))
        self.skip_btn.setText("Set up later" if key == "connect" else "Skip")
        if key == "try":
            self.try_caps.set_combo(self.settings.get("hotkey") or "", "lg")
            QTimer.singleShot(100, self.try_box.setFocus)
        self._refresh_step()

    def next(self):
        if self.idx >= len(STEPS) - 1:
            self.finish()
            return
        self._go(self.idx + 1)

    def back(self):
        self._go(self.idx - 1)

    def finish(self):
        self.settings.update({"onboarded": True, "first_run_done": True})
        self.app.apply_settings()
        self.close()

    def closeEvent(self, event):
        """Finished, or closed with the window's own button: either way stop polling and tell the app."""
        self._poll.stop()
        super().closeEvent(event)
        if self.on_done:
            self.on_done()

    def present(self):
        self._poll.start()
        self.show()
        self.raise_()
        self.activateWindow()

