"""Shortcuts: click a field, press the keys. Conflicts are reported right away and the old shortcut kept."""

from __future__ import annotations

from parrot.backend.platform.hotkeys import HotkeyError, check_user_shortcut, format_combo
from parrot.frontend.pages.base import Page
from parrot.frontend.widgets import SettingRow, ShortcutField, StatusLine

ROWS = [
    ("hotkey", "dictate", "Dictate", "Tap to start, speak, pause to finish. Hold for push-to-talk."),
    ("command_hotkey", "command", "Ask or command", "Edit your selection, write a reply, ask a question, open an app."),
    ("learn_hotkey", "learn", "Learn a correction", "Select your corrected text, then press this shortcut. Parrot learns the fix."),
    ("paste_last_hotkey", "paste_last", "Paste last dictation", "Types your last dictation again."),
]


def set_shortcut(app, key: str, name: str, combo: str) -> str | None:
    """Save `combo` as the shortcut for one action and register it. -> None when it is in use now, or why not
    (then nothing has changed). The one way a shortcut is set, here and in the first-run guide."""
    settings = app.settings
    old = settings.get(key)
    try:
        check_user_shortcut(combo)
    except HotkeyError as e:
        return str(e)
    if any(k != key and settings.get(k) == combo for k, *_ in ROWS):
        return f"{format_combo(combo)} is already used for another Parrot action."
    settings.set(key, combo)
    error = app.apply_settings().get(name)
    if error:
        settings.set(key, old)
        app.apply_settings()
        return error
    return None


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
        error = set_shortcut(self.app, key, name, combo)
        if error:
            self.fields[key].set_combo(old)
            self.status.error(error)
            return
        self.status.ok(f"{format_combo(combo)} is ready.")
        self.app.refresh_ui()
