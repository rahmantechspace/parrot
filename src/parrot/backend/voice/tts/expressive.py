"""The parrot's personality: how it SPEAKS (pauses, pace, a well-placed "hmm") and how it SOUNDS (chirps).

Speech
    script(answer, mood) turns an answer into "beats": short phrases, each with the pause after it and a
    pace. A beat is one cloud request (the cloud voice client caches repeats, so "Hmm..." is free after
    the first time). Human touches are rationed - at most ONE per answer, chosen by the situation:
        answer   "Hmm...", "Okay, so...", "Let me see..."  (about half the time, never on tiny answers)
        unsure   "Umm..."                              (only when the answer itself hedges)
        playful  "Haha," (the user laughed/joked), "Aww," (thanks), "Hey!" (hello)
        oops     "Oops..."                             (something went wrong)
    The first sentence (the actual answer) is spoken a little slower; number-heavy beats too.

    These touches only ever go into the spoken audio - never into text typed into an app.

Pace
    The cloud voice has no speed control, so stretch() slows or quickens a beat locally (WSOLA:
    time-stretch without changing the pitch). Kept within 0.88-1.08 so it still sounds natural.

Chirps
    Tiny synthesized parrot sounds (no files, no network) that replace the beeps: a curious rising
    chirp when listening starts, a soft click when it stops, a happy trill when a job is done, an
    "uh-oh" on errors. mic_busy_elsewhere() lets the caller stay quiet while Teams etc. use the mic.
"""
from __future__ import annotations

import logging
import random
import re
from dataclasses import dataclass

import numpy as np

log = logging.getLogger(__name__)


# ============================================================================ speech script
@dataclass
class Beat:
    text: str
    pause_ms: int = 350        # silence after this beat
    pace: float = 1.0          # < 1 slower, > 1 faster (applied locally with stretch())


OPENERS = ("Hmm...", "Okay, so...", "Let me see...", "Right,")
_UNSURE = re.compile(r"\b(?:not sure|not certain|might|maybe|perhaps|probably|it depends|i think|i don'?t know|"
                     r"can'?t tell|hard to say|unclear)\b", re.I)
_OOPS = re.compile(r"^(?:sorry|unfortunately|i can'?t|i couldn'?t|i'?m unable|oops)\b", re.I)
_LAUGH = re.compile(r"\b(?:haha+|hehe+|lol|lmao|rofl|joke|joking|funny|kidding)\b|😂|🤣", re.I)
_THANKS = re.compile(r"\b(?:thanks?|thank you|thx|shukriya|dhanyavaad|dhanyavadalu|nandri|merci|danke|dzi[eę]kuj[eę]|"
                     r"gracias|спасибо|дякую)\b", re.I)
_HELLO = re.compile(r"^\W*(?:hi|hello|hey|good (?:morning|afternoon|evening)|namaste|hola|bonjour|cześć|привіт|привет)\b",
                    re.I)
_ALREADY_WARM = re.compile(r"^\W*(?:sure|okay|ok|hmm+|umm+|well|yes|yeah|no|oh|aww|haha|hey|hi|hello|oops|right|so)\b",
                           re.I)
_NUMBERS = re.compile(r"\d[\d,.]*")


def mood_for(question: str, answer: str) -> str:
    q, a = question or "", answer or ""
    if _LAUGH.search(q) or _THANKS.search(q) or _HELLO.search(q):
        return "playful"
    if _OOPS.search(a.strip()):
        return "oops"
    if _UNSURE.search(a):
        return "unsure"
    return "answer"


def _sentences(text: str) -> list[str]:
    out = []
    for line in (ln.strip() for ln in (text or "").splitlines()):
        if not line:
            continue
        line = re.sub(r"^[-*•]\s+|^\d+[.)]\s+", "", line)
        out += [s.strip() for s in re.split(r"(?<=[.!?…])\s+", line) if s.strip()]
    return out


def _split_long(sentence: str, max_words: int = 18) -> list[str]:
    """A long sentence gets a breath at a comma / 'and' / 'but' near the middle."""
    words = sentence.split()
    if len(words) <= max_words:
        return [sentence]
    mid = len(words) // 2
    best = None
    for i, w in enumerate(words[:-3]):
        if i < 4:
            continue
        if w.endswith((",", ";", ":")) or words[i + 1].lower() in ("and", "but", "so", "because", "which", "while"):
            if best is None or abs(i - mid) < abs(best - mid):
                best = i
    if best is None:
        return [sentence]
    return [" ".join(words[:best + 1]).rstrip(",;:"), " ".join(words[best + 1:])]


def _playful_opener(question: str, rng: random.Random) -> str | None:
    if _LAUGH.search(question or ""):
        return "Haha,"
    if _THANKS.search(question or ""):
        return rng.choice(("Aww,", "Oh,"))
    if _HELLO.search(question or ""):
        return "Hey!"
    return None


