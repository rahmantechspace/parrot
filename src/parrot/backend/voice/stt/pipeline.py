r"""Streaming dictation pipeline.

While the user is still speaking, audio is split at natural pauses by a
lightweight voice-activity detector and each phrase is transcribed
concurrently. By the time the key is released only the final phrase is still
in flight, so latency stays roughly constant no matter how long the user talks.

    mic callback --> queue --> Segmenter (VAD) --> ThreadPool(STT) --> ordered results
                                                                    \-> live preview / live typing
"""

from __future__ import annotations

import logging
import queue
import threading
import time
from collections import deque
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor, wait
from dataclasses import dataclass, field

import numpy as np

from parrot import logs
from parrot.backend.voice.stt import hygiene
from parrot.backend.voice.stt.audio import SAMPLE_RATE, SPEECH_THRESHOLD, to_wav
from parrot.logs import said

log = logging.getLogger(__name__)

FRAME = int(SAMPLE_RATE * 0.03)       # 30 ms analysis frames
BACKGROUND_RATIO = 0.3                # speech under ~30% of the user's own level (-10 dB) is background
MIN_VOICED_FRAMES = 8                 # 240 ms of voice: the least that is taken for a phrase of its own
TAIL_SPEECH_FRAMES = 3                # 90 ms: enough for the last word of a recording or of a phrase cut for length


@dataclass
class VadConfig:
    min_threshold: float = SPEECH_THRESHOLD  # absolute floor (~ -46 dBFS)
    noise_ratio: float = 3.0          # speech must be this much louder than the noise floor
    onset_frames: int = 2             # 60 ms of voice to start a phrase
    end_silence_frames: int = 12      # 360 ms pause ends a phrase
    min_speech_frames: int = 8        # ignore blips shorter than 240 ms
    preroll_frames: int = 10          # keep 300 ms before onset (soft consonants)
    tail_frames: int = 5              # keep 150 ms after the phrase
    soft_max_s: float = 6.0           # after this, cut at the next gap between words
    soft_cut_frames: int = 3          # ... a gap of 90 ms: a single quiet frame is a consonant inside a word
    hard_max_s: float = 10.0          # never send a phrase longer than this


class Segmenter:
    """Energy-based VAD with an adaptive noise floor. Emits phrases via callback."""

    def __init__(self, on_segment: Callable[[int, np.ndarray], None], cfg: VadConfig | None = None):
        self.on_segment = on_segment
        self.cfg = cfg or VadConfig()
        self._pending = np.zeros(0, dtype=np.int16)
        self._preroll: deque = deque(maxlen=self.cfg.preroll_frames)
        self._buf: list[np.ndarray] = []
        self._noise: float | None = None
        self._in_speech = False
        self._onset = 0
        self._silence = 0
        self._speech = 0
        self._idx = 0
        self.last_voice_time = 0.0     # wall clock of the last voiced frame (for end-of-speech detection)
        self._phrase_voice_time = 0.0  # last voiced frame of the phrase in progress
        self.emitted_voice_time = 0.0  # ...of the phrase just handed to on_segment
        self.voice_level = 0.0         # typical loudness of the user's own (close) speech, learned as they talk
        # A long phrase was cut and what is in the buffer now is its end. The end can be one short word
        # ("...to Tom."), so it does not have to be as long as a phrase that stands alone.
        self._continues = False
        self.emitted_continues = False  # ...true for the phrase just handed to on_segment

    @property
    def threshold(self) -> float:
        noise = self._noise if self._noise is not None else self.cfg.min_threshold
        return max(self.cfg.min_threshold, noise * self.cfg.noise_ratio)

    def feed(self, samples: np.ndarray) -> None:
        self._pending = np.concatenate([self._pending, samples.astype(np.int16)])
        n = self._pending.size // FRAME
        for i in range(n):
            self._frame(self._pending[i * FRAME:(i + 1) * FRAME])
        self._pending = self._pending[n * FRAME:]

    def _update_noise(self, rms: float) -> None:
        if self._noise is None:
            self._noise = min(rms, 0.02)
        elif rms < self._noise:
            self._noise = 0.8 * self._noise + 0.2 * rms          # fall fast
        elif rms < self._noise * 2:
            self._noise = 0.995 * self._noise + 0.005 * rms      # rise slowly

    def _frame(self, f: np.ndarray) -> None:
        rms = float(np.sqrt(np.mean((f.astype(np.float32) / 32768.0) ** 2)))
        voiced = rms > self.threshold
        c = self.cfg
        if voiced and rms >= 0.5 * self.voice_level:
            # learn the user's speaking level from their louder frames only
            self.voice_level = rms if not self.voice_level else 0.97 * self.voice_level + 0.03 * rms
        near = rms >= BACKGROUND_RATIO * self.voice_level
        if voiced and near and (self._in_speech or self._onset + 1 >= c.onset_frames):
            # background voices (much quieter than the user) don't keep the session listening
            self.last_voice_time = time.time()
            self._phrase_voice_time = self.last_voice_time
        if not self._in_speech:
            self._update_noise(rms)
            self._preroll.append(f)
            self._onset = self._onset + 1 if voiced else 0
            if self._onset >= c.onset_frames:
                self._in_speech = True
                self._buf = list(self._preroll)
                self._speech, self._silence = self._onset, 0
            return

        self._buf.append(f)
        if voiced:
            self._speech += 1
            self._silence = 0
        else:
            self._silence += 1
        dur = len(self._buf) * 0.03
        if self._silence >= c.end_silence_frames:
            if self._speech >= (TAIL_SPEECH_FRAMES if self._continues else c.min_speech_frames):
                self._emit(self._buf[: len(self._buf) - self._silence + c.tail_frames])
            self._reset()
        elif (dur >= c.soft_max_s and self._silence >= c.soft_cut_frames) or dur >= c.hard_max_s:
            # long run-on speech: cut here and keep listening seamlessly
            self._emit(self._buf)
            self._buf, self._speech, self._silence = [], 0, 0
            self._continues = True

    def _reset(self) -> None:
        self._in_speech = False
        self._onset = 0
        self._buf = []
        self._speech = self._silence = 0
        self._continues = False
        self._preroll.clear()

    @property
    def speaking_time(self) -> float:
        """Last voiced frame of a phrase still in progress that is long enough to be speech; else 0."""
        if self._in_speech and self._speech >= self.cfg.min_speech_frames:
            return self._phrase_voice_time
        return 0.0

    @property
    def in_speech(self) -> bool:
        return self._in_speech

    def _emit(self, frames: list[np.ndarray]) -> None:
        if not frames:
            return
        self.emitted_voice_time = self._phrase_voice_time or time.time()
        self.emitted_continues = self._continues
        self.on_segment(self._idx, np.concatenate(frames))
        self._idx += 1

    def flush(self) -> None:
        """End of recording: emit whatever phrase is in progress."""
        if self._pending.size:
            self._frame(np.pad(self._pending, (0, FRAME - self._pending.size)))
            self._pending = np.zeros(0, dtype=np.int16)
        if self._in_speech and self._speech >= TAIL_SPEECH_FRAMES:
            end = len(self._buf) - max(0, self._silence - self.cfg.tail_frames)
            self._emit(self._buf[:end])
        self._reset()


