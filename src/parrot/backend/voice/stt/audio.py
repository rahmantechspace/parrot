"""Microphone capture and audio cues."""

import io
import logging
import threading
import time
import wave

import numpy as np
import sounddevice as sd

log = logging.getLogger(__name__)

SAMPLE_RATE = 16000


CLOSE_WAIT_S = 0.7        # how long a session waits for the microphone to stop


class Recorder:
    def __init__(self, device=None):
        self.device = device
        self._chunks = []
        self._stream = None
        self._lock = threading.Lock()
        self.level = 0.0  # 0..1 smoothed, for the overlay meter
        self.peak_rms = 0.0
        self.on_block = None  # optional streaming consumer (must be cheap)
        self.last_voice = 0.0  # wall-clock time speech was last heard (for auto-stop)

    def _callback(self, indata, frames, time_info, status):
        mono = indata[:, 0].copy()
        with self._lock:
            self._chunks.append(mono)
        consumer = self.on_block
        if consumer is not None:
            consumer(mono)
        rms = float(np.sqrt(np.mean(mono.astype(np.float32) ** 2)) / 32768.0)
        self.peak_rms = max(self.peak_rms, rms)
        if rms > SPEECH_THRESHOLD * 2:
            self.last_voice = time.time()
        target = min(1.0, rms * 12)
        self.level = self.level * 0.6 + target * 0.4

    def start(self, on_block=None):
        self.stop()
        with self._lock:
            self._chunks = []
        self.on_block = on_block
        self.level = 0.0
        self.peak_rms = 0.0
        self.last_voice = 0.0
        self._stream = sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="int16",
                                      device=input_device(self.device), callback=self._callback, blocksize=800)
        self._stream.start()

    def snapshot(self) -> np.ndarray:
        """Everything recorded so far (a copy), without stopping."""
        with self._lock:
            chunks = list(self._chunks)
        return np.concatenate(chunks).reshape(-1) if chunks else np.zeros(0, dtype=np.int16)

    def stop(self) -> np.ndarray:
        stream, self._stream = self._stream, None
        if stream is not None:
            self._close(stream)
        self.on_block = None
        self.level = 0.0
        with self._lock:
            if not self._chunks:
                return np.zeros(0, dtype=np.int16)
            return np.concatenate(self._chunks)

    @staticmethod
    def _close(stream) -> None:
        """Stop and close the microphone stream, waiting only a moment for it.

        The system's "stop" waits for the audio device, and now and then the device never answers (seen on
        macOS on 5 Dec: it waited for ever). That call sat on the one thread that handles the shortcut, so
        Parrot looked frozen: no text, and every further press was queued behind it. Now it runs beside the
        session: normally it is done in a few milliseconds and the last audio blocks are in; if it is not,
        the session goes on with what was recorded and the stream is left to finish by itself."""
        def run():
            for step in (stream.stop, stream.close):                 # stop drains the final callback blocks
                try:
                    step()
                except Exception:                                    # a failed stop must not leave it open
                    log.debug("closing the microphone stream failed", exc_info=True)
        closer = threading.Thread(target=run, name="mic-close", daemon=True)
        closer.start()
        closer.join(CLOSE_WAIT_S)
        if closer.is_alive():
            log.warning("the microphone did not stop within %.1fs; going on with what was recorded", CLOSE_WAIT_S)

    @property
    def active(self) -> bool:
        return self._stream is not None


# One speech threshold for the whole app (~ -46 dBFS). OS mic noise suppression
# makes silence nearly digital zero, while soft speech at arm's length is ~0.005-0.01.
SPEECH_THRESHOLD = 0.005


def trim_silence(samples: np.ndarray, threshold: float = SPEECH_THRESHOLD, pad_s: float = 0.25) -> np.ndarray:
    if samples.size == 0:
        return samples
    win = int(SAMPLE_RATE * 0.03)
    n = samples.size // win
    if n == 0:
        return samples
    frames = samples[: n * win].astype(np.float32).reshape(n, win) / 32768.0
    rms = np.sqrt((frames ** 2).mean(axis=1))
    voiced = np.where(rms > threshold)[0]
    if voiced.size == 0:
        return samples[:0]
    pad = int(pad_s * SAMPLE_RATE)
    start = max(0, voiced[0] * win - pad)
    end = min(samples.size, (voiced[-1] + 1) * win + pad)
    return samples[start:end]


