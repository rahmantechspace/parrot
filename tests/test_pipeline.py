import threading
import time

import numpy as np
from tests.conftest import chunks, silence, tone

from parrot.backend.voice.stt.pipeline import LiveSession


def speech(n_phrases, gap=0.6):
    parts = [silence(0.3)]
    for k in range(n_phrases):
        parts += [tone(0.6 + 0.2 * k, freq=200 + 40 * k), silence(gap)]
    return np.concatenate(parts)


class FakeSTT:
    """Returns 'phrase<N>' in call order, with delays that make later phrases finish first."""

    def __init__(self, delays=None, fail_on=None):
        self.delays = delays or {}
        self.fail_on = fail_on
        self.calls = 0
        self.lock = threading.Lock()

    def __call__(self, wav):
        with self.lock:
            n = self.calls
            self.calls += 1
        time.sleep(self.delays.get(n, 0.01))
        if n == self.fail_on:
            raise RuntimeError("boom")
        return f"phrase{n}"


def feed_all(session, audio, realtime=False):
    for c in chunks(audio):
        session.feed(c)
        if realtime:
            time.sleep(c.size / 16000 / 20)


def test_transcript_is_ordered_even_when_results_arrive_out_of_order():
    stt = FakeSTT(delays={0: 0.4, 1: 0.2, 2: 0.01})
    ordered = []
    s = LiveSession(stt, on_ordered_segment=lambda i, t: ordered.append(t))
    feed_all(s, speech(3))
    res = s.finish()
    assert res.text == "phrase0 phrase1 phrase2"
    assert ordered == ["phrase0", "phrase1", "phrase2"]
    assert not res.failed


def test_phrases_are_transcribed_while_user_is_still_talking():
    stt = FakeSTT()
    updates = []
    s = LiveSession(stt, on_update=updates.append)
    feed_all(s, speech(3), realtime=True)
    time.sleep(0.3)
    # everything already transcribed before finish() is called
    assert s.text_so_far() == "phrase0 phrase1 phrase2"
    assert updates[-1] == "phrase0 phrase1 phrase2"
    t0 = time.perf_counter()
    s.finish()
    assert time.perf_counter() - t0 < 0.3


def test_live_preview_never_shows_words_out_of_order():
    stt = FakeSTT(delays={0: 0.4, 1: 0.01})
    updates = []
    s = LiveSession(stt, on_update=updates.append)
    feed_all(s, speech(2))
    s.finish()
    assert "phrase1" not in updates[0] or updates[0].startswith("phrase0")
    assert all(u.startswith("phrase0") or u == "" for u in updates)


def test_failed_phrase_marks_result_failed_for_fallback():
    s = LiveSession(FakeSTT(fail_on=1))
    feed_all(s, speech(3))
    res = s.finish()
    assert res.failed
    assert "phrase0" in res.text and "phrase2" in res.text


def test_whisper_hallucination_on_short_segment_dropped():
    s = LiveSession(lambda wav: "Thank you.")
    feed_all(s, speech(1))
    assert s.finish().text == ""


def test_a_sentence_no_one_could_say_in_one_second_is_dropped():
    """Gemini, told the speaker may use Telugu, returned this for 1.1 s of keyboard noise (6 Oct live test)."""
    s = LiveSession(lambda wav: "nuvvu pedda movie chusthe, naku kuda chudalani anipistundi.")
    feed_all(s, speech(1))
    assert s.finish().text == ""
    s = LiveSession(lambda wav: "I have data.")                     # three words in a second: fine
    feed_all(s, speech(1))
    assert s.finish().text == "I have data."


def test_cancel_stops_delivery():
    ordered = []
    s = LiveSession(FakeSTT(delays={0: 0.3}), on_ordered_segment=lambda i, t: ordered.append(t))
    feed_all(s, speech(1))
    time.sleep(0.05)
    s.cancel()
    time.sleep(0.5)
    assert ordered == []


def test_noise_does_not_count_as_the_user_still_speaking():
    """A door, typing or a cough used to push 'last heard speech' forward and keep the microphone open."""
    stt = FakeSTT()
    s = LiveSession(stt)
    feed_all(s, np.concatenate([silence(0.3), tone(1.0), silence(0.6)]), realtime=True)
    deadline = time.time() + 2
    while not s.last_voice and time.time() < deadline:
        time.sleep(0.02)
    heard = s.last_voice
    assert heard > 0                                              # real speech was heard
    time.sleep(0.15)
    # a quiet, short burst: long enough to open a phrase, too weak to be speech
    feed_all(s, np.concatenate([tone(0.5, amp=0.004), silence(0.6)]), realtime=True)
    time.sleep(0.3)
    assert s.last_voice == heard                                  # ...and it didn't move the clock
    assert s.idle()
    s.finish(timeout=5)


def test_speech_in_progress_counts_before_the_phrase_ends():
    s = LiveSession(FakeSTT())
    feed_all(s, np.concatenate([silence(0.3), tone(1.2)]), realtime=True)      # still talking: no pause yet
    deadline = time.time() + 2
    while not s.last_voice and time.time() < deadline:
        time.sleep(0.02)
    assert s.last_voice > 0 and not s.idle()
    s.finish(timeout=5)
