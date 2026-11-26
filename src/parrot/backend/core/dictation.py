"""Dictation: a finished recording becomes text at the cursor.

`Dictation` is the part of the `Controller` that takes the audio of one recording, gets the transcript (most
of it already arrived while the user spoke), decides what was meant (text to type, a voice command, an
instruction, a question) and, for plain dictation, cleans the text up and types it. It also keeps what could
not be sent while offline, and learns from the corrections the user makes afterwards.
"""

from __future__ import annotations

import difflib
import logging
import threading
import time

from parrot import logs
from parrot.apps import AppContext, is_chat
from parrot.backend.ai import POLISH, AIError, NetworkError, NoProviderError
from parrot.backend.core import actions, cleanup, dictionary, lang, launcher, workplace
from parrot.backend.core.assistant import (
    addressed_to_parrot,
)
from parrot.backend.core.lang import split_wake_phrase
from parrot.backend.integrations import mentions, sheets
from parrot.backend.platform.base import InsertResult
from parrot.backend.prompts.dictation import polish_prompt
from parrot.backend.voice.stt import hygiene
from parrot.backend.voice.stt.audio import SAMPLE_RATE, has_speech, to_wav, trim_silence
from parrot.logs import said

log = logging.getLogger(__name__)

_INDIC_SCRIPTS = {"hi": "Devanagari", "te": "Telugu", "ta": "Tamil"}


