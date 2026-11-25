"""Offline "Hey Parrot" wake word: engine accuracy on saved clips, listener lifecycle, graceful fallback."""

import glob
import os
import threading
import time
import wave

import numpy as np
import pytest

from parrot.backend.voice import wakeword as ww

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "wake")


def _wav(path):
    with wave.open(path) as w:
        assert w.getframerate() == 16000 and w.getnchannels() == 1
        return np.frombuffer(w.readframes(w.getnframes()), np.int16)


def _clips(prefix):
    return sorted(glob.glob(os.path.join(FIX, prefix + "_*.wav")))


needs_model = pytest.mark.skipif(not ww.available()[0], reason="wake word model not available")


# ----------------------------------------------------------------------------- engine
@needs_model
def test_numpy_frontend_streaming_matches_windowed_reference():
    fe = ww.Frontend()
    rng = np.random.default_rng(0)
    x = (rng.standard_normal(16000 * 3) * 2000).astype(np.float32)
    st = ww._EmbeddingStream(fe)
    buf = np.ones((76, 32), np.float32)
    raw = np.zeros(ww._HISTORY, np.float32)
    ref, got = [], []
    for k in range(len(x) // ww.STEP):
        seg = np.concatenate([raw, x[k * ww.STEP:(k + 1) * ww.STEP]])
        raw = seg[-ww._HISTORY:]
        m = fe.mel(seg)
        buf = np.vstack([buf, m])
        ref.append(fe.embed(buf[-76:][None])[0])
        got.extend(st.feed(m))
    assert np.allclose(np.array(ref), np.array(got), atol=1e-4)


@needs_model
@pytest.mark.parametrize("path", _clips("pos"))
def test_positive_clips_trigger(path):
    det = ww.WakeWordDetector(sensitivity=0.5)
    audio = _wav(path)
    fired = [i for i in range(0, len(audio), 800) if det.process(audio[i:i + 800])]
    assert fired, f"no trigger on {os.path.basename(path)} (max score {max(det.scores):.2f})"


@needs_model
@pytest.mark.parametrize("path", _clips("neg"))
def test_negative_clips_do_not_trigger(path):
    det = ww.WakeWordDetector(sensitivity=0.5)
    audio = _wav(path)
    assert not det.process(audio), f"false trigger on {os.path.basename(path)} (max {max(det.scores):.2f})"


@needs_model
def test_cooldown_and_silence():
    det = ww.WakeWordDetector(sensitivity=0.5)
    assert not det.process(np.zeros(16000 * 3, np.int16))
    assert det.last_score < det.threshold
    pos = _clips("pos")
    if pos:
        a = _wav(pos[0])
        # the same phrase twice within the cooldown only fires once
        both = np.concatenate([a, a[:int(0.2 * 16000)]])
        det.reset()
        n = sum(det.process(both[i:i + 1280]) for i in range(0, len(both), 1280))
        assert n == 1


def test_sensitivity_mapping_is_monotonic():
    ts = [ww.sensitivity_to_threshold(s, 0.6) for s in (0.0, 0.25, 0.5, 0.75, 1.0)]
    assert ts[2] == pytest.approx(0.6)
    assert all(a > b for a, b in zip(ts, ts[1:]))


# ----------------------------------------------------------------------------- listener
class FakeStream:
    instances = []

    def __init__(self, callback, fail=False):
        self.callback = callback
        self.started = self.closed = False
        self.active = True
        if fail:
            raise OSError("device unavailable")
        FakeStream.instances.append(self)

    def start(self):
        self.started = True

    def stop(self):
        self.active = False

    def close(self):
        self.closed = True

    def push(self, audio, block=1280):
        for i in range(0, len(audio) - block + 1, block):
            self.callback(audio[i:i + block].reshape(-1, 1), block, None, None)


def _wait(cond, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


@needs_model
def test_listener_lifecycle_with_fake_stream():
    FakeStream.instances = []
    woke = threading.Event()
    lst = ww.WakeWordListener(woke.set, stream_factory=lambda cb: FakeStream(cb))
    assert not lst.running
    assert lst.start()
    assert lst.running
    assert _wait(lambda: lst.listening)
    s1 = FakeStream.instances[-1]
    assert s1.started

    lst.pause()                                   # dictation starts: mic released
    assert lst.paused and not lst.listening and s1.closed
    lst.resume()
    assert _wait(lambda: lst.listening)
    s2 = FakeStream.instances[-1]
    assert s2 is not s1

    pos = _clips("pos")
    if pos:
        s2.push(np.concatenate([np.zeros(16000, np.int16), _wav(pos[0])]))
        assert woke.wait(5), f"listener did not fire (last score {lst.last_score:.2f})"
        assert lst.triggers == 1
    lst.stop()
    assert not lst.running and s2.closed


@needs_model
def test_listener_retries_when_device_fails():
    FakeStream.instances = []
    calls = {"n": 0}

    def factory(cb):
        calls["n"] += 1
        return FakeStream(cb, fail=calls["n"] <= 2)

    lst = ww.WakeWordListener(lambda: None, stream_factory=factory)
    lst.INITIAL_BACKOFF_S = 0.05
    lst._backoff = 0.05
    assert lst.start()
    assert _wait(lambda: lst.listening, 5)
    assert calls["n"] == 3
    # device goes silent (unplugged): watchdog reopens the stream
    lst.STALL_S = 0.2
    FakeStream.instances[-1].active = False
    assert _wait(lambda: calls["n"] >= 4, 5)
    lst.stop()


@needs_model
def test_callback_exception_does_not_kill_worker():
    FakeStream.instances = []

    def boom():
        raise RuntimeError("app failed")

    lst = ww.WakeWordListener(boom, stream_factory=lambda cb: FakeStream(cb))
    assert lst.start()
    assert _wait(lambda: lst.listening)
    lst._fire()                                   # callback raises on its own thread; nothing propagates
    time.sleep(0.1)
    assert lst.running
    lst.stop()


def test_unavailable_when_model_missing(monkeypatch, tmp_path):
    monkeypatch.setattr(ww, "MODEL_PATH", tmp_path / "missing.npz")
    monkeypatch.setattr(ww, "_avail_cache", None)
    ok, why = ww.available()
    assert not ok and "missing" in why
    lst = ww.WakeWordListener(lambda: None, stream_factory=lambda cb: FakeStream(cb))
    assert lst.start() is False
    assert not lst.running and lst.last_error
    lst.stop()                                    # all harmless no-ops
    lst.pause()
    lst.resume()
    monkeypatch.setattr(ww, "_avail_cache", None)
