"""What every part of the controller shares: its state, declared and typed in one place, and the small helpers
all of them use (sound cues, the writing style for an app, the history entry, typing safely).

The parts build on this and on one another, in one direction:

    Shared  <-  Answers  <-  Commands  <-  Dictation  <-  Recording  <-  Controller

so a recording can hand over to dictation, dictation to a command, a command to an answer, and never the
other way round.
"""

from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING, Any

from parrot.apps import EMPTY, AppContext
from parrot.backend import platform as _platform
from parrot.backend.ai import COMMAND, POLISH, AIError, AIRouter
from parrot.backend.ai.usage import UsageTracker
from parrot.backend.core import cleanup, lang, styles, workplace
from parrot.backend.core import rules as app_rules
from parrot.backend.core.assistant import AssistantSession
from parrot.backend.platform.base import InsertResult
from parrot.backend.platform.hotkeys import format_combo
from parrot.backend.voice.stt.audio import Recorder, play_cue
from parrot.backend.voice.stt.pipeline import LiveSession

if TYPE_CHECKING:
    from parrot.backend.voice.tts.speaker import Speaker
    from parrot.backend.voice.wakeword import WakeWordListener

log = logging.getLogger(__name__)

INDIC_SCRIPTS = {"hi": "Devanagari", "te": "Telugu", "ta": "Tamil"}


class AssistantAI:
    """Adapter so the ported AssistantSession/classify_command (which call ai.chat(model, system, user, ...))
    run through the router's command chain."""

    def __init__(self, router: AIRouter):
        self.router = router

    def chat(self, model, system, user, max_tokens=700, timeout=30.0, on_text=None):
        return self.router.chat(COMMAND, system, user, max_tokens=max_tokens, timeout=timeout, on_text=on_text)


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


