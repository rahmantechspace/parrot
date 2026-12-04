"""One recording, from the shortcut (or "Hey Parrot") to the moment the audio is handed over.

`Recording` is the part of the `Controller` that starts, watches and ends a recording: tap and hold on the
shortcuts, hands-free with its closing pause, the wake word, the cue sounds, the caret the parrot flies to and
the live preview of the words. What is then done with the audio is in `dictation.py`.
"""

from __future__ import annotations

import logging
import threading
import time

from parrot import logs
from parrot.backend.ai import STT
from parrot.backend.core import cleanup, dictionary, lang
from parrot.backend.core.dictation import Dictation
from parrot.backend.integrations import sheets
from parrot.backend.platform.base import InsertResult
from parrot.backend.voice.stt.audio import SAMPLE_RATE, has_speech
from parrot.backend.voice.stt.pipeline import LiveSession

log = logging.getLogger(__name__)

HOLD_THRESHOLD_S = 0.35        # held longer than this = push-to-talk, shorter = tap to toggle
SILENCE_AUTOSTOP_S = 30        # a tapped session with no speech at all ends after this long
MAX_SESSION_S = 10 * 60        # hard cap on any recording
WAKE_GRACE_S = 0.7             # after "Hey Parrot": the phrase's own tail must not count as the user speaking
WAKE_NO_SPEECH_S = 8
WAKE_MIN_VOICED_S = 0.4
SHEET_PAUSE_S = 2.5            # spreadsheets: people stop to think mid-request


