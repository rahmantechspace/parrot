"""Voice & sounds: microphone, "Hey Parrot", read-aloud voice, sound style, dictation behaviour."""

from __future__ import annotations

import sys

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QSlider, QWidget

from parrot.backend.voice.stt.audio import list_input_devices
from parrot.frontend.pages.base import Page
from parrot.frontend.widgets import Segmented, SettingRow, Toggle, label


class _VoicesLoaded(QObject):
    done = Signal(list)


class VoicePage(Page):
    title = "Voice & sounds"
    subtitle = "Your microphone, the wake word, and how Parrot sounds."
    icon = "volume"

    def build(self):
        s = self.settings
        mic = self.card("Microphone")
        dev = QComboBox()
        dev.addItem("System default", None)
        for idx, name in list_input_devices():
            dev.addItem(name, idx)
        cur = s.get("mic_device")
        i = dev.findData(cur)
        dev.setCurrentIndex(i if i >= 0 else 0)
        dev.currentIndexChanged.connect(lambda _i: (s.set("mic_device", dev.currentData()), self.app.apply_settings()))
        dev.setFixedWidth(260)
        mic.add(SettingRow("Input", "", dev))
        mic.add(SettingRow("Finish when I pause", "Tap the shortcut once and just talk. Parrot finishes when you stop.",
                           Toggle(bool(s.get("autostop", True)), lambda on: s.set("autostop", on))))
        pause = QSlider(Qt.Orientation.Horizontal)
        pause.setRange(8, 40)
        pause.setValue(int(float(s.get("autostop_pause", 1.5)) * 10))
        pause.setFixedWidth(180)
        plabel = label(f"{pause.value() / 10:.1f} s", "callout")
        pause.valueChanged.connect(lambda v: (s.set("autostop_pause", v / 10), plabel.setText(f"{v / 10:.1f} s")))
        row = QWidget()
        rl = QHBoxLayout(row)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.addWidget(pause)
        rl.addWidget(plabel)
        mic.add(SettingRow("Pause length", "How long a pause means you're done.", row))
        mic.add(SettingRow("Type as I speak", "Phrases appear while you're still talking (hands-free only; not in "
                           "work apps, where text is checked first).",
                           Toggle(bool(s.get("live_typing")), lambda on: s.set("live_typing", on))))
        writing = self.card("Dictation", "How Parrot turns what you say into text.")
        writing.add(SettingRow("Clean up with AI", "Punctuation, self-corrections and each app's writing style. Off: "
                               "a faster, plain transcript.",
                               Toggle(bool(s.get("ai_polish", True)), lambda on: s.set("ai_polish", on))))
        writing.add(SettingRow("Remove filler words", "Drops um, uh, you know and false starts.",
                               Toggle(bool(s.get("remove_fillers", True)), lambda on: s.set("remove_fillers", on))))
        writing.add(SettingRow("Instant short phrases", "Short replies and sentences that are already clean skip "
                               "the AI step and appear almost at once.",
                               Toggle(bool(s.get("fast_short", True)), lambda on: s.set("fast_short", on))))
        writing.add(SettingRow("Start clean-up while I pause", "When the AI step is needed, Parrot starts it as soon "
                               "as you stop talking, so the text is ready when the session ends.",
                               Toggle(bool(s.get("early_polish", True)), lambda on: s.set("early_polish", on))))
        wake = self.card("“Hey Parrot”", "Runs entirely on your computer. Nothing is sent anywhere until you say it.")
        mic_note = ("While it's on, the microphone stays open so Parrot can hear you, and macOS shows its orange "
                    "mic dot." if sys.platform == "darwin" else
                    "While it's on, the microphone stays open so Parrot can hear you.")
        wake.add(SettingRow("Listen for “Hey Parrot”", mic_note,
                            Toggle(bool(s.get("wake_word", False)), lambda on: (s.set("wake_word", on),
                                                                              self.app.apply_settings()))))
        sens = QSlider(Qt.Orientation.Horizontal)
        sens.setRange(0, 100)
        sens.setValue(int(float(s.get("wake_sensitivity", 0.5)) * 100))
        sens.setFixedWidth(220)
        sens.sliderReleased.connect(lambda: (s.set("wake_sensitivity", sens.value() / 100), self.app.apply_settings()))
        wake.add(SettingRow("Sensitivity", "Higher hears you from further away but may wake by mistake.", sens))
        read = self.card("Read aloud")
        read.add(SettingRow("Read answers aloud", "Parrot speaks its answers, with natural pauses.",
                            Toggle(bool(s.get("speak_answers")), lambda on: s.set("speak_answers", on))))
        eng = Segmented([("system", "Built-in voice"), ("cloud", "Cloud voice")], s.get("voice_engine") or "system")
        eng.changed.connect(lambda v: (s.set("voice_engine", v), self._voice_source_changed()))
        read.add(SettingRow("Voice source", "Built-in voices work offline; cloud voices sound more natural.", eng))
        read.add(SettingRow("Built-in voice", "Let the computer's own voice speak. Off: cloud voice only. If a cloud voice "
                            "has a problem, Parrot tells you and does not switch voices on its own.",
                            Toggle(bool(s.get("offline_voice", True)), lambda on: s.set("offline_voice", on))))
        from parrot.frontend.voice_picker import VoicePicker
        self.voice_picker = VoicePicker(self.app)
        self.voice_row = SettingRow("Voice", "", self.voice_picker)
        read.add(self.voice_row)
        self._voice_source_changed()
        read.add(SettingRow("Expressive", "A natural “hmm” now and then, warmer pacing.",
                            Toggle(bool(s.get("expressive", True)), lambda on: s.set("expressive", on))))
        snd = self.card("Sounds")
        style = Segmented([("chirps", "Parrot chirps"), ("soft", "Soft chimes"), ("classic", "Classic"), ("off", "Off")],
                          self.ctrl.sound_style())
        style.changed.connect(lambda v: (s.set("sound_style", v), v != "off" and self.ctrl.preview_sound(v)))
        snd.add(SettingRow("Style", "Quiet automatically while you're in a call.", style))

    def _voice_source_changed(self):
        self.voice_picker.reload()
        self.voice_row.set_description(self.voice_picker.describe() + ". Press ▶ to hear it. Cloud voices come from "
                                       "your read-aloud provider (AI providers).")
