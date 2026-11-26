"""Answers: questions put to Parrot, shown on the answer card while they are written and read aloud.

`Answers` is the part of the `Controller` that asks the assistant (with the selection or a picture of the
window when the question is about it), streams the answer to the card, handles what the user then does with
the card (insert, follow up) and owns the voice.
"""

from __future__ import annotations

import logging
import sys
import threading
import time

from parrot.apps import AppContext
from parrot.backend.ai import COMMAND, VISION, AIRouter
from parrot.backend.core import lang
from parrot.backend.core.assistant import (
    NEED_SELECTION,
    plain_text,
    presentable,
)
from parrot.backend.vision import screen
from parrot.backend.vision.imaging import encode_jpeg

log = logging.getLogger(__name__)

ANSWER_REFRESH_S = 0.05        # an answer being written is redrawn at most this often (20 times a second)


class AssistantAI:
    """Adapter so the ported AssistantSession/classify_command (which call ai.chat(model, system, user, ...))
    run through the router's command chain."""

    def __init__(self, router: AIRouter):
        self.router = router

    def chat(self, model, system, user, max_tokens=700, timeout=30.0, on_text=None):
        return self.router.chat(COMMAND, system, user, max_tokens=max_tokens, timeout=timeout, on_text=on_text)


class Answers:
    """Mixed into `Controller`, which owns the state used here (`assistant`, `router`, `ui`, `_speaker`)."""

    def _provider_stepped_in(self, job: str, wanted, error: Exception, used) -> None:
        """The provider you chose couldn't do a job and another one did it: say so (once per reason per hour),
        never silently."""
        from parrot.backend.ai.models.catalog import SPECS
        key = (job, wanted.provider, type(error).__name__)
        if time.time() - self._fallback_told.get(key, 0) < 3600:
            return
        self._fallback_told[key] = time.time()
        a, b = SPECS[wanted.provider].name, SPECS[used.provider].name
        log.info("fallback: %s could not do %s (%s); %s did it", wanted, job, error, used)
        if job == "tts":                       # a voice: name both models, the one that failed and the one speaking
            self.ui.notify(f"Reading aloud with {b} · {used.model}",
                           f"The voice model {a} · {wanted.model} has a problem. {str(error)[:140]} "
                           "You can change the voice in Settings, Voice.")
            return
        self.ui.notify(f"Parrot used {b} instead of {a}", f"{str(error)[:140]} You can change models in AI providers.")

    def _cannot_see_screen(self, question: str, target: AppContext) -> None:
        """The window couldn't be captured. Say why and how to fix it; never pass the question on to the AI
        without the picture (it can only reply "I can't see your screen")."""
        denied = False
        try:
            denied = self.platform.permissions().get("screen") == "denied"
        except Exception:
            log.debug("could not read the screen permission", exc_info=True)
        log.info("screen question but no capture: permission %s, window %s (%s)",
                 "DENIED" if denied else "ok", target.window, target.label)
        self.ui.hide()
        self.ui.answer_thinking(question, target.label, "")
        if denied:
            name = self.app_display_name
            where = ("System Settings → Privacy & Security → Screen & System Audio Recording"
                     if sys.platform == "darwin" else "your privacy settings")
            self.ui.answer(f"**I can't see your screen yet.** Your computer hasn't allowed it.\n\n"
                           f"- Open {where} (I've opened it for you)\n"
                           f"- Switch on **{name}**\n"
                           f"- Ask me again. If macOS says so, quit and reopen Parrot first.\n\n"
                           f"I only look at the window you're in, only when you ask, and never save it.")
            self.ui.need_permission("screen", "Parrot needs Screen Recording access to see your window.")
        else:
            self.ui.answer(f"**I couldn't capture the {target.label} window.** Try again, or select the text you "
                           f"mean and ask about that.")
        self._cue("error")

    def _answer_writer(self, released: float):
        """-> on_text(answer so far) for a streamed answer: puts it on the card while it is being written.
        The card is redrawn at most every ANSWER_REFRESH_S; the finished answer always follows in full."""
        last = 0.0

        def on_text(text: str) -> None:
            nonlocal last
            now = time.perf_counter()
            if not last:
                log.info("answer: first words %dms after release", int((now - released) * 1000))
            if now - last >= ANSWER_REFRESH_S:
                last = now
                self.ui.answer_writing(text)
        return on_text

    def _answer(self, question, selection, target: AppContext, spoken_s, released, follow_up=False, image=None):
        app = target.label
        self.ui.hide()
        self.ui.answer_thinking(question, app, selection or ("Looking at your screen" if image else ""))
        if not follow_up:
            self.last_screen = image
        elif image is None:
            image = self.last_screen
        writing = self._answer_writer(released)
        try:
            if image is not None and self.router.can(VISION):
                from parrot.backend.core.assistant import _question_language
                answer = self.router.chat(VISION, screen.screen_system_prompt(app, selection, _question_language(question)),
                                          question,
                                          max_tokens=900, timeout=60, image=encode_jpeg(image),
                                          history=self.assistant.messages if follow_up else None,
                                          on_text=lambda text: writing(presentable(text)))
                answer = presentable(answer) or "Sorry, I couldn't come up with an answer."
                if not follow_up:
                    self.assistant.reset()
                self.assistant.remember_exchange(question, answer, app_label=app)
            elif follow_up and self.assistant.active:
                answer = self.assistant.follow_up(question, on_text=writing)
            else:
                answer = self.assistant.ask(question, selection=selection, app_label=app, on_text=writing)
                if answer == NEED_SELECTION and self._screen_consent_hint:
                    answer += ("\n\n**Tip:** turn on *Parrot can see your screen* (click the parrot, or Settings) "
                               "and I'll look at the window you're in instead.")
            self._screen_consent_hint = False
        except Exception as e:
            log.warning("answer failed: %s", e)
            self.ui.answer_error(str(e)[:200])
            return
        self.ui.answer(answer)
        log.info("answer shown %dms after release (%d words)", int((time.perf_counter() - released) * 1000),
                 len(answer.split()))
        if not self.settings.get("speak_answers", False):
            self._cue("done")
        self.speak(answer, question=question)
        self._record("answer", app, None, question, answer, spoken_s, len(answer.split()), before=selection or None,
                     total_ms=int((time.perf_counter() - released) * 1000))

    # ================================================================== answer card actions
    def insert_from_card(self, text: str) -> None:
        def run():
            target = self.platform.foreground()
            if self.platform.is_own_app(target):
                target = self.target
            safe = self._work_safe(plain_text(text), target)
            if safe is None:
                return
            if not self._insert_problem(self.platform.insert_text(safe, restore=self._restore(), ctx=target)):
                self.ui.show("done", "Inserted", f"{len(safe.split())} words", duration=1.6)
        threading.Thread(target=run, daemon=True).start()

    def follow_up_from_card(self, new_session: bool) -> None:
        def run():
            if new_session:
                self.assistant.reset()
            self.follow_up_next = True
            self.begin_recording("command", style="toggle")
        self._events.submit(run)

    # ================================================================== read aloud
    def speaker(self):
        if self._speaker is None:
            from parrot.backend.voice.tts.speaker import Speaker
            self._speaker = Speaker(self.platform, self.router, self.settings)
            self._speaker.on_problem = self._voice_problem
        return self._speaker

    def _voice_problem(self, voice_model: str, reason: str) -> None:
        """The chosen cloud voice did not work. Parrot does not quietly speak with another voice: it says which
        voice model has the problem, so the user can pick one that works."""
        self.ui.show("error", "Couldn't read this aloud",
                     f"The voice model {voice_model} has a problem. {reason} Pick another one in Settings, Voice.",
                     duration=7)

    def speak(self, text: str, force: bool = False, question: str = "") -> None:
        if not (force or self.settings.get("speak_answers", False)) or not text:
            return
        from parrot.backend.voice.tts import expressive
        from parrot.backend.voice.tts.speech_text import speakable

        def level(v):
            self.speak_level = v

        def done():
            self.speaking = False
            self.speak_level = 0.0
            self._wake_resume()
        try:
            self.speaking = True
            self._wake_pause()
            spoken = speakable(text)
            beats = None
            if lang.detect(spoken) in (None, "en"):
                beats = expressive.script(spoken, question, expressive=self.settings.get("expressive", True))
                spoken = expressive.plain_text(beats) or spoken
            self.speaker().speak(spoken, on_level=level, on_done=done, beats=beats)
        except Exception:
            log.exception("read-aloud failed")
            done()

    def stop_speaking(self) -> None:
        if self._speaker is not None and self.speaking:
            try:
                self._speaker.stop()
            except Exception:
                log.debug("stopping the voice failed", exc_info=True)
        self.speaking = False
        self.speak_level = 0.0
