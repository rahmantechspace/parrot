"""The OS integration interface and a do-nothing implementation (tests, unsupported systems).

Coordinates: every position returned (caret, windows) is in Qt *logical* screen coordinates, i.e. what
``QWidget.move()`` expects, on every system and monitor scale.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass

from parrot.apps import EMPTY, AppContext


class InsertResult:
    OK = "ok"
    BLOCKED = "blocked"              # Windows: admin app - text left on the clipboard
    FAILED = "failed"
    UNCONFIRMED = "unconfirmed"      # caret didn't move after paste - text left on the clipboard
    NO_PERMISSION = "no_permission"  # macOS: Accessibility not granted - text left on the clipboard


@dataclass
class CaretInfo:
    x: int
    y: int
    w: int
    h: int
    source: str          # "win32" | "uia-caret" | "ax" | "focus" | "mouse" ...
    exact: bool          # the real caret (True), or just the focused control / mouse (False)


@dataclass(frozen=True)
class SystemVoice:
    id: str              # what synthesize() takes
    name: str
    language: str        # lang code ("en", "hi", ...) or "" if unknown
    quality: int = 0     # higher = better (for automatic choice)


SELECT_BACK_MAX = 1500      # longer than this is not selected key by key: too slow, too easy to disturb


def squash(text: str | None) -> str:
    """Text with every run of whitespace as one space: how two copies of "the same text" are compared."""
    return " ".join((text or "").split())


# Logical key actions used by voice commands; each backend maps them to its own shortcuts.
KEY_ACTIONS = ("enter", "shift_enter", "undo", "redo", "select_all", "copy", "paste", "cut", "delete_word",
               "tab", "escape", "doc_end", "doc_start", "delete")

# Permissions a backend may need. Status: "granted" | "denied" | "unknown" | "not_needed"
PERMISSIONS = {
    "microphone": "Hear you when you dictate",
    "accessibility": "Type text into your apps, read your selection and find the text cursor",
    "screen": "See the window you're in when you ask about your screen (optional)",
    "automation": "Work with Excel and other apps when you ask (optional)",
}


class Platform:
    """Base class: safe defaults so a partial backend never crashes the app."""

    name = "none"
    paste_hint = "Ctrl+V"

    # ---- lifecycle
    def start(self) -> None:
        pass

    def stop(self) -> None:
        pass

    # ---- shortcuts
    def hotkeys(self) -> HotkeyBackend:
        return NullHotkeys()

    # ---- context
    def foreground(self) -> AppContext:
        return EMPTY

    def is_own_app(self, ctx: AppContext) -> bool:
        import os
        return bool(ctx.pid) and ctx.pid == os.getpid()

    def is_fullscreen(self, ctx: AppContext) -> bool:
        return False

    def caret_position(self, timeout: float = 0.15) -> CaretInfo | None:
        return None

    def user_full_name(self) -> str:
        return ""

    # ---- text in/out
    def insert_text(self, text: str, restore: bool = True, verify: bool = True,
                    ctx: AppContext | None = None) -> str:
        return InsertResult.FAILED

    def get_selected_text(self) -> str:
        return ""

    def extend_selection(self, chars: int) -> bool:
        """Hold Shift and press Left `chars` times (negative: Right, which gives characters back)."""
        return False

    def collapse_selection(self) -> bool:
        """Drop the selection and leave the cursor at its right-hand end."""
        return False

    def select_last_insert(self, text: str, ctx: AppContext | None = None) -> bool:
        """Select `text`, which Parrot typed a moment ago and which should end at the cursor. True only when
        the app's selection was read back and is that text; otherwise the selection is dropped again.

        The text is selected backwards from the cursor and then checked. Apps count a paragraph break or an
        emoji as one step or two, so the first try may be a few characters off: it is adjusted and re-read."""
        want = squash(text)
        if not want or len(text) > SELECT_BACK_MAX or (ctx is not None and "terminal" in ctx.categories):
            return False
        if not self.extend_selection(len(text)):
            return False
        got = ""
        for attempt in range(3):
            time.sleep(0.15)
            got = squash(self.get_selected_text())
            if got == want:
                return True
            if attempt == 2 or not got:
                break
            if got.endswith(want):
                self.extend_selection(len(want) - len(got))          # took too much: give some back
            elif want.endswith(got):
                self.extend_selection(len(want) - len(got))          # not all of it yet
            else:
                break
        if got:
            self.collapse_selection()
        return False

    def get_clipboard(self) -> str | None:
        return None

    def set_clipboard(self, text: str, html: str | None = None) -> bool:
        return False

    def send_key_action(self, action: str) -> bool:
        return False

    def type_text(self, text: str) -> bool:
        return False

    def wait_for_hands_off(self, timeout: float = 3.0) -> bool:
        return True

    def paste_plain(self, text: str) -> bool:
        """Paste a chunk without saving/restoring the clipboard (mentions paste several chunks in a row)."""
        return False

    def focused_text(self, ctx: AppContext | None = None) -> str | None:
        """The whole text of the focused text field (for learning from the user's edits), or None."""
        return None

    def context_text(self, ctx: AppContext, max_chars: int = 6000) -> str:
        """Visible text of the window in front (the email/chat being answered), best effort, or ""."""
        return ""

    # ---- launching
    def open_url(self, url: str) -> bool:
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        return bool(QDesktopServices.openUrl(QUrl(url)))

    def open_url_in(self, app: str, url: str) -> bool:
        """Open a link with the app the user named ("open Outlook and email ..."). False: not possible here,
        and the caller opens it the usual way."""
        return False

    def open_file(self, path) -> bool:
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        return bool(QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))))

    def open_app(self, name: str) -> bool:
        """Open an installed app by (spoken) name. False if no app by that name was found."""
        return False

    # ---- integrations
    def capture_window(self, ctx: AppContext, max_side: int = 1600):
        return None

    def mention_picker(self, ctx: AppContext):
        return None

    def excel(self):
        return None

    # ---- voice
    def system_voices(self) -> list[SystemVoice]:
        return []

    def synthesize(self, text: str, voice_id: str | None = None, rate: float = 1.0):
        """Offline voice: (int16 numpy mono pcm, sample rate). Raises on failure."""
        raise RuntimeError("no offline voice on this system")

    def mic_busy_elsewhere(self) -> bool:
        return False

    # ---- system
    def set_autostart(self, enabled: bool) -> None:
        pass

    def permissions(self) -> dict:
        return {k: "not_needed" for k in PERMISSIONS}

    def request_permission(self, name: str) -> None:
        pass

    def open_permission_settings(self, name: str) -> None:
        pass

    def mouse_down_anywhere(self) -> bool:
        """Is a mouse button pressed anywhere on screen (also in other apps)? Used to close popovers."""
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QGuiApplication
        return QGuiApplication.mouseButtons() != Qt.MouseButton.NoButton

    def mouse_presses(self) -> int | None:
        """How many times a mouse button has gone down so far, anywhere on screen; None where the system keeps
        no such count. A quick click or a trackpad tap is over in a few milliseconds, between two looks at
        `mouse_down_anywhere`, and the count still shows it."""
        return None

    def make_floating(self, widget, interactive: bool = True, level: str = "floating") -> None:
        """Native tweaks for an always-on-top window that never takes focus."""

    def field_kind(self, ctx=None) -> str | None:
        """Where the cursor is: "single" (a one-line box: address bar, search, form field), "multi" (a document
        or message area), or None when the app doesn't say."""
        return None

    def display_asleep(self) -> bool:
        """Is the screen off / asleep? (Nothing to show anyone.)"""
        return False

    def idle_seconds(self) -> float | None:
        """Seconds since the user last touched the keyboard or mouse (system-wide), or None if unknown."""
        return None

    def set_click_through(self, widget, on: bool) -> None:
        """Let mouse clicks pass through a floating window (to the apps / menu bar below)."""

    def notch(self, screen=None):
        """macOS: the camera notch as a Qt-logical (x, y, w, h), or None."""
        return None

    def reveal_file(self, path) -> None:
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))


class HotkeyBackend:
    """Global shortcuts without a keyboard hook. Callbacks run on a background thread."""

    def start(self, on_down: Callable[[str], None], on_up: Callable[[str], None]) -> None:
        pass

    def stop(self) -> None:
        pass

    def register(self, name: str, combo: str, allow_bare: bool = False) -> str | None:
        """Bind name -> combo. Returns None on success, else a message for the user."""
        return "Global shortcuts aren't supported on this system"

    def unregister(self, name: str) -> None:
        pass


class NullHotkeys(HotkeyBackend):
    pass


class NullPlatform(Platform):
    pass
