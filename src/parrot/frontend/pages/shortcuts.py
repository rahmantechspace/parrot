"""Shortcuts: click a field, press the keys. Conflicts are reported right away and the old shortcut kept."""

from __future__ import annotations

from parrot.backend.platform.hotkeys import HotkeyError, check_user_shortcut, format_combo
from parrot.frontend.pages.base import Page
from parrot.frontend.widgets import SettingRow, ShortcutField, StatusLine

ROWS = [
    ("hotkey", "dictate", "Dictate", "Tap to start, speak, pause to finish. Hold for push-to-talk."),
    ("command_hotkey", "command", "Ask or command", "Edit your selection, write a reply, ask a question, open an app."),
    ("learn_hotkey", "learn", "Learn a correction", "Select your corrected text, then press it: Parrot learns the fix."),
    ("paste_last_hotkey", "paste_last", "Paste last dictation", "Types your last dictation again."),
]


class ShortcutsPage(Page):
    title = "Shortcuts"
    subtitle = ("Parrot never watches your keyboard. The system only tells it about these exact combinations. "
                "Click a shortcut, then press the keys you want.")
    icon = "keyboard"

    def build(self):
        c = self.card()
        self.fields = {}
        for key, name, title, desc in ROWS:
            f = ShortcutField(self.settings.get(key) or "")
            f.captured.connect(lambda combo, k=key, n=name: self._set(k, n, combo))
            self.fields[key] = f
            c.add(SettingRow(title, desc, f))
        self.status = StatusLine()
        c.add(self.status)

    def _set(self, key: str, name: str, combo: str):
        old = self.settings.get(key)
        try:
            check_user_shortcut(combo)
        except HotkeyError as e:
            self.fields[key].set_combo(old)
            self.status.error(str(e))
            return
        clash = next((k for k, *_ in ROWS if k != key and self.settings.get(k) == combo), None)
        if clash:
            self.fields[key].set_combo(old)
            self.status.error(f"{format_combo(combo)} is already used for another Parrot action.")
            return
        self.settings.set(key, combo)
        errors = self.app.apply_settings()
        if errors.get(name):
            self.settings.set(key, old)
            self.app.apply_settings()
            self.fields[key].set_combo(old)
            self.status.error(errors[name])
            return
        self.status.ok(f"{format_combo(combo)} is ready.")
        self.app.refresh_ui()
