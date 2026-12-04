"""Audio helpers for voices: decode cloud audio, resample, split text into sentence chunks, run a lookahead
pipeline of synthesis jobs (playback starts as soon as the first chunk is ready)."""

from __future__ import annotations

import io
import re
import struct
from collections.abc import Callable, Sequence
from concurrent.futures import Future, ThreadPoolExecutor, wait

import numpy as np

from parrot import logs

CLOUD_VOICES = ("alloy", "ash", "ballad", "coral", "echo", "fable", "nova", "onyx", "sage", "shimmer")
GEMINI_VOICES = ("Kore", "Puck", "Zephyr", "Charon", "Fenrir", "Leda", "Orus", "Aoede", "Callirrhoe", "Autonoe",
                 "Enceladus", "Iapetus", "Umbriel", "Algieba", "Despina", "Erinome", "Algenib", "Rasalgethi",
                 "Laomedeia", "Achernar", "Alnilam", "Schedar", "Gacrux", "Pulcherrima", "Achird", "Zubenelgenubi",
                 "Vindemiatrix", "Sadachbia", "Sadaltager", "Sulafat")
XAI_VOICES = ("eve", "ara", "rex", "sal", "leo")
# OpenAI itself reads aloud with its Realtime models, which have their own set: three of the classic names are
# gone and three are new. Other servers that speak OpenAI's /audio/speech keep the classic names above.
OPENAI_VOICES = ("alloy", "ash", "ballad", "coral", "echo", "sage", "shimmer", "verse", "marin", "cedar")
_VOICES = {"gemini": GEMINI_VOICES, "xai": XAI_VOICES, "openai": OPENAI_VOICES}   # others: the classic names
# A voice saved for one provider still speaks on another: its closest counterpart by character, keyed by the
# OpenAI name.
_COUNTERPARTS = {
    "gemini": {"alloy": "Kore", "ash": "Charon", "ballad": "Orus", "coral": "Aoede", "echo": "Puck",
               "fable": "Leda", "nova": "Zephyr", "onyx": "Fenrir", "sage": "Achird", "shimmer": "Sulafat"},
    "xai": {"alloy": "eve", "ash": "rex", "ballad": "sal", "coral": "ara", "echo": "leo", "fable": "ara",
            "nova": "eve", "onyx": "rex", "sage": "sal", "shimmer": "ara"},
    "openai": {**{n: n for n in OPENAI_VOICES if n in CLOUD_VOICES}, "fable": "ballad", "nova": "marin",
               "onyx": "cedar"},
}


def voices_for(provider: str) -> tuple:
    """The voice names a provider's read-aloud models accept."""
    return _VOICES.get(provider, CLOUD_VOICES)


def _openai_name(voice: str | None) -> str:
    """The OpenAI voice closest to a saved voice of any provider ("" when unknown)."""
    if voice in CLOUD_VOICES:
        return voice or ""
    for table in _COUNTERPARTS.values():
        for openai_name, theirs in table.items():
            if theirs == voice and openai_name != voice:
                return openai_name
    return ""


def voice_for(provider: str, saved: str | None) -> str:
    """The saved voice if this provider has it, else its closest counterpart, else the provider's first voice."""
    names = voices_for(provider)
    if saved in names:
        return saved
    common = _openai_name(saved)
    if provider in _COUNTERPARTS:
        return _COUNTERPARTS[provider].get(common, names[0])
    return common or names[0]


DEFAULT_SAMPLE_RATE = 24000          # OpenAI TTS output rate (also what "pcm" is)


class AudioDecodeError(Exception):
    """Audio bytes from a cloud voice couldn't be decoded."""


# --------------------------------------------------------------------------- decoding