def speech_level(samples: np.ndarray, threshold: float = SPEECH_THRESHOLD * 2) -> float:
    """Typical loudness of the voiced part of a phrase (median RMS of voiced 30 ms frames)."""
    n = samples.size // FRAME
    if n == 0:
        return 0.0
    frames = samples[: n * FRAME].astype(np.float32).reshape(n, FRAME) / 32768.0
    rms = np.sqrt((frames ** 2).mean(axis=1))
    voiced = rms[rms > threshold]
    return float(np.median(voiced)) if voiced.size else 0.0


def _looks_like_speech(samples: np.ndarray, threshold: float = SPEECH_THRESHOLD * 2,
                       min_voiced: int = MIN_VOICED_FRAMES) -> bool:
    """Reject phrases that are mostly low-level noise (a common source of Whisper hallucinations)."""
    n = samples.size // FRAME
    if n == 0:
        return False
    frames = samples[: n * FRAME].astype(np.float32).reshape(n, FRAME) / 32768.0
    rms = np.sqrt((frames ** 2).mean(axis=1))
    voiced = (rms > threshold).sum()
    return voiced >= min_voiced and voiced / n >= 0.2


@dataclass
class SegmentResult:
    idx: int
    seconds: float
    text: str = ""
    error: str | None = None
    ms: int = 0
    done: bool = False


@dataclass
class SessionResult:
    text: str
    segments: list[SegmentResult] = field(default_factory=list)
    failed: bool = False
    typed_live: str = ""