class Dictation:
    """Mixed into `Controller`, which owns the state used here (`router`, `platform`, `memory`, `history`, `ui`)."""

    RECENT_LANG_S = 12 * 3600      # how long a conversation's language is remembered
    RECENT_ANY_S = 10 * 60

    # ================================================================== processing
    def _process(self, samples, mode, target, live, released, sid, wake=False) -> None:
        with self.job_lock:
            self.processing_sid = sid
            self.processing_app = target.key
            failed = ""                                     # why this session did not finish, for its last line
            try:
                self._process_inner(samples, mode, target, live, released, wake=wake)
            except NetworkError as e:
                failed = f"offline, recording kept for later ({e})"
                self._keep_for_later(samples, target)
            except NoProviderError as e:
                failed = f"no AI provider set up ({e})"
                self.ui.show("error", "Set up an AI provider", str(e), duration=6)
                self._cue("error")
            except AIError as e:
                failed = f"AI error from {e.provider or '?'}:{e.model or '?'} ({e})"
                self.ui.show("error", "Couldn't finish that", str(e)[:120], duration=6)
                self._cue("error")
            except Exception as e:
                failed = f"{type(e).__name__} ({e})"
                log.exception("processing failed")
                self.ui.show("error", "Something went wrong", str(e)[:100], duration=5)
                self._cue("error")
            finally:
                took_ms = int((time.perf_counter() - released) * 1000)
                if failed:
                    log.warning("session ended: FAILED after %dms: %s", took_ms, failed)
                else:
                    log.info("session ended: ok after %dms", took_ms)
                self.processing_sid = None
                if self._live_clip_saved is not None:
                    saved, self._live_clip_saved = self._live_clip_saved, None
                    threading.Timer(1.0, lambda: self.platform.set_clipboard(saved)).start()

    def _keep_for_later(self, samples, target) -> None:
        if has_speech(samples):
            self._pending_clip = (samples, target)
        self.ui.show("error", "You're offline", "Your words are saved. I'll finish them when you're back online",
                     duration=8)
        self._cue("error")
        if self.online:
            self.online = False
            self.ui.notify("Parrot is offline", "Your last dictation is saved. Parrot will tell you when it's back.")
            threading.Thread(target=self._connection_watch, name="connection", daemon=True).start()

    def _connection_watch(self, every: float = 8) -> None:
        while not self.online and not self._shutting_down:
            time.sleep(every)
            if self.router.reachable():
                self.online = True
                self._back_online()
                return

    def _back_online(self) -> None:
        clip, self._pending_clip = self._pending_clip, None
        if clip is None:
            self.ui.show("done", "Back online", "Parrot is ready", duration=3)
            return
        samples, target = clip
        try:
            raw = hygiene.strip_noise_phrases(self.router.transcribe(
                to_wav(trim_silence(samples)), self._stt_hint(target), lang.spoken_languages(self.settings),
                timeout=60))
        except AIError as e:
            log.warning("saved recording still failed: %s", e)
            return
        text = cleanup.basic_cleanup(raw, self.settings.get("remove_fillers", True))
        if not text.strip():
            return
        self._record("dictate", target.label, None, raw, text, samples.size / SAMPLE_RATE, len(text.split()),
                     via="saved")
        hint = f"Press {self._hotkey_label('paste_last')} to paste it"
        self.ui.show("done", "Back online. Your dictation is ready", hint, duration=10)
        self.ui.notify("Parrot is back online", f"Your last dictation is ready. {hint}.")

    def _transcript(self, samples, live) -> tuple[str, int]:
        result = live.finish(timeout=45) if live else None
        self._last_segments = [s.text for s in result.segments if s.text] if result else []
        hint, codes = self._stt_hint(self.target), lang.spoken_languages(self.settings)
        if result and not result.failed and result.text.strip():
            if not self._off_language(result.segments):
                return result.text, len(result.segments)
            log.info("a phrase came back in an unexpected language; re-transcribing the whole clip")
            self._last_segments = []
            try:
                raw = hygiene.strip_noise_phrases(self.router.transcribe(to_wav(trim_silence(samples)), hint, codes,
                                                                        timeout=60))
                if raw.strip():
                    return raw, 1
            except AIError as e:
                log.warning("whole-clip re-transcription failed: %s", e)
            return result.text, len(result.segments)
        if result and not result.failed and result.segments:
            return "", len(result.segments)          # only background noise
        if result and result.failed and any("reach" in (sg.error or "").lower() for sg in result.segments):
            raise NetworkError("Can't reach the AI service.")
        raw = hygiene.strip_noise_phrases(self.router.transcribe(to_wav(trim_silence(samples)), hint, codes, timeout=60))
        why = hygiene.implausible_speech(raw, samples.size / SAMPLE_RATE)
        if why:
            log.info("transcript dropped as invented: %s: %s", why, said(raw))
            return "", 1
        return raw, 1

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
        roman = [c for c in lang.spoken_languages(self.settings) if c in _INDIC_SCRIPTS and self.rules.romanize(c)]
        if roman:
            names = " and ".join(lang.LANGS[c][0] for c in roman)
            scripts = " or ".join(_INDIC_SCRIPTS[c] for c in roman)
            hint += f". Write {names} speech in English (Latin) letters, the way people type it in chat, never in {scripts} script"
        return hint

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

    def _note_language(self, target: AppContext, text: str) -> None:
        code = lang.resolve(text, self.settings)
        if not code or code == "en" or code not in lang.spoken_languages(self.settings):
            return
        now = time.time()
        self._recent_lang[self._conversation_key(target)] = (code, now)
        self._recent_lang["*"] = (code, now)

    def _off_language(self, segments) -> bool:
        spoken = set(lang.spoken_languages(self.settings))
        if not spoken:
            return False
        allowed = spoken | {"en"}
        romanizing = any(c in _INDIC_SCRIPTS and self.rules.romanize(c) for c in spoken)
        for seg in segments:
            t = (getattr(seg, "text", "") or "").strip()
            if not t:
                continue
            if romanizing and lang.script_of(t) in ("Devanagari", "Telugu", "Tamil"):
                return True
            code = lang.detect(t, include_unsupported=True)
            if code and code not in allowed and (not romanizing or any(ord(ch) > 127 for ch in t)):
                return True
        return False

    def _process_inner(self, samples, mode, target: AppContext, live, released, wake=False) -> None:
        spoken_s = samples.size / SAMPLE_RATE
        if not has_speech(samples):
            if live:
                live.cancel()
            self.ui.show("info", "Didn't catch that", "No speech detected. Check your microphone", duration=2.5)
            return
        if not self.online and not self.router.reachable(timeout=2):
            self._keep_for_later(samples, target)
            return
        self.online = True
        persona, _ = self.persona_for(target)
        app = target.label
        live_typed = mode == "dictate" and live is not None and bool(getattr(live, "typed", None))
        self.ui.show("working", "Finishing…" if live else "Transcribing…", live.text_so_far() if live else "")
        raw, n_segments = self._transcript(samples, live)
        stt_ms = int((time.perf_counter() - released) * 1000)
        log.info("transcript ready %dms after release (%d phrases): %s", stt_ms, n_segments, said(raw, 120))
        if hygiene.is_hallucination(raw):
            self.ui.show("info", "Didn't catch that", duration=2)
            return
        live_typed = live_typed and bool(live.typed)
        mem = self.memory.data
        if mode == "dictate" and not live_typed:
            spoken_command = split_wake_phrase(raw)
            if spoken_command is not None:
                if not spoken_command:
                    self.ui.show("info", "Yes?", "Say what you'd like after “Hey Parrot”", duration=2.5)
                    return
                mode, raw = "command", spoken_command
            elif wake and actions.parse_action(raw) is None and actions.literal_text(raw) is None \
                    and (addressed_to_parrot(raw) or actions.is_removal(raw) or sheets.is_spreadsheet(target)
                         or self._question_for_parrot(raw, target) or launcher.parse(raw) is not None):
                mode = "command"
            elif not wake and self._screen_question(raw, target):
                mode = "command"
            elif not wake and self._request_on_selection(raw, target):
                mode = "command"                 # text is selected and this is an instruction about it
            elif sheets.is_spreadsheet(target) and actions.parse_action(raw) is None and sheets.looks_like_request(raw):
                mode = "command"
        if not live_typed and (wake or mode == "command"):
            literal = actions.literal_text(raw)
            if literal is not None:
                literal = self._work_safe(literal, target)
                if literal is None:
                    return
                result = self.platform.insert_text(literal, restore=self._restore(), ctx=target)
                if result == InsertResult.OK:
                    actions.remember_insertion(literal)
                self._finish_dictation(target, persona, raw, literal, spoken_s, released, stt_ms, 0, "literal", result)
                return
        if not live_typed:
            act = actions.parse_action(raw)
            if act is not None:
                self._voice_action(act, raw, target, spoken_s, released)
                return
        if mode == "command":
            self._run_command(raw, persona, target, spoken_s, released)
            return
        if live_typed:
            text = "".join(live.typed).strip()
            self._finish_dictation(target, persona, raw, text, spoken_s, released, stt_ms, 0, "live")
            return

        polish_ms, how = 0, "raw"
        self._note_language(target, raw)
        plan = self._plan_dictation(raw, target, persona, self._last_segments or [])
        raw, tag_names = plan["raw"], plan["tag_names"]
        if plan["snippet"] is not None:
            text, how = plan["snippet"], "snippet"
        elif plan["quick"] is not None:
            text, how = plan["quick"], "quick"
        elif not plan["needs_ai"]:
            text = cleanup.basic_cleanup(raw, self.settings.get("remove_fillers", True))
        else:
            self.ui.show("working", "Polishing…", f"{persona['name']} style" if persona else app)
            t1 = time.perf_counter()
            try:
                text, route = self._polish(plan["system"], plan["user"])
                text = text.replace("<transcript>", "").replace("</transcript>", "").strip()
                how = route
                if not text:
                    text, how = cleanup.basic_cleanup(raw, self.settings.get("remove_fillers", True)), "raw"
            except NetworkError:
                raise
            except AIError as e:
                log.warning("polish failed, using the raw transcript: %s", e)
                text = cleanup.basic_cleanup(raw, self.settings.get("remove_fillers", True))
            polish_ms = int((time.perf_counter() - t1) * 1000)
        if how not in ("raw", "snippet", "quick"):
            text = cleanup.no_dashes(text)                 # the model's dashes, never the user's snippets
        text = dictionary.apply_replacements(text, mem.get("replacements"))
        if how != "snippet":
            text = cleanup.fit_field(text, self.field_at_start)   # no full stop in an address bar / search box
        text = self._work_safe(text, target)
        if text is None:
            return
        if tag_names:
            self._insert_with_mentions(text, tag_names, target)
            shown = mentions.display(mentions.repair(text, len(tag_names)), tag_names)
            self._finish_dictation(target, persona, mentions.display(raw, tag_names), shown, spoken_s, released,
                                   stt_ms, polish_ms, how)
            return
        result = self.platform.insert_text(text, restore=self._restore(), ctx=target)
        if result == InsertResult.OK:
            actions.remember_insertion(text)
            self._watch_edits(text, target)
        self._finish_dictation(target, persona, raw, text, spoken_s, released, stt_ms, polish_ms, how, result)

    # ------------------------------------------------------------------ transcript -> text
    def _plan_dictation(self, raw: str, target: AppContext, persona, segs: list) -> dict:
        """How this transcript becomes text: a snippet, typed as it is (already clean), or cleaned up by the AI
        (then with the exact prompt). The same plan is used when the session ends and, earlier, to start the
        clean-up while the user is still pausing."""
        mem = self.memory.data
        app = target.label
        tag_names: list = []
        if mentions.supported(target):
            source = mentions.join_segments(segs) if len(segs) > 1 and " ".join(segs) == raw else raw
            tagged_raw, tag_names = mentions.extract(source)
            if tag_names:
                raw = tagged_raw
        language = lang.resolve(raw, self.settings)
        out_lang = self.settings.get("output_language") or "Same as spoken"
        translating = out_lang != "Same as spoken"
        addendum = self.rules.prompt_addendum(target, language=language, output_language=out_lang if translating else None)
        level = workplace.tier(target)
        if level == "formal":
            addendum = _join(addendum, workplace.prompt_rule(level, app))
        if tag_names:
            addendum = _join(addendum, mentions.prompt_rule(len(tag_names)))
        if workplace.is_email(target):
            addendum = _join(addendum, workplace.signoff_rule(self.signoff_name(),
                                                              self.settings.get("signoff_closing") or "",
                                                              bool(self.settings.get("signoff_always"))))
        snippet = dictionary.match_snippet(raw, mem.get("snippets"))
        ai_on = bool(self.settings.get("ai_polish", True)) and self.router.can(POLISH)
        quick = None
        # a short phrase skips the AI only when it needs no translation into the language the user asked for
        to_translate = translating and language is not None and lang.name(language) != out_lang
        if snippet is None and ai_on and self.settings.get("fast_short", True) and not addendum and not to_translate:
            quick = cleanup.quick_format(raw, persona, language=language, terms=mem.get("terms"))
        needs_ai = snippet is None and quick is None and ai_on
        system = user = None
        if needs_ai:
            system = polish_prompt(persona, mem, self.settings, app, language=language)
            if addendum:
                system += "\n\n" + addendum
            user = f"<transcript>\n{raw}\n</transcript>"
        return {"raw": raw, "tag_names": tag_names, "snippet": snippet, "quick": quick, "needs_ai": needs_ai,
                "system": system, "user": user}

    def _polish(self, system: str, user: str) -> tuple[str, str]:
        """The AI clean-up. If it was already started for exactly this text during the user's pause, take that
        answer (usually ready by now) instead of asking again."""
        spec, self._spec = self._spec, None
        if spec is not None and spec["key"] == (system, user):
            waited = time.perf_counter()
            if spec["done"].wait(20) and spec["result"] and spec["result"][0]:
                log.info("clean-up was started %.1fs early (during the pause); waited %.1fs more for it",
                         waited - spec["t0"], time.perf_counter() - waited)
                return spec["result"]
            if isinstance(spec["error"], NetworkError):
                raise spec["error"]
        return self.router.chat_hedged(POLISH, system, user, timeout=20,
                                       hedge=bool(self.settings.get("hedge_polish", True)))

    def _speculate(self, sid, live) -> None:
        """A phrase was just transcribed and the user is quiet: if this turns out to be the end, the AI clean-up
        is the only wait left, so start it now. If they speak again the answer is simply dropped."""
        try:
            with self._state_lock:
                rec = self.rec
                if not rec or rec.get("sid") != sid or rec.get("style") != "toggle":
                    return                                  # (push-to-talk ends at release: nothing to gain)
            if self.mode != "dictate" or self._live_typing() or not self.settings.get("early_polish", True):
                return
            if not live.idle():
                return
            raw = live.text_so_far()
            if len(raw.split()) < 3 or (self._spec is not None and self._spec["raw"] == raw):
                return
            if actions.parse_action(raw) is not None or split_wake_phrase(raw) is not None:
                return                                      # a voice command, not text to clean up
            target = self.target
            persona, _ = self.persona_for(target)
            plan = self._plan_dictation(raw, target, persona, live.segment_texts())
            if not plan["needs_ai"]:
                return
            spec = {"raw": raw, "key": (plan["system"], plan["user"]), "done": threading.Event(), "result": None,
                    "error": None, "t0": time.perf_counter()}
            self._spec = spec

            def work():
                try:
                    spec["result"] = self.router.chat_hedged(POLISH, plan["system"], plan["user"], timeout=20,
                                                             hedge=bool(self.settings.get("hedge_polish", True)))
                except Exception as e:
                    spec["error"] = e
                finally:
                    spec["done"].set()
            threading.Thread(target=logs.carry(work), daemon=True, name="early-polish").start()
        except Exception:
            log.debug("early clean-up not started", exc_info=True)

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

    def _screen_question(self, raw: str, target: AppContext) -> bool:
        """"what do you see on my screen?" without the wake phrase. Not in chats: there it is a message to the
        person you are sharing your screen with. In an email it is for Parrot."""
        from parrot.backend.core.assistant import _ABOUT_SCREEN, _SCREEN_TASK
        if not _ABOUT_SCREEN.search(raw or "") or len((raw or "").split()) < 3:
            return False
        # in a chat, "can you see my screen?" is for the colleague; "...can you summarize it?" is for Parrot
        return not is_chat(target) or bool(_SCREEN_TASK.search(raw or ""))

    def _request_on_selection(self, raw: str, target: AppContext) -> bool:
        """Selected text + "can you create action items here?" / "make it formal": a command on the selection,
        no wake phrase needed. Nothing selected, or a plain sentence: dictation as usual."""
        from parrot.backend.core.assistant import selection_request
        if actions.parse_action(raw) is not None or actions.literal_text(raw) is not None:
            return False
        if not selection_request(raw):
            return False
        try:
            selected = self.platform.get_selected_text()
        except Exception:
            return False
        n = len((selected or "").strip())
        log.info("instruction about the selection %s: %d chars selected -> %s", said(raw, 50), n,
                 "command" if n >= 3 else "typed (nothing selected)")
        return n >= 3

    def _question_for_parrot(self, raw: str, target: AppContext) -> bool:
        if is_chat(target) or workplace.is_email(target):
            return False
        from parrot.backend.core.assistant import heuristic_classify
        return heuristic_classify(raw, False, target.describe()) == "answer"

    def _insert_with_mentions(self, text: str, names: list, target: AppContext) -> None:
        text = mentions.repair(text, len(names))
        picker = self.platform.mention_picker(target)
        if picker is None:
            self.platform.insert_text(mentions.display(text, names), restore=self._restore(), ctx=target)
            self.ui.show("info", "Couldn't tag here", "Names were typed as text. Pick them from the list", duration=4)
            return
        tagged, missed = mentions.insert(text, names, paste=self.platform.paste_plain,
                                         type_text=self.platform.type_text, picker=picker)
        if missed:
            self.ui.show("info", f"Couldn't tag {', '.join(missed)}", "Left as @name. Pick them from the list",
                         duration=5)
        elif tagged:
            self.ui.show("done", "Tagged " + ", ".join(tagged), target.label, duration=2)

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

    def _finish_dictation(self, target, persona, raw, text, spoken_s, released, stt_ms, polish_ms, how,
                          result=InsertResult.OK) -> None:
        total_ms = int((time.perf_counter() - released) * 1000)
        words = len(text.split())
        try:
            self.usage.record_dictation(words)
        except Exception:
            log.debug("usage metering failed", exc_info=True)
        log.info("dictation done: total=%dms stt=%dms polish=%dms via=%s words=%d", total_ms, stt_ms, polish_ms,
                 how, words)
        self._record("dictate", target.label, persona, raw, text, spoken_s, words, stt_ms=stt_ms,
                     polish_ms=polish_ms, total_ms=total_ms, via=how)
        if self._insert_problem(result):
            return
        where = f"{persona['name']} style · {target.label}" if persona else target.label
        self.ui.show("done", f"{words} word{'s' if words != 1 else ''} · {total_ms / 1000:.1f}s", where, duration=1.8)
        self.ui.celebrate("done")

    # ================================================================== learning from edits
    def _watch_edits(self, inserted: str, target: AppContext) -> None:
        """Learn from the user's own corrections: snapshot the field right after typing, look again later, and
        learn only what changed in between. Text that was merely next to the insertion (no space before it, a
        terminal's scrollback...) is in both snapshots, so it can never be mistaken for a correction."""
        if not self.settings.get("auto_learn", True) or len(inserted.split()) < 3:
            return
        if "terminal" in target.categories:
            return                                   # a terminal's "text field" is its whole scrollback

        def region():
            if self.rec is not None:
                return None
            now_ctx = self.platform.foreground()
            if now_ctx.key != target.key:
                return None
            field_text = self.platform.focused_text(now_ctx)
            if not field_text or len(field_text) > 20000:
                return None
            return edited_version(inserted, field_text)

        def run():
            time.sleep(1.0)
            base = region()                          # what the field holds right after Parrot typed
            if base is None:
                return
            for delay in (11, 30):
                time.sleep(delay)
                edited = region()
                if edited is None or edited == base:
                    continue
                fixes = [f for f in dictionary.learn_from_edit(base, edited)
                         if len(f["from"].split()) <= 3 and len(f["to"].split()) <= 3
                         and dictionary.plausible_correction(f["from"], f["to"])]
                if fixes and len(fixes) <= 3:
                    dictionary.merge_memory(self.memory.data, replacements=fixes)
                    self.memory.save()
                    summary = ", ".join(f"{f['from']} → {f['to']}" for f in fixes)
                    log.info("auto-learned %d fix(es): %s", len(fixes), said(summary, 120))
                    self.ui.show("done", "Learned your correction", summary[:80], duration=3)
                    self.ui.history_changed()
                return
        threading.Thread(target=run, daemon=True, name="auto-learn").start()

    def learn_correction(self, original: str, corrected: str) -> list:
        fixes = dictionary.learn_from_edit(original, corrected)
        if fixes:
            dictionary.merge_memory(self.memory.data, replacements=fixes)
            self.memory.save()
        return fixes

    def last_dictation(self) -> dict | None:
        return self.history.latest(mode="dictate")

    def learn_from_selection(self) -> None:
        time.sleep(0.25)
        last = self.last_dictation()
        if not last:
            self.ui.show("info", "Nothing to learn yet", "Dictate something first", duration=2.5)
            return
        selected = self.platform.get_selected_text()
        if not selected.strip():
            self.ui.show("info", "Select your corrected text first",
                         f"then press {self._hotkey_label('learn')}", duration=3)
            return
        fixes = self.learn_correction(last["text"], selected)
        if fixes:
            self._cue("learn")
            summary = ", ".join(f"{f['from']} → {f['to']}" for f in fixes[:3])
            self.ui.show("done", f"Learned {len(fixes)} correction{'s' if len(fixes) != 1 else ''}", summary,
                         duration=3.5)
            self.ui.celebrate("learned")
            self.ui.history_changed()
        else:
            self.ui.show("info", "No corrections found", "The selection matches your last dictation", duration=2.5)

    def paste_last(self) -> None:
        time.sleep(0.25)
        last = self.last_dictation()
        if not last:
            self.ui.show("info", "Nothing to paste yet", duration=2)
            return
        target = self.platform.foreground()
        safe = self._work_safe(last["text"], target)
        if safe:
            self._insert_problem(self.platform.insert_text(safe, restore=self._restore(), ctx=target))


def _join(a: str, b: str) -> str:
    if not b:
        return a
    return (a + "\n\n" if a else "") + b


def edited_version(inserted: str, field_text: str) -> str | None:
    """The part of `field_text` that corresponds to the text Parrot inserted (possibly edited by the user)."""
    a = inserted.split()
    b = field_text.split()
    if not a or not b:
        return None
    sm = difflib.SequenceMatcher(None, [w.lower() for w in b], [w.lower() for w in a], autojunk=False)
    blocks = [m for m in sm.get_matching_blocks() if m.size]
    matched = sum(m.size for m in blocks)
    if matched < max(2, len(a) * 0.6):
        return None
    start, end = blocks[0].a, blocks[-1].a + blocks[-1].size
    # extend to cover edits right at the ends
    start = max(0, start - blocks[0].b)
    end = min(len(b), end + (len(a) - (blocks[-1].b + blocks[-1].size)))
    region = b[start:end]
    if not (0.6 * len(a) <= len(region) <= 1.5 * len(a) + 2):
        return None
    return " ".join(region)