class Shared:
    RECENT_LANG_S = 12 * 3600      # how long a conversation's language is remembered
    RECENT_ANY_S = 10 * 60

    def __init__(self, settings, personas, memory, history, paths, ui: UIBridge, platform=None):
        self.settings = settings
        self.personas = personas
        self.memory = memory
        self.history = history
        self.paths = paths
        self.ui = ui
        self.platform = platform or _platform.get()
        self.usage = UsageTracker(settings, paths.usage)
        self.usage.on_alert = self._budget_alert
        self.router = AIRouter(settings, usage=self.usage)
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
        self.processing_sid: int | None = None
        self.processing_app = ""
        self.follow_up_next = False
        self.caret_at_start: Any = None              # where the text cursor was when the recording began
        self.field_at_start: str | None = None       # "single" one-line box | "multi" | None
        self._spec: dict | None = None               # AI clean-up started early, during the user's pause
        self.wake: WakeWordListener | None = None
        self.online = True
        self._pending_clip: tuple | None = None      # a recording made while offline, typed when back online
        self._recent_lang: dict = {}
        self._speaker: Speaker | None = None
        self.speaking = False
        self.speak_level = 0.0
        self.last_screen = None
        self._screen_consent_hint = False
        self.app_display_name = "Parrot"                # the name the OS shows for this app in its privacy lists
        self._last_segments: list = []
        self._press: tuple | None = None
        self._ignore_up: set = set()
        self._live_clip_saved: str | None = None     # the clipboard before live typing replaced it
        self._shutting_down = False

    def _budget_alert(self, level: str, message: str) -> None:
        self.ui.show("info" if level == "warning" else "error", "AI budget", message, duration=7)
        self.ui.notify("Parrot · AI budget", message)

    def hotkey_combo(self, name: str = "dictate") -> str:
        key = {"dictate": "hotkey", "command": "command_hotkey", "learn": "learn_hotkey",
               "paste_last": "paste_last_hotkey"}[name]
        return self.settings.get(key) or ""

    def persona_for(self, ctx: AppContext):
        personas = self.personas.get("personas") or []
        pinned = self.settings.get("pinned_persona")
        if pinned:
            for p in personas:
                if p.get("id") == pinned and p.get("enabled", True):
                    return p, True
        return styles.match_persona(personas, ctx), False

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

    def _wake_pause(self) -> None:
        if self.wake is not None:
            try:
                self.wake.pause()
            except Exception:
                log.debug("wake word: pause failed", exc_info=True)

    def _wake_resume(self) -> None:
        if self.wake is not None and self.rec is None and not self.speaking:
            try:
                self.wake.resume()
            except Exception:
                log.debug("wake word: resume failed", exc_info=True)

    def _cue(self, name: str, preview: str | None = None) -> None:
        style = preview or self.sound_style()
        if style == "off":
            return
        if not preview:
            try:
                if self.platform.mic_busy_elsewhere():
                    return                       # in a call: stay quiet
            except Exception:
                log.debug("could not tell whether the microphone is in use elsewhere", exc_info=True)
        play_cue(name, style=style)

    def _hotkey_label(self, name: str = "dictate") -> str:
        return format_combo(self.hotkey_combo(name))

    def _live_typing(self) -> bool:
        return (self.hands_free and self.mode == "dictate" and self.settings.get("live_typing", False)
                and workplace.tier(self.target) is None)

    def _stt_hint(self, target: AppContext) -> str | None:
        hint = lang.stt_hint(self.settings)
        if not hint:
            return None
        hint += (". They often mix languages in one sentence, including languages not listed. Write every word in "
                 "the language it was actually spoken in - never translate a word or turn the sentence into one "
                 "language")
        recent = self._recent_language(target)
        if recent:
            hint += (f". This conversation has mostly been in {lang.LANGS[recent][0]}; use that only to decide "
                     f"unclear words")
        roman = [c for c in lang.spoken_languages(self.settings) if c in INDIC_SCRIPTS and self.rules.romanize(c)]
        if roman:
            names = " and ".join(lang.LANGS[c][0] for c in roman)
            scripts = " or ".join(INDIC_SCRIPTS[c] for c in roman)
            hint += f". Write {names} speech in English (Latin) letters, the way people type it in chat, never in {scripts} script"
        return hint

    def _restore(self) -> bool:
        return bool(self.settings.get("restore_clipboard", True))

    def signoff_name(self) -> str:
        name = self.settings.get("signoff_name")
        if name:
            return name
        try:
            return self.platform.user_full_name()
        except Exception:
            return ""

    def _work_safe(self, text: str | None, target: AppContext) -> str | None:
        """Work apps never get profanity or harsh wording. Returns the text to type, or None to hold it back."""
        level = workplace.tier(target)
        if not level or not text:
            return text
        bad = workplace.find_profanity(text)
        harsh = workplace.find_harsh(text) if level == "formal" else []
        if not bad and not harsh:
            return text
        fixed = ""
        try:
            fixed = cleanup.no_dashes(self.router.chat(POLISH, workplace.rewrite_system(level, target.label), text,
                                                      max_tokens=2000, timeout=20).strip())
        except AIError as e:
            log.warning("workplace rewrite failed: %s", e)
        if fixed and not workplace.find_profanity(fixed):
            return fixed
        self.ui.show("error", "Held back: not right for work",
                     f"It had words that don't belong in {target.label}. Say it again in other words?", duration=6)
        self._cue("error")
        return None

    def _insert_problem(self, result: str) -> bool:
        paste = self.platform.paste_hint
        if result == InsertResult.BLOCKED:
            self.ui.show("error", f"Copied. Press {paste} to paste",
                         "This app runs as administrator, so Windows blocks typing into it", duration=5)
            return True
        if result == InsertResult.NO_PERMISSION:
            self.ui.show("error", f"Copied. Press {paste} to paste", "Allow Parrot to type for you in Settings",
                         duration=6)
            self.ui.need_permission("accessibility", "Parrot needs Accessibility access to type into your apps.")
            return True
        if result == InsertResult.UNCONFIRMED:
            self.ui.show("error", f"Press {paste} to paste", "I couldn't confirm the text landed, so it's copied",
                         duration=6)
            return True
        if result == InsertResult.FAILED:
            self.ui.show("error", "Couldn't type into the app", f"The text is copied. Press {paste}", duration=5)
            return True
        return False

    def sound_style(self) -> str:
        style = self.settings.get("sound_style")
        return style if style in ("chirps", "classic", "soft", "off") else "chirps"

    @staticmethod
    def _conversation_key(target: AppContext) -> str:
        return f"{target.key}|{(target.title or '').strip()[:80]}"

    def _recent_language(self, target: AppContext) -> str | None:
        now = time.time()
        code, at = self._recent_lang.get(self._conversation_key(target), (None, 0))
        if code and now - at < self.RECENT_LANG_S:
            return code
        code, at = self._recent_lang.get("*", (None, 0))
        return code if code and now - at < self.RECENT_ANY_S else None