def script(answer: str, question: str = "", expressive: bool = True,
           rng: random.Random | None = None) -> list[Beat]:
    """Answer text (already cleaned for speech) -> beats with natural pauses, pace and at most one touch."""
    rng = rng or random.Random()
    sentences = _sentences(answer)
    if not sentences:
        return []
    beats: list[Beat] = []
    mood = mood_for(question, answer)
    words = len((answer or "").split())
    opener = None
    if expressive and not _ALREADY_WARM.search(answer or ""):
        if mood == "playful":
            opener = _playful_opener(question, rng)
        elif mood == "oops":
            opener = "Oops..."
        elif mood == "unsure" and rng.random() < 0.7:
            opener = "Umm..."
        elif mood == "answer" and words >= 8 and rng.random() < 0.45:
            opener = rng.choice(OPENERS)
    if opener:
        slow = opener.endswith("...")
        beats.append(Beat(opener, pause_ms=rng.randint(380, 560) if slow else rng.randint(160, 260),
                          pace=0.92 if slow else 1.0))
    sentence_pause = (380, 520) if expressive else (240, 320)
    for i, sentence in enumerate(sentences):
        parts = _split_long(sentence)
        for j, part in enumerate(parts):
            last_part = j == len(parts) - 1
            if last_part:
                pause = rng.randint(*sentence_pause)
                if part.endswith("?"):
                    pause += 90
            else:
                pause = rng.randint(160, 240)                 # a breath mid-sentence
            pace = 1.0
            if expressive and i == 0:
                pace = 0.94                                  # the actual answer: a touch slower
            if len(_NUMBERS.findall(part)) >= 2:
                pace = min(pace, 0.9)                        # numbers: slower, so they land
            beats.append(Beat(part, pause_ms=pause, pace=pace))
    beats[-1].pause_ms = 0
    return beats


def plain_text(beats: list[Beat]) -> str:
    return " ".join(b.text for b in beats)


# ============================================================================ pace (time-stretch)
def stretch(pcm: np.ndarray, pace: float, rate: int = 16000) -> np.ndarray:
    """Change speaking speed without changing pitch (WSOLA). pace < 1 = slower. int16 in, int16 out."""
    pace = float(max(0.88, min(1.08, pace)))
    if abs(pace - 1.0) < 0.015 or pcm.size < rate // 5:
        return pcm
    x = pcm.astype(np.float32)
    frame = int(rate * 0.030)
    hop_out = frame // 2
    hop_in = hop_out * pace
    tol = int(rate * 0.008)
    win = np.hanning(frame).astype(np.float32)
    n_out = int(x.size / pace) + frame
    out = np.zeros(n_out + frame, dtype=np.float32)
    norm = np.zeros_like(out)
    pos_in, pos_out, prev = 0.0, 0, None
    while True:
        center = int(round(pos_in))
        if center + frame + tol >= x.size:
            break
        start = center
        if prev is not None:
            # pick the offset whose frame best continues what we just wrote (keeps the waveform smooth)
            lo, hi = max(0, center - tol), min(x.size - frame, center + tol)
            target = prev
            best, best_score = center, -np.inf
            for s in range(lo, hi + 1, 2):
                seg = x[s:s + hop_out]
                score = float(np.dot(seg, target))
                if score > best_score:
                    best, best_score = s, score
            start = best
        seg = x[start:start + frame] * win
        out[pos_out:pos_out + frame] += seg
        norm[pos_out:pos_out + frame] += win
        prev = x[start + hop_out:start + hop_out + hop_out]
        pos_in += hop_in
        pos_out += hop_out
    end = pos_out + frame - hop_out
    norm[norm < 1e-3] = 1.0
    y = (out[:end] / norm[:end])
    return np.clip(y, -32768, 32767).astype(np.int16)


def silence(ms: int, rate: int = 16000) -> np.ndarray:
    return np.zeros(int(rate * max(0, ms) / 1000), dtype=np.int16)


# ============================================================================ chirps
CHIRP_RATE = 44100


def _chirp(f0, f1, dur, vol=0.12, trill_hz=0.0, vib=0.025):
    t = np.linspace(0, dur, int(CHIRP_RATE * dur), False)
    k = t / dur
    freq = f0 + (f1 - f0) * (k ** 0.8)
    freq = freq * (1 + vib * np.sin(2 * np.pi * 28 * t))            # a bird's slight warble
    phase = 2 * np.pi * np.cumsum(freq) / CHIRP_RATE
    tone = np.sin(phase) + 0.28 * np.sin(2 * phase) + 0.08 * np.sin(3 * phase)
    env = np.minimum(1, t / 0.006) * np.clip((dur - t) / (dur * 0.55), 0, 1) ** 1.4
    if trill_hz:
        env = env * (0.55 + 0.45 * np.sin(2 * np.pi * trill_hz * t) ** 2)
    return (tone * env * vol / 1.36).astype(np.float32)


def _seq(*parts):
    out = []
    for p in parts:
        out.append(p if isinstance(p, np.ndarray) else np.zeros(int(CHIRP_RATE * p), np.float32))
    return np.concatenate(out)


CHIRPS = {
    # listening starts: a curious, rising "prrt-wheet?"
    "start": _seq(_chirp(1900, 2500, 0.055, trill_hz=55), 0.035, _chirp(2100, 3100, 0.075)),
    # listening stops: one soft downward tick
    "stop": _chirp(2500, 1900, 0.05, vol=0.09),
    # a job done: a happy little three-note trill
    "done": _seq(_chirp(2200, 2500, 0.045), 0.02, _chirp(2500, 2900, 0.045), 0.02,
                 _chirp(2900, 3400, 0.06, trill_hz=60)),
    # something went wrong: "uh-oh"
    "error": _seq(_chirp(1500, 1350, 0.11, vib=0.04), 0.06, _chirp(1250, 900, 0.16, vib=0.05)),
    # learned a word: bright ascending
    "learn": _seq(_chirp(1800, 2200, 0.05), 0.02, _chirp(2300, 2700, 0.05), 0.02, _chirp(2800, 3500, 0.07)),
}
