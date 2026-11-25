import numpy as np
from tests.conftest import SR, chunks, silence, tone

from parrot.backend.voice.stt.pipeline import Segmenter, VadConfig


def run(audio, cfg=None, flush=True):
    segs = []
    seg = Segmenter(lambda i, s: segs.append((i, s)), cfg)
    for c in chunks(audio):
        seg.feed(c)
    if flush:
        seg.flush()
    return segs


def test_splits_phrases_at_pauses():
    audio = np.concatenate([silence(0.5), tone(1.0), silence(0.6), tone(1.2), silence(0.6), tone(0.8), silence(0.5)])
    segs = run(audio)
    assert [i for i, _ in segs] == [0, 1, 2]
    for (_, s), expected in zip(segs, (1.0, 1.2, 0.8)):
        # phrase + preroll/tail padding, never the whole silence
        assert expected <= s.size / SR <= expected + 0.6


def test_short_pause_inside_phrase_does_not_split():
    audio = np.concatenate([silence(0.4), tone(0.8), silence(0.2), tone(0.8), silence(0.6)])
    assert len(run(audio)) == 1


def test_ignores_clicks_and_blips():
    audio = np.concatenate([silence(0.5), tone(0.1), silence(1.0)])
    assert run(audio) == []


def test_silence_only_emits_nothing():
    assert run(silence(3.0)) == []


def test_long_run_on_speech_is_capped():
    audio = np.concatenate([silence(0.3), tone(25.0), silence(0.6)])
    segs = run(audio)
    assert len(segs) >= 3
    assert all(s.size / SR <= VadConfig().hard_max_s + 0.05 for _, s in segs)
    total = sum(s.size for _, s in segs) / SR
    assert total >= 24.5  # nothing dropped at the cut points


def test_flush_emits_phrase_in_progress():
    audio = np.concatenate([silence(0.4), tone(1.5)])  # key released mid-sentence
    assert len(run(audio, flush=False)) == 0
    assert len(run(audio, flush=True)) == 1


def test_adapts_to_background_noise():
    # steady fan noise well above the absolute floor must not count as speech
    noisy = silence(2.0, noise=0.01)
    assert run(noisy) == []
    audio = np.concatenate([noisy, tone(1.0, amp=0.25) + silence(1.0, noise=0.01), noisy])
    assert len(run(audio)) == 1