def _decode_wav(data: bytes) -> tuple[np.ndarray, int]:
    """Tolerant RIFF/WAVE parser (streamed WAVs carry bogus 0xFFFFFFFF sizes)."""
    if len(data) < 12 or data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise AudioDecodeError("Cloud voice returned an invalid WAV file.")
    pos, fmt = 12, None
    while pos + 8 <= len(data):
        cid, size = data[pos:pos + 4], struct.unpack("<I", data[pos + 4:pos + 8])[0]
        body = pos + 8
        if cid == b"fmt ":
            fmt = struct.unpack("<HHIIHH", data[body:body + 16])
        elif cid == b"data":
            if fmt is None:
                break
            tag, channels, rate, _, _, bits = fmt
            end = len(data) if size in (0, 0xFFFFFFFF) or body + size > len(data) else body + size
            raw = data[body:end]
            if tag == 3 and bits == 32:
                pcm = np.frombuffer(raw[:len(raw) // 4 * 4], "<f4")
                pcm = (np.clip(pcm, -1, 1) * 32767).astype(np.int16)
            elif tag in (1, 0xFFFE) and bits == 16:
                pcm = np.frombuffer(raw[:len(raw) // 2 * 2], "<i2").astype(np.int16)
            else:
                raise AudioDecodeError(f"Unsupported WAV encoding (format {tag}, {bits} bit).")
            return _mono(pcm, channels), int(rate)
        pos = body + size + (size & 1)
    raise AudioDecodeError("Cloud voice returned a WAV file without audio data.")


def _mono(pcm: np.ndarray, channels: int) -> np.ndarray:
    if channels > 1:
        pcm = pcm[:pcm.size // channels * channels].reshape(-1, channels).mean(axis=1).astype(np.int16)
    return pcm


def _decode_soundfile(data: bytes) -> tuple[np.ndarray, int]:
    try:
        import soundfile as sf
    except Exception as e:
        raise AudioDecodeError(f"Can't decode compressed audio (soundfile unavailable: {e}).") from e
    try:
        pcm, rate = sf.read(io.BytesIO(data), dtype="int16", always_2d=True)
    except Exception as e:
        raise AudioDecodeError(f"Can't decode the cloud audio: {e}") from e
    return _mono(np.ascontiguousarray(pcm).reshape(-1), pcm.shape[1]), int(rate)


def decode_audio(data: bytes, mime: str = "") -> tuple[np.ndarray, int]:
    """Audio bytes (WAV, raw 24 kHz PCM, MP3, FLAC, Ogg/Opus) -> (int16 mono samples, sample rate)."""
    if not data:
        raise AudioDecodeError("Cloud voice returned empty audio.")
    mime = (mime or "").lower()
    if data[:4] == b"RIFF":
        return _decode_wav(data)
    if "pcm" in mime or "l16" in mime:
        return np.frombuffer(data[:len(data) // 2 * 2], "<i2").astype(np.int16), DEFAULT_SAMPLE_RATE
    return _decode_soundfile(data)            # mp3 (ID3 / 0xFFEx sync), fLaC, OggS ...


def resample(pcm: np.ndarray, rate: int, target: int) -> np.ndarray:
    """Linear-interpolation resampling (good enough for speech; rates normally already match)."""
    if rate == target or pcm.size == 0:
        return pcm
    n = max(1, int(round(pcm.size * target / rate)))
    x = np.linspace(0, pcm.size - 1, n)
    return np.interp(x, np.arange(pcm.size), pcm.astype(np.float32)).astype(np.int16)


# --------------------------------------------------------------------------- chunking

# Latin-style ends need a following space; CJK full-width ends do not (Chinese has no spaces).
_SENT_END = re.compile(r"(?<=[.!?।۔؟])[\"')\]”’]*\s+|(?<=[。！？])[”’」』)]*\s*")


def chunk_text(text: str, max_len: int = 240, first_min: int = 40, first_max: int = 160) -> list[str]:
    """Sentence chunks for pipelined cloud synthesis.

    Every request costs ~3 s whatever its length, so the first chunk is one
    sentence (fast first audio) - but a very short opener ("Hi!") is joined with
    the next sentence so its audio doesn't end before chunk two arrives. Later
    sentences are grouped up to ``max_len`` characters.
    """
    pieces: list[str] = []
    for s in (x.strip() for x in _SENT_END.split(text or "")):
        while len(s) > max_len:                     # very long sentence: split at a comma/space
            cut = max(s.rfind(", ", 0, max_len - 1), s.rfind(" ", 0, max_len - 1),
                      s.rfind("，", 0, max_len - 1), s.rfind("،", 0, max_len - 1)) + 1
            cut = cut if cut > 40 else max_len
            pieces.append(s[:cut].strip())
            s = s[cut:].strip()
        if s:
            pieces.append(s)
    chunks: list[str] = []
    for p in pieces:
        if not chunks:
            chunks.append(p)
        elif len(chunks) == 1:
            if len(chunks[0]) < first_min and len(chunks[0]) + len(p) + 1 <= first_max:
                chunks[0] += " " + p
            else:
                chunks.append(p)
        elif len(chunks[-1]) + len(p) + 1 <= max_len:
            chunks[-1] += " " + p
        else:
            chunks.append(p)
    return chunks


class Pipeline:
    """Run ``fn(item)`` for a sequence of items in parallel (at most ``lookahead`` ahead), results in order.

    ``get(i)`` waits for item *i* (while checking ``cancelled()``) and re-raises its exception.
    """

    def __init__(self, fn: Callable, items: Sequence, executor: ThreadPoolExecutor, lookahead: int = 3):
        self.fn, self.items, self.executor = fn, list(items), executor
        self.lookahead = max(1, lookahead)
        self.futures: list[Future] = []
        self._fill(0)

    def _fill(self, i: int):
        while len(self.futures) < min(len(self.items), i + self.lookahead):
            self.futures.append(self.executor.submit(logs.carry(self.fn), self.items[len(self.futures)]))

    def __len__(self):
        return len(self.items)

    def get(self, i: int, cancelled: Callable[[], bool] = lambda: False, poll: float = 0.05):
        """Result of item i, or None if ``cancelled()`` became true while waiting."""
        self._fill(i + 1)
        fut = self.futures[i]
        while True:
            if cancelled():
                return None
            if not fut.done():
                wait([fut], timeout=poll)
                continue
            self._fill(i + 1)                      # keep `lookahead` requests in flight
            return fut.result()                    # its own error too, a TimeoutError included

    def cancel(self):
        for f in self.futures:
            f.cancel()
