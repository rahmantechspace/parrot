"""Offline "Hey Parrot" wake word.

Everything runs on this computer: no audio leaves the machine, no account or key.

Engine
------
* Front end: openWakeWord's feature models (a mel spectrogram and Google's
  ``speech_embedding`` network, Apache-2.0), ported to plain numpy so the app
  needs no onnxruntime/tflite (the weights live in ``assets/wake/frontend.npz``).
  The embedding network only uses time-"valid" convolutions and its time pooling
  totals 8x, exactly the 8-frame hop between windows, so it is evaluated
  incrementally: each 80 ms step only computes the new rows of every layer
  (~1 ms of CPU per step instead of ~6 ms for a full window).
* Head: a small MLP over the last 16 embeddings (1.28 s) trained for "Hey Parrot"
  on synthetic speech (``assets/wake/hey_parrot.npz``; see scripts/wake_eval.py).

Audio path
----------
sounddevice InputStream (16 kHz mono int16, 80 ms blocks) -> the callback only
copies the block into a bounded queue -> a worker thread runs the detector.
``pause()`` closes the input stream so the dictation Recorder can open its own
(closing is the safest across audio drivers and turns the mic indicator off).
A watchdog reopens the stream with exponential backoff if the device fails or
stops delivering audio (mic unplugged, driver reset).  Nothing here raises into
the app; problems are logged to the ``parrot.backend.voice.wakeword`` logger.
"""

from __future__ import annotations

import logging
import queue
import threading
import time
from collections import deque
from collections.abc import Callable
from pathlib import Path

import numpy as np

log = logging.getLogger(__name__)

SAMPLE_RATE = 16000
STEP = 1280                 # 80 ms: one embedding per step
_HISTORY = 480              # 3 x 160 samples of look-back for the STFT (as openWakeWord)
N_FEATURES = 16             # embeddings seen by the head (1.28 s)
COOLDOWN_S = 2.0

_KS = [(3, 3)] + [(1, 3), (3, 1)] * 9 + [(3, 1)]
_POOL = {2: (2, 2), 6: (1, 2), 10: (2, 2), 14: (1, 2), 18: (2, 2)}


def _asset(name: str) -> Path:
    from parrot.config import resource_path
    return resource_path("wake/" + name)


FRONTEND_PATH = _asset("frontend.npz")
MODEL_PATH = _asset("hey_parrot.npz")


