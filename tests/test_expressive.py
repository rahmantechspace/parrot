"""The parrot's personality: natural pauses and pace, at most one human touch, chirps - never in typed text."""
import random

import numpy as np
import pytest

from parrot.backend.core import session
from parrot.backend.storage.json_store import Store
from parrot.backend.voice.stt import audio
from parrot.backend.voice.tts import expressive as ex

TOUCHES = ("Hmm...", "Okay, so...", "Let me see...", "Right,", "Umm...", "Haha,", "Aww,", "Oh,", "Hey!", "Oops...")


def _touches(beats):
    return [b.text for b in beats if b.text in TOUCHES]


def test_at_most_one_touch_and_it_fits_the_moment():
    for seed in range(40):
        r = random.Random(seed)
        answer = "The capital of Poland is Warsaw. It has about 1.8 million people and sits on the Vistula."
        assert len(_touches(ex.script(answer, "capital of Poland?", rng=r))) <= 1
    assert _touches(ex.script("You're welcome!", "thanks parrot", rng=random.Random(1)))[0] in ("Aww,", "Oh,")
    assert _touches(ex.script("Why did the parrot cross the road? To get to the other side!", "haha tell me a joke",
                              rng=random.Random(1))) == ["Haha,"]
    assert _touches(ex.script("Sorry, I couldn't reach the service.", "what's up", rng=random.Random(1))) == ["Oops..."]


def test_umm_only_when_the_answer_hedges():
    hedged = [_touches(ex.script("I'm not sure, it might rain later today in the city.", "rain?",
                                 rng=random.Random(s))) for s in range(30)]
    assert any(t == ["Umm..."] for t in hedged)
    plain = [_touches(ex.script("It will rain at five in the evening, bring an umbrella.", "rain?",
                                rng=random.Random(s))) for s in range(30)]
    assert not any("Umm..." in t for t in plain)


def test_calm_mode_and_short_answers_have_no_touches():
    assert _touches(ex.script("The capital of Poland is Warsaw, a big city on the river.", "q", expressive=False,
                              rng=random.Random(3))) == []
    for s in range(20):
        assert _touches(ex.script("Warsaw.", "capital of Poland?", rng=random.Random(s))) == []


def test_answers_that_already_start_warmly_get_nothing_extra():
    for s in range(20):
        assert _touches(ex.script("Sure! Warsaw is the capital, a big city on the Vistula river.", "q",
                                  rng=random.Random(s))) == []


def test_pauses_and_pace():
    beats = ex.script("Your total is 12,400 across 107 rows. Anything else? Sure thing.", "sum",
                      expressive=False, rng=random.Random(0))
    assert beats[0].pace <= 0.9                                 # numbers land slowly
    assert beats[1].text.endswith("?") and beats[1].pause_ms > beats[0].pause_ms - 200
    assert beats[-1].pause_ms == 0


def test_long_sentences_get_a_breath():
    long = ("We moved the release to Friday because the payment tests failed twice, and the team needs one more "
            "day to fix the login page properly.")
    beats = ex.script(long, "", expressive=False, rng=random.Random(0))
    assert len(beats) == 2 and 150 <= beats[0].pause_ms <= 250


def test_stretch_keeps_pitch_and_changes_length():
    t = np.arange(16000) / 16000
    pcm = (np.sin(2 * np.pi * 200 * t) * 8000).astype(np.int16)
    slow = ex.stretch(pcm, 0.9)
    assert 1.07 < slow.size / pcm.size < 1.13
    spec = np.abs(np.fft.rfft(slow[2000:10000].astype(float)))
    assert abs(np.argmax(spec) * 16000 / 8000 - 200) < 6       # still 200 Hz: pitch unchanged
    assert ex.stretch(pcm, 0.5).size / pcm.size < 1.2          # clamped to a natural range


def test_chirps_exist_for_every_cue():
    for name in ("start", "stop", "done", "error", "learn"):
        c = ex.CHIRPS[name]
        assert 0.03 < c.size / ex.CHIRP_RATE < 0.6 and np.abs(c).max() < 0.2


def test_no_sounds_during_a_call(ctrl, monkeypatch):
    played = []
    monkeypatch.setattr(session, "play_cue", lambda name, style="tones": played.append((name, style)))
    ctrl.plat.mic_busy = True
    ctrl._cue("start")
    assert played == []
    ctrl.plat.mic_busy = False
    ctrl._cue("start")
    assert played == [("start", "chirps")]                 # chirps are the default


@pytest.mark.parametrize("style", ["chirps", "classic", "soft"])
def test_each_sound_style_plays_its_own_sounds(ctrl, monkeypatch, style):
    played = []
    monkeypatch.setattr(session, "play_cue", lambda name, style="tones": played.append((name, style)))
    ctrl.settings.set("sound_style", style)
    ctrl._cue("start")
    assert played == [("start", style)]


def test_sounds_off_is_silent_and_old_setting_is_respected(ctrl, monkeypatch, tmp_path):
    played = []
    monkeypatch.setattr(session, "play_cue", lambda name, style="tones": played.append(name))
    ctrl.settings.set("sound_style", "off")
    ctrl._cue("start")
    assert played == [] and ctrl.sound_style() == "off"
    # a user of an earlier version who had switched "Sound cues" off keeps silence after the upgrade
    import json

    from parrot import config
    old = tmp_path / "old.json"
    old.write_text(json.dumps({"sounds": False, "settings_version": 4}), encoding="utf-8")   # no sound_style key
    s = Store(old, config.DEFAULT_SETTINGS)
    config.migrate(s)
    assert s.get("sound_style") == "off"


def test_voice_style_and_sounds_are_separate(ctrl, monkeypatch):
    played = []
    monkeypatch.setattr(session, "play_cue", lambda name, style="tones": played.append(style))
    ctrl.settings.set("expressive", False)
    ctrl._cue("done")
    assert played == ["chirps"]


def test_every_style_has_real_audio():
    for name in ("start", "stop", "done", "error", "learn"):
        assert audio._SOFT[name].size > 1000 and ex.CHIRPS[name].size > 1000
    for name in ("start", "stop", "error", "learn"):
        assert audio._CUES[name].size > 1000


def test_spoken_answer_uses_a_script_but_the_card_keeps_the_text(ctrl, monkeypatch):
    got = {}

    class Sp:
        def speak(self, text, on_level=None, on_done=None, beats=None):
            got.update(text=text, beats=beats)
    monkeypatch.setattr(ctrl, "speaker", lambda: Sp())
    ctrl.settings.set("speak_answers", True)
    ctrl.speak("You're welcome! Happy to help.", question="thanks parrot")
    assert got["beats"] and got["beats"][0].text in ("Aww,", "Oh,")
    assert got["text"].startswith(got["beats"][0].text)