def has_speech(samples: np.ndarray, threshold: float = SPEECH_THRESHOLD, min_voiced_s: float = 0.2) -> bool:
    win = int(SAMPLE_RATE * 0.03)
    n = samples.size // win
    if n == 0:
        return False
    frames = samples[: n * win].astype(np.float32).reshape(n, win) / 32768.0
    rms = np.sqrt((frames ** 2).mean(axis=1))
    return (rms > threshold).sum() * 0.03 >= min_voiced_s


def to_wav(samples: np.ndarray, rate: int = SAMPLE_RATE) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(samples.astype(np.int16).tobytes())
    return buf.getvalue()


def _tone(freqs, dur=0.07, vol=0.18):
    out = []
    for f in freqs:
        t = np.linspace(0, dur, int(44100 * dur), False)
        env = np.minimum(1, np.minimum(t / 0.008, (dur - t) / 0.03))
        out.append(np.sin(2 * np.pi * f * t) * env * vol)
    return np.concatenate(out).astype(np.float32)


_CUES = {
    "start": _tone([880, 1320]),
    "stop": _tone([1320, 880]),
    "error": _tone([330, 262], dur=0.12),
    "learn": _tone([988, 1319, 1568], dur=0.06),
}


def _chime(freqs, dur=0.16, vol=0.10, gap=0.035):
    """Soft marimba-like notes: a sine plus a quiet octave, fast attack, gentle ring-out."""
    out = []
    for f in freqs:
        t = np.linspace(0, dur, int(44100 * dur), False)
        env = np.minimum(1, t / 0.004) * np.exp(-t * 18)
        out.append((np.sin(2 * np.pi * f * t) + 0.25 * np.sin(4 * np.pi * f * t)) * env * vol)
        out.append(np.zeros(int(44100 * gap)))
    return np.concatenate(out).astype(np.float32)


_SOFT = {
    "start": _chime([659, 880]),
    "stop": _chime([880, 659]),
    "done": _chime([523, 659, 784]),
    "error": _chime([392, 311], dur=0.22),
    "learn": _chime([784, 988, 1175]),
}

# Settings value -> label (order = the Settings list)
SOUND_STYLES = {"chirps": "Parrot chirps", "classic": "Classic beeps", "soft": "Soft chimes", "off": "Off"}


def play_cue(name: str, style: str = "tones"):
    data = _CUES.get(name)
    if style in ("parrot", "chirps"):
        from parrot.backend.voice.tts.expressive import CHIRPS
        data = CHIRPS.get(name, data)
    elif style == "soft":
        data = _SOFT.get(name, data)
    elif name == "done":
        data = None                     # the classic set never had a "done" sound
    if data is None:
        return
    try:
        sd.play(data, 44100, blocking=False)
    except Exception:
        log.debug("could not play the cue sound", exc_info=True)


def input_device(saved) -> int | None:
    """The device number to open for the saved microphone choice: its name looked up among the microphones
    there are now. None (the system's default) when nothing was chosen or the chosen one is not plugged in.
    A number (how earlier versions saved the choice) is used only while it still names a microphone."""
    if saved is None:
        return None
    found = list_input_devices()
    if isinstance(saved, int):
        return saved if any(idx == saved for idx, _name in found) else None
    return next((idx for idx, name in found if name == saved), None)


def list_input_devices():
    """[(device index, name)] of microphones, one entry per device on the system's preferred audio API."""
    out = []
    try:
        apis = sd.query_hostapis()
        # Windows lists every mic once per audio API: keep MME (always present, widest compatibility).
        preferred = next((i for i, a in enumerate(apis) if a["name"] == "MME"), None)
        seen = set()
        for i, d in enumerate(sd.query_devices()):
            if d["max_input_channels"] <= 0 or (preferred is not None and d["hostapi"] != preferred):
                continue
            if d["name"] in seen:
                continue
            seen.add(d["name"])
            out.append((i, d["name"]))
    except Exception:
        log.debug("listing the microphones failed", exc_info=True)
    return out
