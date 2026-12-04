"""Voice & sounds: microphone, "Hey Parrot", read-aloud voice, sound style, dictation behaviour."""

from __future__ import annotations

import sys

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QSlider, QWidget

from parrot.frontend.pages.base import Page
from parrot.frontend.widgets import Segmented, SettingRow, label


class VoicePage(Page):
    title = "Voice & sounds"
    subtitle = "Your microphone, the wake word, and how Parrot sounds."
    icon = "volume"

    def build(self):
        s = self.settings
        mic = self.card("Microphone")
        self.mics = dev = QComboBox()
        self._list_microphones()
        dev.currentIndexChanged.connect(lambda _i: (s.set("mic_device", dev.currentData()), self.app.apply_settings()))
        dev.setFixedWidth(260)
        mic.add(SettingRow("Input", "", dev))
        mic.add(SettingRow("Finish when I pause", "Tap the shortcut once and just talk. Parrot finishes when you stop.",
                           self.setting_toggle("autostop", True)))
        pause = QSlider(Qt.Orientation.Horizontal)
        pause.setRange(8, 40)
        pause.setValue(int(float(s.get("autostop_pause", 1.5)) * 10))
        pause.setFixedWidth(180)
        plabel = label(f"{pause.value() / 10:.1f} s", "callout")
        pause.valueChanged.connect(lambda v: plabel.setText(f"{v / 10:.1f} s"))        # follows the drag
        pause.sliderReleased.connect(lambda: s.set("autostop_pause", pause.value() / 10))     # saved once
        pause.actionTriggered.connect(lambda _a: QTimer.singleShot(0, lambda: None if pause.isSliderDown()
                                                                   else s.set("autostop_pause", pause.value() / 10)))
        row = QWidget()
        rl = QHBoxLayout(row)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.addWidget(pause)
        rl.addWidget(plabel)
        mic.add(SettingRow("Pause length", "How long a pause means you're done.", row))
        mic.add(SettingRow("Type as I speak", "Phrases appear while you're still talking. Hands-free only, and not in "
                           "work apps: there Parrot checks the text first.",
                           self.setting_toggle("live_typing")))
        writing = self.card("Dictation", "How Parrot turns what you say into text.")
        writing.add(SettingRow("Clean up with AI", "Punctuation, self-corrections and each app's writing style. Off: "
                               "a faster, plain transcript.",
                               self.setting_toggle("ai_polish", True)))
        writing.add(SettingRow("Remove filler words", "Drops um, uh, you know and false starts.",
                               self.setting_toggle("remove_fillers", True)))
        writing.add(SettingRow("Instant short phrases", "Short replies and sentences that are already clean skip "
                               "the AI step and appear almost at once.",
                               self.setting_toggle("fast_short", True)))
        writing.add(SettingRow("Start clean-up while I pause", "When the AI step is needed, Parrot starts it as soon "
                               "as you stop talking, so the text is ready when the session ends.",
                               self.setting_toggle("early_polish", True)))
        writing.add(SettingRow("Change what I just dictated", "Say “change it to Friday”, “make it shorter” or "
                               "“try again” right after dictating, and Parrot rewrites the text it just typed.",
                               self.setting_toggle("revise_last", True)))
        wake = self.card("“Hey Parrot”", "Runs entirely on your computer. Nothing is sent anywhere until you say it.")
        mic_note = ("While it's on, the microphone stays open so Parrot can hear you, and macOS shows its orange "
                    "mic dot." if sys.platform == "darwin" else
                    "While it's on, the microphone stays open so Parrot can hear you.")
        wake.add(SettingRow("Listen for “Hey Parrot”", mic_note,
                            self.setting_toggle("wake_word", False, lambda on: self.app.apply_settings())))
        sens = QSlider(Qt.Orientation.Horizontal)
        sens.setRange(0, 100)
        sens.setValue(int(float(s.get("wake_sensitivity", 0.5)) * 100))
        sens.setFixedWidth(220)
        sens.sliderReleased.connect(lambda: (s.set("wake_sensitivity", sens.value() / 100), self.app.apply_settings()))
        wake.add(SettingRow("Sensitivity", "Higher hears you from further away but may wake by mistake.", sens))
        read = self.card("Read aloud")
        read.add(SettingRow("Read answers aloud", "Parrot speaks its answers, with natural pauses.",
                            self.setting_toggle("speak_answers")))
        eng = Segmented([("system", "Built-in voice"), ("cloud", "Cloud voice")], s.get("voice_engine") or "system")
        eng.changed.connect(lambda v: (s.set("voice_engine", v), self._voice_source_changed()))
        read.add(SettingRow("Voice source", "Built-in voices work offline; cloud voices sound more natural.", eng))
        read.add(SettingRow("Allow the built-in voice", "Let the computer's own voice speak. Off: cloud voice only. If a cloud voice "
                            "has a problem, Parrot tells you and does not switch voices on its own.",
                            self.setting_toggle("offline_voice", True)))
        from parrot.frontend.voice_picker import VoicePicker
        self.voice_picker = VoicePicker(self.app)
        self.voice_row = SettingRow("Voice", "", self.voice_picker)
        read.add(self.voice_row)
        self._voice_source_changed()
        read.add(SettingRow("Expressive", "A natural “hmm” now and then, warmer pacing.",
                            self.setting_toggle("expressive", True)))
        snd = self.card("Sounds")
        style = Segmented([("chirps", "Parrot chirps"), ("soft", "Soft chimes"), ("classic", "Classic"), ("off", "Off")],
                          self.ctrl.sound_style())
        style.changed.connect(lambda v: (s.set("sound_style", v), v != "off" and self.ctrl.preview_sound(v)))
        snd.add(SettingRow("Style", "Quiet automatically while you're in a call.", style))

    def _list_microphones(self):
        """The microphones there are now (a headset may have been plugged in since), with the saved one picked.
        The choice is saved by name: the numbers the system gives devices change as they come and go."""
        self.mics.blockSignals(True)
        self.mics.clear()
        self.mics.addItem("System default", None)
        found = self.app.controller.microphones()
        for _idx, name in found:
            self.mics.addItem(name, name)
        saved = self.settings.get("mic_device")
        if isinstance(saved, int):                         # how earlier versions saved it
            saved = next((name for idx, name in found if idx == saved), None)
        self.mics.setCurrentIndex(max(0, self.mics.findData(saved)))
        self.mics.blockSignals(False)

    def refresh(self):
        super().refresh()
        self._list_microphones()

    def _voice_source_changed(self):
        self.voice_picker.reload()
        self.voice_row.set_description(self.voice_picker.describe() + ". Press ▶ to hear it. Cloud voices come from "
                                       "your read-aloud provider (AI providers).")
