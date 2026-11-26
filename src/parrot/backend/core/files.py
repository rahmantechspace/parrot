"""Transcribe an audio/video file dropped on the parrot.

Decoding: WAV/FLAC/OGG/MP3 with soundfile; anything else (m4a, mp4, mov, webm...) through ffmpeg when it is
installed, or macOS's built-in `afconvert`. The audio is cut into ~40 s pieces at quiet moments and the
pieces are transcribed in parallel through the AI router, so a long recording finishes quickly.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from parrot.backend.voice.stt.audio import SAMPLE_RATE, to_wav

log = logging.getLogger(__name__)

AUDIO_EXT = {".wav", ".mp3", ".m4a", ".aac", ".flac", ".ogg", ".oga", ".opus", ".wma", ".aiff", ".aif", ".caf",
             ".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi", ".amr", ".3gp"}
MAX_SECONDS = 3 * 3600
PIECE_S = 40.0


class FileError(Exception):
    pass


def is_media(path: str) -> bool:
    return os.path.splitext(path)[1].lower() in AUDIO_EXT


def _resample(x: np.ndarray, rate: int) -> np.ndarray:
    if rate == SAMPLE_RATE or x.size == 0:
        return x
    n = int(round(x.size * SAMPLE_RATE / rate))
    return np.interp(np.linspace(0, x.size - 1, n), np.arange(x.size), x).astype(np.float32)


def load_audio(path: str) -> np.ndarray:
    """-> int16 mono samples at 16 kHz."""
    try:
        import soundfile as sf
        data, rate = sf.read(path, dtype="float32", always_2d=True)
        mono = data.mean(axis=1)
        return (np.clip(_resample(mono, rate), -1, 1) * 32767).astype(np.int16)
    except Exception as e:
        log.info("soundfile couldn't read %s (%s); converting", os.path.basename(path), e)
    fd, wav = tempfile.mkstemp(suffix=".wav", prefix="parrot-file-")
    os.close(fd)
    try:
        ffmpeg = shutil.which("ffmpeg")
        if ffmpeg:
            cmd = [ffmpeg, "-y", "-loglevel", "error", "-i", path, "-ac", "1", "-ar", str(SAMPLE_RATE), wav]
        elif sys.platform == "darwin":
            cmd = ["/usr/bin/afconvert", "-f", "WAVE", "-d", f"LEI16@{SAMPLE_RATE}", "-c", "1", path, wav]
        else:
            raise FileError("This file type needs ffmpeg. Install ffmpeg, or use WAV / MP3 / FLAC.")
        r = subprocess.run(cmd, capture_output=True, timeout=600)
        if r.returncode != 0:
            raise FileError("Couldn't read the audio in that file.")
        import soundfile as sf
        data, rate = sf.read(wav, dtype="int16", always_2d=True)
        return data[:, 0].copy() if rate == SAMPLE_RATE else \
            (np.clip(_resample(data[:, 0].astype(np.float32) / 32768, rate), -1, 1) * 32767).astype(np.int16)
    finally:
        try:
            os.remove(wav)
        except OSError:
            pass


def split_quiet(samples: np.ndarray, piece_s: float = PIECE_S) -> list[np.ndarray]:
    """Cut into ~piece_s pieces, each ending at the quietest 100 ms in its last 8 seconds."""
    n = samples.size
    step = int(piece_s * SAMPLE_RATE)
    win = int(0.1 * SAMPLE_RATE)
    out, start = [], 0
    while start < n:
        end = min(n, start + step)
        if end < n:
            lo = max(start + step // 2, end - 8 * SAMPLE_RATE)
            seg = samples[lo:end].astype(np.float32)
            k = seg.size // win
            if k > 1:
                rms = np.sqrt((seg[:k * win].reshape(k, win) ** 2).mean(axis=1))
                end = lo + int(np.argmin(rms)) * win + win // 2
        out.append(samples[start:end])
        start = end
    return out


def transcribe_file(path: str, router, language_hint: str | None = None, language_codes=None,
                    progress: Callable[[float], None] | None = None) -> str:
    samples = load_audio(path)
    seconds = samples.size / SAMPLE_RATE
    if seconds < 0.3:
        raise FileError("That file has no audio.")
    if seconds > MAX_SECONDS:
        raise FileError("That recording is longer than 3 hours. Split it into parts first.")
    pieces = split_quiet(samples)
    done = [0]
    results: list[str] = [""] * len(pieces)

    def work(i):
        from parrot.backend.voice.stt.audio import has_speech
        if not has_speech(pieces[i], min_voiced_s=0.3):
            text = ""
        else:
            text = router.transcribe(to_wav(pieces[i]), language_hint, language_codes, timeout=90)
        results[i] = text.strip()
        done[0] += 1
        if progress:
            try:
                progress(done[0] / len(pieces))
            except Exception:
                log.debug("the progress callback failed", exc_info=True)

    with ThreadPoolExecutor(max_workers=3, thread_name_prefix="file-stt") as pool:
        list(pool.map(work, range(len(pieces))))
    return "\n\n".join(t for t in results if t)


SUMMARY_SYSTEM = ("Summarize this transcript for the person who recorded it: a one-line gist, then the key points "
                  "as '- ' bullets, then any action items as '- [ ] ' lines (with owner and date if said). Use the "
                  "transcript's language. No headings.")
