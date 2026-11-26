"""The controller: the one object behind the interface. It owns the state (settings, the AI router, the
recorder, the platform, the current recording) and is put together from four parts, one per job:

    session.py     Recording   a recording starts, is watched and ends (shortcuts, hands-free, "Hey Parrot")
    dictation.py   Dictation   the audio becomes a transcript, is routed, cleaned up and typed
    commands.py    Commands    instructions: rewrite, launch, spreadsheets, voice keys, quick actions, files
    answers.py     Answers     questions: the answer card, follow-ups, read-aloud

This file keeps what they share: construction, start and shutdown, shortcut registration, the wake word
switch, the writing style for an app, and the history entry.

Threading: shortcut and wake-word callbacks are handed to one ordered worker; each finished recording is
processed on its own thread under `job_lock`. The UI is only touched through `self.ui` (a thread-safe bridge
the app provides), so nothing here ever blocks the interface.
"""

from __future__ import annotations

import logging
import threading
from concurrent.futures import ThreadPoolExecutor

from parrot.apps import EMPTY, AppContext
from parrot.backend import platform as _platform
from parrot.backend.ai import AIRouter
from parrot.backend.ai.usage import UsageTracker
from parrot.backend.core import rules as app_rules
from parrot.backend.core import styles
from parrot.backend.core.answers import Answers, AssistantAI
from parrot.backend.core.assistant import AssistantSession
from parrot.backend.core.commands import Commands
from parrot.backend.core.dictation import Dictation
from parrot.backend.core.session import Recording
from parrot.backend.voice.stt.audio import Recorder
from parrot.backend.voice.stt.pipeline import LiveSession

log = logging.getLogger(__name__)


class UIBridge:
    """What the controller needs from the UI. The app implements it thread-safely (Qt signals)."""

    def show(self, state: str, title: str, sub: str = "", duration: float | None = None) -> None: ...
    def hide(self) -> None: ...
    def live(self, text: str) -> None: ...
    def answer_thinking(self, question: str, app_label: str, preview: str = "") -> None: ...
    def answer_writing(self, text: str) -> None: ...
    def answer(self, text: str, kind: str = "answer") -> None: ...
    def answer_progress(self, text: str) -> None: ...
    def answer_error(self, message: str) -> None: ...
    def history_changed(self) -> None: ...
    def notify(self, title: str, message: str) -> None: ...
    def need_permission(self, name: str, why: str) -> None: ...
    def celebrate(self, kind: str) -> None: ...