class LiveSession:
    """One dictation: segment audio as it arrives and transcribe phrases concurrently."""

    def __init__(self, transcribe: Callable[[bytes], str],
                 on_update: Callable[[str], None] | None = None,
                 on_ordered_segment: Callable[[int, str], None] | None = None,
                 workers: int = 3, vad: VadConfig | None = None):
        self.transcribe = transcribe
        self.on_update = on_update or (lambda text: None)
        self.on_ordered_segment = on_ordered_segment
        self.pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="stt")
        self.segmenter = Segmenter(self._on_segment, vad)
        self.results: dict[int, SegmentResult] = {}
        self.futures: dict[int, Future] = {}
        self._q: queue.Queue[np.ndarray | None] = queue.Queue()
        self._lock = threading.Lock()
        self._deliver_lock = threading.Lock()
        self._next_ordered = 0
        self._cancelled = False
        self.typed: list[str] = []     # pieces already typed while the user speaks (the controller fills it)
        self.clip: dict = {}           # the user's clipboard while live typing borrows it (the controller's)
        self._loudest = 0.0            # loudest phrase so far = the user's own voice
        self._accepted_voice = 0.0     # when the last phrase accepted as real speech ended
        self._worker = threading.Thread(target=logs.carry(self._run), name="vad", daemon=True)
        self._worker.start()

    # called from the audio callback: must be cheap
    def feed(self, samples: np.ndarray) -> None:
        self._q.put(samples)

    def _run(self) -> None:
        while True:
            item = self._q.get()
            if item is None:
                self.segmenter.flush()
                return
            try:
                self.segmenter.feed(item)
            except Exception:
                log.exception("segmenter failed")

    def _on_segment(self, idx: int, samples: np.ndarray) -> None:
        if self._cancelled:
            return
        # the end of a phrase that was cut for length may be a single short word
        tail = self.segmenter.emitted_continues
        if not _looks_like_speech(samples, min_voiced=TAIL_SPEECH_FRAMES if tail else MIN_VOICED_FRAMES):
            log.info("segment %d skipped: too little voiced audio (background noise)", idx)
            return
        level = speech_level(samples)
        if self._loudest and level < BACKGROUND_RATIO * self._loudest:
            log.info("segment %d skipped: much quieter than your voice (background voices)", idx)
            return
        self._loudest = max(self._loudest, level)
        self._accepted_voice = max(self._accepted_voice, self.segmenter.emitted_voice_time)
        res = SegmentResult(idx=idx, seconds=round(samples.size / SAMPLE_RATE, 2))
        with self._lock:
            self.results[idx] = res
            self.futures[idx] = self.pool.submit(logs.carry(self._stt), res, samples)

    def _stt(self, res: SegmentResult, samples: np.ndarray) -> None:
        t0 = time.perf_counter()
        try:
            text = hygiene.strip_noise_phrases(self.transcribe(to_wav(samples)) or "")
            if res.seconds < 2.0 and hygiene.is_hallucination(text):
                text = ""
            why = hygiene.implausible_speech(text, res.seconds)
            if why:
                log.info("segment %d dropped as invented: %s: %s", res.idx, why, said(text))
                text = ""
            res.text = text
        except Exception as e:  # recorded; caller decides on fallback
            res.error = str(e)
            log.warning("segment %d stt failed: %s", res.idx, e)
        res.ms = int((time.perf_counter() - t0) * 1000)
        res.done = True
        log.info("segment %d (%.1fs audio) -> %dms: %s", res.idx, res.seconds, res.ms, said(res.text))
        if self._cancelled:
            return
        self.on_update(self.text_so_far())
        self._deliver_ordered()

    def _deliver_ordered(self) -> None:
        if not self.on_ordered_segment:
            return
        # A dedicated lock keeps delivery strictly in order across STT workers
        # without blocking the VAD thread while text is being typed.
        with self._deliver_lock:
            while True:
                with self._lock:
                    r = self.results.get(self._next_ordered)
                    if r is None or not r.done:
                        return
                    self._next_ordered += 1
                if r.text and not r.error:
                    self.on_ordered_segment(r.idx, r.text)

    @property
    def last_voice(self) -> float:
        """When speech (not background noise) was last heard, as time.time(); 0 if never.

        A sound only counts once it has lasted like speech, and a phrase that turns out to be noise (a door,
        typing, a cough) is forgotten again, so it can't keep the session listening."""
        return max(self._accepted_voice, self.segmenter.speaking_time)

    def idle(self) -> bool:
        """Nothing being spoken and nothing still being transcribed: the transcript so far is complete."""
        with self._lock:
            pending = any(not r.done for r in self.results.values())
        return not pending and not self.segmenter.in_speech and self._q.empty()

    def segment_texts(self) -> list:
        with self._lock:
            return [self.results[i].text for i in sorted(self.results) if self.results[i].done and self.results[i].text]

    def text_so_far(self) -> str:
        """Transcript of the in-order prefix of finished phrases (never shows words out of order)."""
        parts = []
        with self._lock:
            i = 0
            while i in self.results and self.results[i].done:
                if self.results[i].text:
                    parts.append(self.results[i].text)
                i += 1
        return " ".join(parts)

    def finish(self, timeout: float = 60.0) -> SessionResult:
        """Stop feeding, flush the last phrase and wait for all transcriptions."""
        self._q.put(None)
        self._worker.join(timeout=5)
        with self._lock:
            futures = list(self.futures.values())
        wait(futures, timeout=timeout)
        self._deliver_ordered()
        self.pool.shutdown(wait=False)
        with self._lock:
            segs = [self.results[i] for i in sorted(self.results)]
        failed = any(s.error or not s.done for s in segs)
        return SessionResult(text=" ".join(s.text for s in segs if s.text), segments=segs, failed=failed)

    def cancel(self) -> None:
        self._cancelled = True
        self._q.put(None)
        self.pool.shutdown(wait=False, cancel_futures=True)
