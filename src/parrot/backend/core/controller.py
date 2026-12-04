"""The controller: the one object behind the interface, created once by `app.py`.

It is built in layers, each in its own file, each using only the ones before it:

    state.py       Shared      the state, typed in one place, and the helpers every part uses
    answers.py     Answers     questions: the answer card, follow-ups, read-aloud
    commands.py    Commands    instructions: rewrite, launch, spreadsheets, voice keys, quick actions, files
    dictation.py   Dictation   the audio becomes a transcript, is routed, cleaned up and typed
    session.py     Recording   a recording starts, is watched and ends (shortcuts, hands-free, "Hey Parrot")
    controller.py  Controller  start and shutdown, shortcut registration, settings, the wake word switch

Threading: shortcut and wake-word callbacks are handed to one ordered worker; each finished recording is
processed on its own thread under `job_lock`. The UI is only touched through `self.ui` (a thread-safe bridge
the app provides), so nothing here ever blocks the interface.
"""

from __future__ import annotations

import logging

from parrot.backend.core.session import Recording
from parrot.backend.core.state import UIBridge

log = logging.getLogger(__name__)


class Controller(Recording):
    """See the module docstring. One instance per running Parrot, created by `app.py`."""

    def __init__(self, settings, personas, memory, history, paths, ui: UIBridge, platform=None):
        super().__init__(settings, personas, memory, history, paths, ui, platform)
        self.router.on_fallback = self._provider_stepped_in

    # ================================================================== lifecycle
    def start(self) -> None:
        self.platform.start()
        self.hotkeys.start(self._on_key_down, self._on_key_up)
        self.register_hotkeys()
        self.apply_wake_word()

    def shutdown(self) -> None:
        """Stop everything and close the files. Safe to call twice (the menu's Quit, then Qt's own quit)."""
        if self._shutting_down:
            return
        self._shutting_down = True
        for fn in (self.hotkeys.stop, self.usage.flush, self.recorder.stop, self.platform.stop, self.history.close):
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