class Controller(Recording, Dictation, Commands, Answers):
    """See the module docstring. One instance per running Parrot, created by `app.py`."""

    def __init__(self, settings, personas, memory, history, paths, ui: UIBridge, platform=None):
        self.settings = settings
        self.personas = personas
        self.memory = memory
        self.history = history
        self.paths = paths
        self.ui = ui
        self.platform = platform or _platform.get()
        self.usage = UsageTracker(settings, paths.usage)
        self.usage.on_alert = lambda level, msg: (self.ui.show("info" if level == "warning" else "error",
                                                               "AI budget", msg, duration=7),
                                                  self.ui.notify("Parrot · AI budget", msg))
        self.router = AIRouter(settings, usage=self.usage)
        self.router.on_fallback = self._provider_stepped_in
        self._fallback_told: dict = {}
        self.rules = app_rules.AppRules(paths.rules)
        self.assistant = AssistantSession(ai=AssistantAI(self.router), model="auto")
        self.recorder = Recorder(settings.get("mic_device"))
        self.hotkeys = self.platform.hotkeys()
        self.hotkey_errors: dict = {}
        self._events = ThreadPoolExecutor(max_workers=1, thread_name_prefix="events")
        self._state_lock = threading.RLock()
        self.rec: dict | None = None
        self.job_lock = threading.Lock()
        self.session = 0
        self.target: AppContext = EMPTY
        self.mode = "dictate"
        self.enabled = True
        self.started_at = 0.0
        self.live_session: LiveSession | None = None
        self.hands_free = False
        self.processing_sid = None
        self.processing_app = ""
        self.follow_up_next = False
        self.caret_at_start = None
        self.field_at_start: str | None = None       # "single" one-line box | "multi" | None
        self._spec: dict | None = None               # AI clean-up started early, during the user's pause
        self.wake = None
        self.online = True
        self._pending_clip = None
        self._recent_lang: dict = {}
        self._speaker = None
        self.speaking = False
        self.speak_level = 0.0
        self.last_screen = None
        self._screen_consent_hint = False
        self.app_display_name = "Parrot"                # the name the OS shows for this app in its privacy lists
        self._last_segments: list = []
        self._press: tuple | None = None
        self._ignore_up: set = set()
        self._live_clip_saved = None
        self._shutting_down = False

    # ================================================================== lifecycle
    def start(self) -> None:
        self.platform.start()
        self.hotkeys.start(self._on_key_down, self._on_key_up)
        self.register_hotkeys()
        self.apply_wake_word()

    def shutdown(self) -> None:
        self._shutting_down = True
        for fn in (self.hotkeys.stop, self.usage.flush, self.recorder.stop, self.platform.stop):
            try:
                fn()
            except Exception:
                log.debug("shutdown: a part did not stop cleanly", exc_info=True)
        if self._speaker is not None:
            try:
                self._speaker.close()
            except Exception:
                log.debug("shutdown: closing the voice failed", exc_info=True)
        if self.wake is not None:
            try:
                self.wake.stop()
            except Exception:
                log.debug("shutdown: stopping the wake word failed", exc_info=True)

    def microphones(self) -> list:
        """The microphones the user can choose from, as (device number, name)."""
        from parrot.backend.voice.stt.audio import list_input_devices
        return list_input_devices()

    def hotkey_combo(self, name: str = "dictate") -> str:
        key = {"dictate": "hotkey", "command": "command_hotkey", "learn": "learn_hotkey",
               "paste_last": "paste_last_hotkey"}[name]
        return self.settings.get(key) or ""

    def register_hotkeys(self) -> dict:
        errors = {}
        for name in ("dictate", "command", "learn", "paste_last"):
            combo = self.hotkey_combo(name)
            if not combo:
                self.hotkeys.unregister(name)
                continue
            err = self.hotkeys.register(name, combo)
            if err:
                errors[name] = err
                log.warning("hotkey %s (%s) not registered: %s", name, combo, err)
        self.hotkey_errors = errors
        log.info("shortcuts: %s", ", ".join(
            f"{n}={self.hotkey_combo(n) or '(none)'}{' FAILED' if n in errors else ''}"
            for n in ("dictate", "command", "learn", "paste_last")))
        return errors

    def apply_settings(self) -> dict:
        self.recorder.device = self.settings.get("mic_device")
        self.router.reload()
        self.apply_wake_word()
        try:
            self.platform.set_autostart(bool(self.settings.get("start_at_login")))
        except Exception:
            log.exception("autostart change failed")
        return self.register_hotkeys()

    def set_enabled(self, enabled: bool) -> None:
        self.enabled = enabled
        if not enabled:
            self.cancel_recording("paused")
        self.apply_wake_word()

    # ================================================================== "Hey Parrot"
    def apply_wake_word(self) -> None:
        want = bool(self.settings.get("wake_word", False)) and self.enabled and bool(self.settings.get("onboarded"))
        try:
            if not want:
                if self.wake is not None:
                    self.wake.stop()
                    self.wake = None
                return
            from parrot.backend.voice import wakeword
            ok, why = wakeword.available()
            if not ok:
                log.info("wake word unavailable: %s", why)
                return
            sens = float(self.settings.get("wake_sensitivity", 0.5) or 0.5)
            if self.wake is None:
                self.wake = wakeword.WakeWordListener(self._on_wake, device=self.settings.get("mic_device"),
                                                      sensitivity=sens)
                self.wake.start()
            else:
                self.wake.set_sensitivity(sens)
        except Exception:
            log.exception("wake word failed to start")

    # ================================================================== writing style
    def persona_for(self, ctx: AppContext):
        personas = self.personas.get("personas") or []
        pinned = self.settings.get("pinned_persona")
        if pinned:
            for p in personas:
                if p.get("id") == pinned and p.get("enabled", True):
                    return p, True
        return styles.match_persona(personas, ctx), False

    # ================================================================== history
    def _record(self, mode, app, persona, raw, text, spoken_s, words, before=None, stt_ms=0, polish_ms=0,
                total_ms=0, via=None) -> None:
        item = {"mode": mode, "app": app,
                "proc": self.processing_app or "", "persona": persona["name"] if persona else None, "raw": raw,
                "text": text, "seconds": round(spoken_s, 1), "stt_ms": stt_ms, "polish_ms": polish_ms,
                "total_ms": total_ms, "via": via}
        if before:
            item["before"] = before[:4000]
        self.history.add(item)
        with self.settings.lock:
            stats = self.settings.data.setdefault("stats", {})
            if mode == "dictate":
                stats["words"] = stats.get("words", 0) + words
                stats["dictations"] = stats.get("dictations", 0) + 1
                stats["seconds_spoken"] = stats.get("seconds_spoken", 0) + spoken_s
            elif mode == "command":
                stats["commands"] = stats.get("commands", 0) + 1
            self.settings.save()
        self.ui.history_changed()