class Recording(Dictation):
    """A recording, from the shortcut to the hand-over. Builds on `Dictation`, which takes the finished audio."""

    def _on_wake(self) -> None:
        if not self.enabled or self.rec is not None:
            return
        self._events.submit(lambda: self.begin_recording("dictate", style="toggle", wake=True))

    # ================================================================== shortcuts
    def _on_key_down(self, name: str) -> None:
        log.info("shortcut %s pressed", name)
        self._events.submit(self._guard, self._key_down, name, time.monotonic())

    def _on_key_up(self, name: str) -> None:
        self._events.submit(self._guard, self._key_up, name, time.monotonic())

    def _guard(self, fn, *args) -> None:
        """Run a shortcut handler; a failure must be visible (logged, and told to the user), never silent."""
        try:
            fn(*args)
        except Exception:
            log.exception("shortcut handler %s%r failed", getattr(fn, "__name__", fn), args[:1])
            with self._state_lock:
                self.rec = None
            self._stop_listening()                 # no microphone left open behind a recording that is gone
            try:
                self.ui.show("error", "Something went wrong", "Parrot hit a problem starting. Details are in the log.",
                             duration=5)
            except Exception:
                log.debug("could not show the start-up error", exc_info=True)

    def _key_down(self, name: str, t: float) -> None:
        if name in ("dictate", "command"):
            if not self.enabled:
                self.ui.show("info", "Parrot is paused", "Click the parrot to resume", duration=2)
                return
            with self._state_lock:
                busy = self.rec is not None
            if busy:
                self._ignore_up.add(name)
                self.stop_recording()              # second tap, or finishing hands-free
                return
            self._press = (name, t)
            if self.begin_recording(name, style="pending"):
                sid = self.rec.get("sid") if self.rec else None
                threading.Timer(HOLD_THRESHOLD_S, self._hold_check, args=(name, sid)).start()
        elif name == "escape":
            self.cancel_recording("esc")
        elif name == "learn":
            self.learn_from_selection()
        elif name == "paste_last":
            self.paste_last()

    def _hold_check(self, name: str, sid) -> None:
        """Still held after the threshold: push-to-talk."""
        with self._state_lock:
            rec = self.rec
            if rec and rec.get("sid") == sid and rec.get("style") == "pending" and self._press \
                    and self._press[0] == name:
                rec["style"] = "hold"

    def _key_up(self, name: str, t: float) -> None:
        if name in self._ignore_up:
            self._ignore_up.discard(name)
            return
        press, self._press = self._press, None
        if not press or press[0] != name:
            return
        with self._state_lock:
            rec = self.rec
            style = rec.get("style") if rec else None
            sid = rec.get("sid") if rec else None
        if rec is None:
            return
        if style == "hold" or t - press[1] >= HOLD_THRESHOLD_S:
            self.stop_recording(sid)
        elif style == "pending":
            with self._state_lock:
                if self.rec is rec:
                    rec["style"] = "toggle"
            self._became_hands_free()

    @property
    def listening(self) -> bool:
        return self.rec is not None

    def follow_up_from_card(self, new_session: bool) -> None:
        """The answer card's microphone button: record a follow-up question (or a fresh one)."""
        def run():
            if new_session:
                self.assistant.reset()
            if self.begin_recording("command", style="toggle"):
                self.follow_up_sid = self.session
        self._events.submit(run)

    def begin_recording(self, mode: str, style: str, wake: bool = False) -> bool:
        """style: pending (shortcut; becomes hold/toggle), toggle (hands-free), manual (parrot press-and-hold)."""
        if not self.router.can(STT):
            self.ui.show("error", "Set up an AI provider first", "Open Parrot → AI providers", duration=5)
            self.ui.need_permission("provider", "Parrot needs an AI provider (or offline speech-to-text) to listen.")
            return False
        with self._state_lock:
            if self.rec is not None or not self.enabled:
                return False
            self.rec = {"mode": mode, "style": style, "wake": wake}
        self._wake_pause()
        self._on_start(mode)
        sid = None
        with self._state_lock:
            gone = self.rec is None            # the mic failed to start, or the recording was cancelled meanwhile
            if not gone:
                self.rec["sid"] = self.session
                sid = self.session
        if gone:
            self._stop_listening()
            self._wake_resume()
            return False
        err = self.hotkeys.register("escape", "esc", allow_bare=True)
        if err:
            log.info("Esc not available while listening: %s", err)
        if style == "toggle":
            self._became_hands_free()
        threading.Thread(target=logs.in_session(sid, self._watchdog), args=(sid,), daemon=True, name="watchdog").start()
        return True

    def _stop_listening(self) -> None:
        """Close the microphone and drop the phrases in flight, whatever state the recording was in."""
        try:
            self.recorder.stop()
        except Exception:
            log.debug("stopping the recorder failed", exc_info=True)
        self._abort_live()

    def _became_hands_free(self) -> None:
        self.hands_free = True
        st, t, sub = self._listening_text(self.mode)
        self.ui.show(st, t, sub)

    def _last_voice(self) -> float:
        live = self.live_session
        if live is not None and live.last_voice:
            return live.last_voice
        return self.recorder.last_voice

    def _autostop_pause(self) -> float:
        pause = float(self.settings.get("autostop_pause", 1.5) or 1.5)
        if sheets.is_spreadsheet(self.target):
            pause = max(pause, SHEET_PAUSE_S)
        return pause

    def pause_progress(self) -> float:
        """0..1 while counting down to an automatic stop after the user paused (for the parrot's ring)."""
        rec = self.rec
        if not rec or rec.get("style") != "toggle" or not self.settings.get("autostop", True):
            return 0.0
        last = self._last_voice()
        if last < self.started_at:
            return 0.0
        pause = self._autostop_pause()
        quiet = time.time() - last - 0.35
        return max(0.0, min(1.0, quiet / max(0.1, pause - 0.35)))

    def _watchdog(self, sid) -> None:
        while not self._shutting_down:
            time.sleep(0.1)
            with self._state_lock:
                rec = self.rec
                if not rec or rec.get("sid") != sid:
                    return
                style = rec.get("style")
                wake = rec.get("wake", False)
            now = time.time()
            if now - self.started_at > MAX_SESSION_S:
                self._end_from_watchdog(self.stop_recording, sid)
                return
            if style != "toggle":
                continue
            last = self._last_voice()
            spoke = last >= self.started_at + (WAKE_GRACE_S if wake else 0)
            if wake and spoke and not rec.get("heard"):
                if self._voiced_since_wake():
                    rec["heard"] = True
                else:
                    spoke = False
            if wake and not spoke and now - self.started_at > WAKE_NO_SPEECH_S:
                self._end_from_watchdog(self.cancel_recording, "silence", sid)
                return
            if spoke and self.settings.get("autostop", True) and now - last >= self._autostop_pause():
                log.info("session %s: user paused, finishing", sid)
                self._end_from_watchdog(self.stop_recording, sid)
                return
            if now - max(self.started_at, last) > SILENCE_AUTOSTOP_S:
                if spoke:
                    self._end_from_watchdog(self.stop_recording, sid)
                else:
                    self._end_from_watchdog(self.cancel_recording, "silence", sid)
                return

    def _end_from_watchdog(self, end, *args) -> None:
        """End the recording on the thread the shortcuts run on. Ended from the watchdog's own thread, a key
        pressed at that very moment (a tap to finish, just as the pause ran out) could start a new recording in
        the middle of the old one's ending and lose it."""
        self._events.submit(logs.carry(end), *args)

    def _voiced_since_wake(self) -> bool:
        try:
            samples = self.recorder.snapshot()[int(WAKE_GRACE_S * SAMPLE_RATE):]
            return has_speech(samples, min_voiced_s=WAKE_MIN_VOICED_S)
        except Exception:
            return True

    def stop_recording(self, sid=None) -> None:
        with self._state_lock:
            rec = self.rec
            if rec is None or (sid is not None and rec.get("sid") != sid):
                return
            self.rec = None
        self.hotkeys.unregister("escape")
        self._on_finish(rec["mode"], wake=rec.get("wake", False))
        self._wake_resume()

    def cancel_recording(self, reason: str, sid=None) -> None:
        with self._state_lock:
            if self.rec is None or (sid is not None and self.rec.get("sid") != sid):
                return
            self.rec = None
        log.info("session cancelled (%s)", reason)
        self.hotkeys.unregister("escape")
        self.session += 1
        self.recorder.stop()
        self._abort_live()
        if reason == "esc":
            self.ui.show("info", "Cancelled", duration=1.2)
        elif reason == "silence":
            self.ui.show("info", "Stopped listening", "I didn't hear anything", duration=2.5)
        else:
            self.ui.hide()
        self._wake_resume()

    # desktop-parrot gestures
    def manual_start(self, mode: str = "dictate") -> None:
        self._events.submit(lambda: self.begin_recording(mode, style="manual"))

    def manual_finish(self) -> None:
        self._events.submit(self.stop_recording)

    def start_hands_free(self, mode: str = "dictate") -> None:
        self._events.submit(lambda: self.begin_recording(mode, style="toggle"))

    # ================================================================== sounds
    def preview_sound(self, style: str) -> None:
        def run():
            self._cue("start", preview=style)
            time.sleep(0.6)
            self._cue("done" if style != "classic" else "stop", preview=style)
        threading.Thread(target=run, daemon=True).start()

    def _listening_text(self, mode: str):
        app = self.target.label if self.target.process else "your app"
        persona, _ = self.persona_for(self.target)
        where = f"{persona['name']} style · {app}" if persona else app
        finish = f"{self._hotkey_label(mode)} or pause to finish · Esc cancels"
        if mode == "command":
            return ("command", "What should I do?", finish if self.hands_free else f"Edit a selection or ask · {app}")
        if self.hands_free:
            return ("listening", "Listening…", f"{where} · {finish}")
        return ("listening", "Listening…", where)

    # ================================================================== recording internals
    def _on_start(self, mode: str) -> None:
        self.stop_speaking()
        self.session += 1
        sid = self.session
        self.mode = mode
        self.hands_free = False
        self.target = self.platform.foreground()
        self.started_at = time.time()
        self.caret_at_start = None
        self.field_at_start = None
        self._spec = None
        threading.Thread(target=self._locate_caret, daemon=True, name="caret").start()
        self.router.warm()
        self._abort_live()
        typed: list = []
        clip: dict = {}                              # the user's clipboard, once live typing has borrowed it
        hint, codes = self._stt_hint(self.target), lang.spoken_languages(self.settings)
        with logs.session(sid):                      # its threads log as part of this session
            self.live_session = LiveSession(
                lambda wav: self.router.transcribe(wav, hint, codes),
                on_update=lambda text: self._on_live_text(sid, text),
                on_ordered_segment=lambda i, t: self._on_live_segment(typed, clip, t))
        self.live_session.typed = typed
        self.live_session.clip = clip
        try:
            self.recorder.start(on_block=self.live_session.feed)
        except Exception as e:
            log.exception("mic start failed")
            self._abort_live()
            with self._state_lock:
                self.rec = None
            self.ui.show("error", "Microphone unavailable", _mic_help(e), duration=6)
            self.ui.need_permission("microphone", "Parrot needs the microphone to hear you.")
            self._cue("error")
            return
        st, t, sub = self._listening_text(mode)
        self.ui.show(st, t, sub)
        self._cue("start")

    def _locate_caret(self) -> None:
        """Where the text will go: the caret (for the parrot) and the kind of box (for punctuation). A browser
        only reveals its page's text boxes a moment after first being asked, so ask again while you speak."""
        target, sid = self.target, self.session
        for wait in (0.0, 0.7, 1.2):
            if wait:
                time.sleep(wait)
                if self.session != sid:
                    return                                  # a newer session started
            try:
                field = self.platform.field_kind(target)
            except Exception:
                field = None
            try:
                caret = self.platform.caret_position(timeout=0.2)
            except Exception:
                caret = None
            if self.session != sid:
                return
            self.field_at_start = field or self.field_at_start
            self.caret_at_start = caret or self.caret_at_start
            if field is not None or "browser" not in getattr(target, "categories", ()):
                return

    def _on_live_text(self, sid, text: str) -> None:
        if sid == self.session or self.processing_sid == sid:
            self.ui.live(text)
        live = self.live_session
        if live is not None and sid == self.session:
            self._speculate(sid, live)

    def _on_live_segment(self, typed: list, clip: dict, text: str) -> None:
        if not self._live_typing():
            return
        piece = dictionary.apply_replacements(cleanup.basic_cleanup(text, self.settings.get("remove_fillers", True)),
                                          self.memory.data.get("replacements"))
        if not piece:
            return
        if typed:
            piece = " " + piece
        if "saved" not in clip:
            clip["saved"] = self.platform.get_clipboard() or ""
        if self.platform.insert_text(piece, restore=False, verify=False, ctx=self.target) == InsertResult.OK:
            typed.append(piece)

    def _abort_live(self) -> None:
        live, self.live_session = self.live_session, None
        if live is not None:
            live.cancel()
            self._give_clipboard_back(live)

    def _on_finish(self, mode: str, wake: bool = False) -> None:
        released = time.perf_counter()
        sid = self.session
        self.session += 1
        samples = self.recorder.stop()
        live, self.live_session = self.live_session, None
        self._cue("stop")
        threading.Thread(target=logs.in_session(sid, self._process),
                         args=(samples, mode, self.target, live, released, sid, wake), daemon=True,
                         name="process").start()


def _mic_help(e: Exception) -> str:
    s = str(e).lower()
    if "permission" in s or "not authorized" in s or "-9999" in s or "unanticipated host error" in s:
        return "Allow microphone access for Parrot in your system settings"
    if "invalid device" in s or "no default" in s:
        return "No microphone found. Plug one in or pick it in Settings"
    return str(e)[:90]