# ----------------------------------------------------------------------------- engine
class Frontend:
    """Mel spectrogram + speech-embedding network (numpy port of openWakeWord's ONNX models)."""

    def __init__(self, path=None):
        d = np.load(str(path or FRONTEND_PATH))
        self.mel_w = d["melW"].astype(np.float32)                      # (257, 32)
        self.W, self.B = [], []
        for i in range(20):
            w = d[f"w{i}"].astype(np.float32)                           # (cout, cin, kh, kw)
            co, ci, kh, kw = w.shape
            self.W.append(np.ascontiguousarray(w.transpose(2, 3, 1, 0).reshape(kh * kw * ci, co)))
            self.B.append(d[f"b{i}"].astype(np.float32))
        n = np.arange(400)
        self.window = np.zeros(512, np.float32)                        # periodic Hann(400) centred in 512
        self.window[56:456] = 0.5 - 0.5 * np.cos(2 * np.pi * n / 400)

    def mel(self, x: np.ndarray) -> np.ndarray:
        """float32 samples (int16 scale) -> (frames, 32) log-mel, hop 160, no padding."""
        nf = (len(x) - 512) // 160 + 1
        idx = np.arange(512)[None, :] + 160 * np.arange(nf)[:, None]
        power = np.abs(np.fft.rfft(x[idx] * self.window, axis=1)) ** 2
        db = 10.0 * np.log10(np.maximum(power.astype(np.float32) @ self.mel_w, 1e-10))
        db = np.maximum(db, db.max() - 80.0)
        return (db / 10.0 + 2.0).astype(np.float32)

    def embed(self, x: np.ndarray) -> np.ndarray:
        """Batch of (N, 76, 32) mel windows -> (N, 96) embeddings (non-streaming reference)."""
        h = x[..., None].astype(np.float32)
        for i in range(20):
            kh, kw = _KS[i]
            if kw == 3:
                h = np.pad(h, ((0, 0), (0, 0), (1, 1), (0, 0)))
            _, t, f, _ = h.shape
            to, fo = t - kh + 1, f - kw + 1
            cols = np.concatenate([h[:, a:a + to, b:b + fo, :] for a in range(kh) for b in range(kw)], axis=-1)
            h = cols @ self.W[i] + self.B[i]
            if i < 19:
                h = np.maximum(np.where(h > 0, h, 0.2 * h), -0.4)
            if i in _POOL:
                ph, pw = _POOL[i]
                n, t, f, c = h.shape
                h = h[:, :t // ph * ph, :f // pw * pw].reshape(n, t // ph, ph, f // pw, pw, c).max(axis=(2, 4))
        return h.reshape(h.shape[0], 96)


class _EmbeddingStream:
    """Incremental evaluation of the embedding network: feed mel rows, get one embedding per 8 rows."""

    def __init__(self, fe: Frontend):
        self.fe = fe
        self.reset()

    def reset(self):
        self.tails = [None] * 20
        self.pool_left = {i: None for i in _POOL}
        self.first = True

    def feed(self, rows: np.ndarray) -> np.ndarray:
        h = rows[:, :, None].astype(np.float32)                         # (T, F, C)
        skip = 0
        if self.first:                                                  # openWakeWord starts from 76 rows of ones
            h = np.concatenate([np.ones((76, 32, 1), np.float32), h])
            self.first, skip = False, 1
        fe = self.fe
        for i in range(20):
            kh, kw = _KS[i]
            if kh > 1:
                if self.tails[i] is not None:
                    h = np.concatenate([self.tails[i], h])
                self.tails[i] = h[-(kh - 1):]
                if h.shape[0] < kh:
                    return np.zeros((0, 96), np.float32)
            if kw == 3:
                h = np.pad(h, ((0, 0), (1, 1), (0, 0)))
            t, f, _ = h.shape
            to, fo = t - kh + 1, f - kw + 1
            cols = h if kh * kw == 1 else np.concatenate(
                [h[a:a + to, b:b + fo, :] for a in range(kh) for b in range(kw)], axis=-1)
            h = cols @ fe.W[i] + fe.B[i]
            if i < 19:
                h = np.maximum(np.where(h > 0, h, 0.2 * h), -0.4)
            if i in _POOL:
                ph, pw = _POOL[i]
                if ph == 2:
                    if self.pool_left[i] is not None:
                        h = np.concatenate([self.pool_left[i], h])
                    if h.shape[0] % 2:
                        self.pool_left[i], h = h[-1:], h[:-1]
                    else:
                        self.pool_left[i] = None
                    if h.shape[0] == 0:
                        return np.zeros((0, 96), np.float32)
                t, f, c = h.shape
                h = h[:, :f // pw * pw].reshape(t // ph, ph, f // pw, pw, c).max(axis=(1, 3))
        return h.reshape(-1, 96)[skip:]


class Head:
    """Small MLP: (16, 96) embeddings -> P("hey parrot")."""

    def __init__(self, path=None):
        d = np.load(str(path or MODEL_PATH))
        self.layers = []
        i = 0
        while f"w{i}" in d:
            ln = (d[f"g{i}"], d[f"be{i}"]) if f"g{i}" in d else None
            self.layers.append((d[f"w{i}"].astype(np.float32), d[f"b{i}"].astype(np.float32), ln))
            i += 1
        self.n_features = int(d["n_features"]) if "n_features" in d else N_FEATURES
        self.threshold = float(d["threshold"]) if "threshold" in d else 0.5
        self.version = str(d["version"]) if "version" in d else "?"
        self.patience = int(d["patience"]) if "patience" in d else 1

    def __call__(self, feats: np.ndarray) -> np.ndarray:
        h = feats.reshape(feats.shape[0], -1).astype(np.float32)
        last = len(self.layers) - 1
        for k, (w, b, ln) in enumerate(self.layers):
            h = h @ w + b
            if k < last:
                if ln is not None:
                    mu = h.mean(axis=1, keepdims=True)
                    var = h.var(axis=1, keepdims=True)
                    h = (h - mu) / np.sqrt(var + 1e-5) * ln[0] + ln[1]
                h = np.maximum(h, 0)
        return 1.0 / (1.0 + np.exp(-h[:, 0]))


def sensitivity_to_threshold(sensitivity: float, default: float) -> float:
    """0 = strict ... 0.5 = calibrated default ... 1 = eager (monotonic, in logit space)."""
    s = min(1.0, max(0.0, float(sensitivity)))
    d = min(0.9999, max(1e-4, float(default)))
    z = np.log(d / (1 - d)) + (6.0 if s < 0.5 else 8.0) * (0.5 - s)
    return float(1.0 / (1.0 + np.exp(-z)))


class WakeWordDetector:
    """Pure streaming detector (no audio I/O). ``process(int16 samples) -> True`` on a trigger."""

    def __init__(self, sensitivity: float = 0.5, frontend: Frontend | None = None, head: Head | None = None,
                 cooldown_s: float = COOLDOWN_S, patience: int | None = None):
        self.fe = frontend or Frontend()
        self.head = head or Head()
        self.stream = _EmbeddingStream(self.fe)
        self.cooldown_steps = int(round(cooldown_s * SAMPLE_RATE / STEP))
        self.patience = max(1, int(patience if patience is not None else self.head.patience))
        self.set_sensitivity(sensitivity)
        self.reset()

    def set_sensitivity(self, sensitivity: float):
        self.sensitivity = float(sensitivity)
        self.threshold = sensitivity_to_threshold(sensitivity, self.head.threshold)

    def reset(self):
        self.stream.reset()
        self._raw = np.zeros(_HISTORY, np.float32)
        self._pending = np.zeros(0, np.float32)
        self._feats: deque = deque(maxlen=self.head.n_features)
        self._above = 0
        self._cool = 0
        self.last_score = 0.0
        self.scores: list = []          # per-step scores since reset (bounded), for diagnostics/eval
        self.steps = 0

    def process(self, samples: np.ndarray) -> bool:
        """Feed any number of int16 (or int16-scaled float) samples. True if the wake word fired."""
        x = np.asarray(samples).reshape(-1).astype(np.float32)
        buf = np.concatenate([self._pending, x]) if self._pending.size else x
        fired = False
        n = buf.size // STEP
        for k in range(n):
            if self._step(buf[k * STEP:(k + 1) * STEP]):
                fired = True
        self._pending = buf[n * STEP:].copy()
        return fired

    def _step(self, chunk: np.ndarray) -> bool:
        seg = np.concatenate([self._raw, chunk])
        self._raw = seg[-_HISTORY:]
        for e in self.stream.feed(self.fe.mel(seg)):
            self._feats.append(e)
        self.steps += 1
        if len(self._feats) < self._feats.maxlen:
            score = 0.0
        else:
            score = float(self.head(np.asarray(self._feats)[None])[0])
        self.last_score = score
        if len(self.scores) < 100000:
            self.scores.append(score)
        if self._cool > 0:
            self._cool -= 1
            self._above = 0
            return False
        self._above = self._above + 1 if score >= self.threshold else 0
        if self._above >= self.patience:
            self._above = 0
            self._cool = self.cooldown_steps
            return True
        return False


# ----------------------------------------------------------------------------- availability
_avail_cache: tuple | None = None


def available() -> tuple[bool, str]:
    """(True, "") if the wake word can run here, else (False, human-readable reason)."""
    global _avail_cache
    if _avail_cache is not None:
        return _avail_cache
    try:
        for p in (FRONTEND_PATH, MODEL_PATH):
            if not Path(p).is_file():
                _avail_cache = (False, f"wake word model missing ({Path(p).name})")
                return _avail_cache
        det = WakeWordDetector()
        det.process(np.zeros(STEP * 2, np.int16))                       # smoke test
    except Exception as e:
        _avail_cache = (False, f"wake word model failed to load: {e}")
        return _avail_cache
    try:
        import sounddevice  # noqa: F401
    except Exception as e:
        _avail_cache = (False, f"audio input unavailable: {e}")
        return _avail_cache
    _avail_cache = (True, "")
    return _avail_cache


# ----------------------------------------------------------------------------- listener
class WakeWordListener:
    """Listens to the microphone (on this PC only) and calls ``on_wake()`` after "Hey Parrot".

    listener = WakeWordListener(on_wake, device=None, sensitivity=0.5)
    listener.start(); listener.pause(); listener.resume(); listener.stop()

    ``on_wake`` runs on a short-lived background thread; marshal to the UI thread if needed.
    """

    STALL_S = 3.0             # no audio for this long while listening -> reopen the stream
    INITIAL_BACKOFF_S = 1.0
    MAX_BACKOFF_S = 30.0

    def __init__(self, on_wake: Callable[[], None], device=None, sensitivity: float = 0.5,
                 cooldown_s: float = COOLDOWN_S, stream_factory: Callable | None = None):
        self.on_wake = on_wake
        self.device = device
        self._sensitivity = float(sensitivity)
        self.cooldown_s = cooldown_s
        self._stream_factory = stream_factory or self._default_stream
        self._q: queue.Queue = queue.Queue(maxsize=64)                # ~5 s of 80 ms blocks
        self._lock = threading.RLock()
        self._stream = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._paused = False
        self._running = False
        self._det: WakeWordDetector | None = None
        self._last_audio = 0.0
        self._next_open = 0.0
        self._backoff = self.INITIAL_BACKOFF_S
        self._reset_req = False
        self._cool_until = 0.0
        self.last_score = 0.0
        self.last_error = ""
        self.triggers = 0
        self.dropped = 0

    # -- public API ------------------------------------------------------------
    @property
    def running(self) -> bool:
        return self._running

    @property
    def paused(self) -> bool:
        return self._paused

    @property
    def listening(self) -> bool:
        """True while the microphone stream is actually open."""
        return self._stream is not None

    @property
    def sensitivity(self) -> float:
        return self._sensitivity

    def set_sensitivity(self, value: float):
        self._sensitivity = float(value)
        det = self._det
        if det is not None:
            det.set_sensitivity(value)

    def start(self) -> bool:
        """Start listening. Returns False (and logs why) if the wake word is unavailable."""
        with self._lock:
            if self._running:
                return True
            ok, why = available()
            if not ok:
                self.last_error = why
                log.warning("wake word unavailable: %s", why)
                return False
            try:
                self._det = WakeWordDetector(self._sensitivity, cooldown_s=self.cooldown_s)
            except Exception as e:
                self.last_error = str(e)
                log.warning("wake word failed to start: %s", e)
                return False
            self._stop.clear()
            self._paused = False
            self._running = True
            self._next_open = 0.0
            self._backoff = self.INITIAL_BACKOFF_S
            self._thread = threading.Thread(target=self._worker, name="parrot-wakeword", daemon=True)
            self._thread.start()
            log.info("wake word listening (sensitivity %.2f, threshold %.2f)", self._sensitivity, self._det.threshold)
            return True

    def stop(self):
        with self._lock:
            if not self._running:
                return
            self._running = False
            self._stop.set()
            t = self._thread
        if t is not None and t is not threading.current_thread():
            t.join(timeout=3)
        with self._lock:
            self._close_stream()
            self._thread = None
        log.info("wake word stopped")

    def pause(self):
        """Release the microphone (e.g. while a dictation session records)."""
        with self._lock:
            if self._paused:
                return
            self._paused = True
            self._close_stream()
        self._drain()

    def resume(self):
        with self._lock:
            if not self._paused:
                return
            self._paused = False
            self._reset_req = True
            self._next_open = 0.0          # reopen right away (worker thread)
            self._backoff = self.INITIAL_BACKOFF_S

    # -- audio -----------------------------------------------------------------
    def _default_stream(self, callback):
        import sounddevice as sd

        from parrot.backend.voice.stt.audio import input_device
        return sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="int16", device=input_device(self.device),
                              blocksize=STEP, callback=callback)

    def _callback(self, indata, frames, time_info, status):
        # Runs on the PortAudio thread: keep it cheap, never raise.
        try:
            self._q.put_nowait(indata[:, 0].copy() if indata.ndim == 2 else indata.copy())
        except queue.Full:
            self.dropped += 1
        except Exception:
            pass   # audio thread: it must never raise, and logging here could stall the stream

    def _open_stream(self):
        with self._lock:
            if self._stream is not None or self._paused or not self._running:
                return
            try:
                s = self._stream_factory(self._callback)
                s.start()
            except Exception as e:
                self.last_error = f"microphone unavailable: {e}"
                log.warning("wake word: can't open microphone (%s); retrying in %.0fs", e, self._backoff)
                self._next_open = time.monotonic() + self._backoff
                self._backoff = min(self.MAX_BACKOFF_S, self._backoff * 2)
                return
            self._stream = s
            self._last_audio = time.monotonic()
            self._reset_req = True
            self.last_error = ""

    def _close_stream(self):
        s, self._stream = self._stream, None
        if s is not None:
            try:
                s.stop()
            except Exception:
                log.debug("wake word: stopping the stream failed", exc_info=True)
            try:
                s.close()
            except Exception:
                log.debug("wake word: closing the stream failed", exc_info=True)

    def _drain(self):
        try:
            while True:
                self._q.get_nowait()
        except queue.Empty:
            pass

    # -- worker ----------------------------------------------------------------
    def _worker(self):
        while not self._stop.is_set():
            try:
                if self._paused:
                    time.sleep(0.05)
                    continue
                if self._stream is None:
                    if time.monotonic() >= self._next_open:
                        self._open_stream()
                    else:
                        time.sleep(0.05)
                    continue
                try:
                    block = self._q.get(timeout=0.25)
                except queue.Empty:
                    self._check_stall()
                    continue
                if self._paused:
                    continue
                self._last_audio = time.monotonic()
                self._backoff = self.INITIAL_BACKOFF_S
                if self._reset_req:
                    self._reset_req = False
                    self._det.reset()
                if self._det.process(block):
                    self.last_score = self._det.last_score
                    self._fire()
                else:
                    self.last_score = self._det.last_score
            except Exception as e:  # never let the thread die
                log.exception("wake word worker error: %s", e)
                time.sleep(0.5)

    def _check_stall(self):
        s = self._stream
        dead = False
        try:
            dead = s is not None and hasattr(s, "active") and not s.active
        except Exception:
            dead = True
        if dead or time.monotonic() - self._last_audio > self.STALL_S:
            log.warning("wake word: microphone stopped delivering audio; reopening in %.0fs", self._backoff)
            with self._lock:
                self._close_stream()
                self._next_open = time.monotonic() + self._backoff
                self._backoff = min(self.MAX_BACKOFF_S, self._backoff * 2)

    def _fire(self):
        now = time.monotonic()
        if now < self._cool_until:
            return
        self._cool_until = now + self.cooldown_s
        self.triggers += 1
        log.info("wake word: 'Hey Parrot' (score %.2f)", self.last_score)
        cb = self.on_wake

        def run():
            try:
                cb()
            except Exception:
                log.exception("wake word callback failed")

        threading.Thread(target=run, name="parrot-wake-cb", daemon=True).start()
