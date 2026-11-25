"""Choose the read-aloud voice: the voices of whichever engine reads aloud right now (your cloud provider's
voices, or the computer's built-in ones), with a ▶ button to hear it."""

from __future__ import annotations

import threading

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QWidget

from parrot.backend.ai.models.catalog import SPECS
from parrot.backend.voice.tts.audio_codec import voice_for, voices_for
from parrot.frontend.widgets import Button


class _Loaded(QObject):
    done = Signal(object)


class VoicePicker(QWidget):
    changed = Signal()

    def __init__(self, app, width: int = 260):
        super().__init__()
        self.app, self.settings, self.ctrl = app, app.settings, app.controller
        self._system_voices: list | None = None
        self._mode = None                     # ("cloud", provider) | ("system", None)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.box = QComboBox()
        self.box.setFixedWidth(width)
        self.box.activated.connect(self._picked)
        lay.addWidget(self.box)
        self.play = Button("", "secondary", "play", self._preview, height=32)
        self.play.setToolTip("Hear this voice")
        lay.addWidget(self.play)
        self._sig = _Loaded()
        self._sig.done.connect(self._system_loaded)
        self.reload()

    # ------------------------------------------------------------------ which engine reads aloud
    def engine(self) -> tuple[str, str | None]:
        router = self.ctrl.router
        if (self.settings.get("voice_engine") or "system") == "cloud" and router.can("tts"):
            chain = router.chain("tts")
            if chain:
                return "cloud", chain[0].provider
        return "system", None

    def describe(self) -> str:
        kind, provider = self.engine()
        return f"{SPECS[provider].name} voices" if kind == "cloud" else "Voices built into this computer"

    def reload(self) -> None:
        kind, provider = self.engine()
        self._mode = (kind, provider)
        self.box.blockSignals(True)
        self.box.clear()
        if kind == "cloud":
            saved = (self.settings.get("cloud_voices") or {}).get(provider)
            current = saved if saved in voices_for(provider) else voice_for(provider, self.settings.get("cloud_voice"))
            for name in voices_for(provider):
                self.box.addItem(name, name)
            self.box.setCurrentIndex(max(0, self.box.findData(current)))
            self.box.setEnabled(True)
        elif self._system_voices is None:
            self.box.addItem("Loading voices…", None)
            self.box.setEnabled(False)
            threading.Thread(target=lambda: self._sig.done.emit(self.ctrl.platform.system_voices()),
                             daemon=True, name="voices").start()
        else:
            self._fill_system()
        self.box.blockSignals(False)

    def _system_loaded(self, voices) -> None:
        self._system_voices = list(voices or [])
        if self._mode and self._mode[0] == "system":
            self.box.blockSignals(True)
            self.box.clear()
            self._fill_system()
            self.box.blockSignals(False)

    def _fill_system(self) -> None:
        self.box.setEnabled(True)
        self.box.addItem("Automatic (best for the language)", None)
        for v in self._system_voices or []:
            self.box.addItem(f"{v.name}" + (f"  ·  {v.language}" if getattr(v, "language", "") else ""), v.id)
        i = self.box.findData(self.settings.get("voice_name"))
        self.box.setCurrentIndex(i if i >= 0 else 0)

    # ------------------------------------------------------------------ choosing and hearing
    def _picked(self, _i=None) -> None:
        kind, provider = self._mode or ("system", None)
        value = self.box.currentData()
        if kind == "cloud":
            voices = dict(self.settings.get("cloud_voices") or {})
            voices[provider] = value                       # each provider remembers its own favourite voice
            self.settings.update({"cloud_voices": voices, "cloud_voice": value})
        else:
            self.settings.set("voice_name", value)
        self.changed.emit()

    def _preview(self) -> None:
        kind, _provider = self._mode or ("system", None)
        self.ctrl.speaker().preview(self.box.currentData(), kind)
