"""macOS offline voices through the built-in `say` command, rendered to memory for Parrot's own player
(so the parrot's beak can follow the real audio level, and pacing works like with cloud voices)."""

from __future__ import annotations

import logging
import os
import re
import subprocess
import tempfile
import wave
from functools import lru_cache

import numpy as np

from parrot.backend.platform.base import SystemVoice

log = logging.getLogger(__name__)
RATE = 22050
_LINE = re.compile(r"^(?P<name>.+?)\s+(?P<locale>[a-z]{2,3}[_-][A-Za-z0-9]+)\s+#")


def _quality(name: str) -> int:
    n = name.lower()
    s = 0
    if "premium" in n:
        s += 300
    elif "enhanced" in n:
        s += 200
    for i, fav in enumerate(("ava", "zoe", "evan", "samantha", "alex", "daniel", "karen", "moira", "tom", "allison")):
        if n.startswith(fav):
            s += 40 - i * 3
            break
    if any(w in n for w in ("bad news", "bells", "boing", "bubbles", "cellos", "jester", "organ", "superstar",
                            "trinoids", "whisper", "wobble", "zarvox", "albert", "fred", "junior", "ralph",
                            "good news", "bahh", "hysterical", "deranged", "pipe organ", "kathy")):
        s -= 500          # novelty voices
    return s


@lru_cache(maxsize=1)
def list_voices() -> list[SystemVoice]:
    try:
        out = subprocess.run(["/usr/bin/say", "-v", "?"], capture_output=True, text=True, timeout=8).stdout
    except Exception as e:
        log.info("voices: %s", e)
        return []
    voices = []
    for line in out.splitlines():
        m = _LINE.match(line)
        if not m:
            continue
        name, locale = m.group("name").strip(), m.group("locale")
        voices.append(SystemVoice(id=name, name=name, language=locale.split("_")[0].split("-")[0].lower(),
                                  quality=_quality(name)))
    return sorted(voices, key=lambda v: (-(v.quality + (100 if v.language == "en" else 0)), v.name))


def synthesize(text: str, voice_id: str | None = None, rate: float = 1.0) -> tuple[np.ndarray, int]:
    fd_t, txt = tempfile.mkstemp(suffix=".txt", prefix="parrot-say-")
    fd_w, wav = tempfile.mkstemp(suffix=".wav", prefix="parrot-say-")
    os.close(fd_w)
    try:
        with os.fdopen(fd_t, "w", encoding="utf-8") as f:
            f.write(text)
        cmd = ["/usr/bin/say", "-f", txt, "-o", wav, "--file-format=WAVE", f"--data-format=LEI16@{RATE}",
               "-r", str(int(185 * max(0.5, min(2.0, rate))))]
        if voice_id:
            cmd[1:1] = ["-v", voice_id]
        subprocess.run(cmd, check=True, capture_output=True, timeout=60)
        with wave.open(wav, "rb") as w:
            pcm = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
            if w.getnchannels() > 1:
                pcm = pcm.reshape(-1, w.getnchannels()).mean(axis=1).astype(np.int16)
            return pcm, w.getframerate()
    finally:
        for p in (txt, wav):
            try:
                os.remove(p)
            except OSError:
                pass
