"""Text helpers for read-aloud and the audio output shared by every voice."""

from __future__ import annotations

import logging
import re
import threading
import unicodedata

import numpy as np

log = logging.getLogger(__name__)

SAMPLE_RATE = 24000
BLOCK_S = 0.04                   # 25 beak-level updates per second


# --------------------------------------------------------------------------- text -> speakable

_ABBREV = [
    (r"\be\.\s?g\.,?", "for example,"),
    (r"\bi\.\s?e\.,?", "that is,"),
    (r"\betc\.", "et cetera."),
    (r"\bvs\.?(?=\s)", "versus"),
    (r"\bapprox\.", "approximately"),
    (r"\bw/o\b", "without"),
    (r"(?<!\w)w/(?=\s)", "with"),
    (r"\bno\.(?=\s*\d)", "number"),
]
_EMOJI = re.compile("[\U0001F000-\U0001FAFF☀-➿️‍]")
# Sentence ends: Latin-style (space after), CJK full-width (no space needed), danda.
_SENT_END = re.compile(r"(?<=[.!?।۔؟])[\"')\]”’]*\s+|(?<=[。！？])[”’」』)]*\s*")
MORE_ON_SCREEN = "There's more on screen."

# Phrases speakable() inserts, in the language of the answer.
_SAY = {
    "more": {"en": MORE_ON_SCREEN, "es": "Hay más en la pantalla.", "fr": "La suite est à l'écran.",
             "de": "Mehr steht auf dem Bildschirm.", "pl": "Więcej na ekranie.", "hu": "A többi a képernyőn van.",
             "ro": "Restul este pe ecran.", "ru": "Продолжение на экране.", "uk": "Решта на екрані.",
             "zh": "更多内容请看屏幕。", "hi": "बाकी स्क्रीन पर है।",
             "te": "మిగతాది స్క్రీన్‌పై ఉంది.", "ta": "மீதி திரையில் உள்ளது."},
    "code": {"en": "See the code on screen.", "es": "Mira el código en la pantalla.",
             "fr": "Le code est à l'écran.", "de": "Der Code steht auf dem Bildschirm.", "pl": "Kod jest na ekranie.",
             "hu": "A kód a képernyőn van.", "ro": "Codul este pe ecran.", "ru": "Код на экране.",
             "uk": "Код на екрані.", "zh": "代码请看屏幕。", "hi": "कोड स्क्रीन पर देखें।",
             "te": "కోడ్ స్క్రీన్‌పై చూడండి.", "ta": "குறியீட்டைத் திரையில் பாருங்கள்."},
    "link": {"en": "a link", "es": "un enlace", "fr": "un lien", "de": "ein Link", "pl": "link", "hu": "egy link",
             "ro": "un link", "ru": "ссылка", "uk": "посилання", "zh": "一个链接", "hi": "एक लिंक",
             "te": "ఒక లింక్", "ta": "ஒரு இணைப்பு"},
    "and": {"en": " and ", "es": " y ", "fr": " et ", "de": " und ", "pl": " i ", "hu": " és ", "ro": " și ",
            "ru": " и ", "uk": " і ", "zh": "和", "hi": " और ", "te": " మరియు ",
            "ta": " மற்றும் "},
}


def _say(key: str, code: str | None) -> str:
    return _SAY[key].get(code or "en", _SAY[key]["en"])


def speakable(markdown: str, max_chars: int = 900, language: str | None = None) -> str:
    """Markdown-light answer -> text that sounds right when read aloud.

    Drops code blocks, markdown markers, bullets, links and emoji; expands a
    few abbreviations; turns list items into sentences; and, if the result is
    longer than ``max_chars``, cuts it at a sentence boundary and adds
    "There's more on screen." (the total stays within ``max_chars``).

    Language-aware: the inserted phrases are in the answer's language
    (``language`` or lang.detect), English abbreviations are only expanded in
    English text, and list items end with the language's full stop (。 । ۔).
    """
    from parrot.backend.core import lang as _lang
    t = (markdown or "").replace("\r\n", "\n")
    code = language or _lang.detect(re.sub(r"```.*?(?:```|$)", " ", t, flags=re.S)) or "en"
    t = re.sub(r"```.*?(?:```|$)", "\n" + _say("code", code) + "\n", t, flags=re.S)
    t = re.sub(r"`([^`\n]*)`", r"\1", t)
    t = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", t)                       # images
    t = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", t)                   # [text](url)
    t = re.sub(r"https?://\S+|www\.\S+", _say("link", code), t)
    t = re.sub(r"^\s{0,3}#{1,6}\s*", "", t, flags=re.M)              # headings
    t = re.sub(r"^\s*>\s?", "", t, flags=re.M)                       # quotes
    t = re.sub(r"^\s*(?:[-*_]\s*){3,}$", "", t, flags=re.M)          # horizontal rules
    t = re.sub(r"^\s*\|?[\s:|-]+\|[\s:|-]*$", "", t, flags=re.M)     # table separators
    t = re.sub(r"^\s*\|\s*|\s*\|\s*$", "", t, flags=re.M)
    t = t.replace("|", ", ")
    t = re.sub(r"\*\*(.+?)\*\*|__(.+?)__", lambda m: m.group(1) or m.group(2), t, flags=re.S)
    t = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"\1", t)
    t = re.sub(r"(?<![\w_])_(?!\s)(.+?)(?<!\s)_(?![\w_])", r"\1", t)
    t = re.sub(r"~~(.+?)~~", r"\1", t)
    t = _EMOJI.sub("", t)
    t = t.replace("→", " to " if code == "en" else ", ").replace("&", _say("and", code)).replace("•", "-")
    if code == "en":
        for pat, rep in _ABBREV:
            t = re.sub(pat, rep, t, flags=re.I)
    stop = _lang.end_punct(code)

    lines = []
    for line in t.split("\n"):
        line = re.sub(r"^\s*(?:[-*+]|\d{1,3}[.)])\s+", "", line).strip(" *_\t")
        if not line:
            continue
        if line[-1].isalnum() or line[-1] in "\"')%" or unicodedata.category(line[-1]).startswith("M"):
            line += stop                 # each bullet / line becomes its own sentence
        lines.append(line)
    t = ("" if code == "zh" else " ").join(lines)
    t = re.sub(r"\s+([,.!?;:،؟।۔。，！？])", r"\1", t)
    t = re.sub(r"[,;:]+(?=[,.;:!?])", "", t)
    t = re.sub(r"(?<!\.)\.\.(?!\.)", ".", t)
    t = re.sub(r"\s{2,}", " ", t).strip()
    return _cut(t, max_chars, _say("more", code))


def _cut(t: str, max_chars: int, more: str = MORE_ON_SCREEN) -> str:
    if len(t) <= max_chars:
        return t
    room = max(0, max_chars - len(more) - 1)
    head = t[:room]
    ends = [m.start() for m in re.finditer(r"[.!?।۔؟](?=[\"')\]]*(?:\s|$))|[。！？]", head)
            if m.start() >= room * 0.3]
    if ends:
        head = head[:ends[-1] + 1]
    else:                                   # no sentence end in reach: stop at a word
        cut = head.rfind(" ")
        head = (head[:cut] if cut > room * 0.3 else head).rstrip(" ,;:-") + "."
    return head + ("" if more[:1] in "更" else " ") + more


def split_chunks(text: str, max_len: int = 320) -> list[str]:
    """Chunks for streaming synthesis: the first sentence alone (fast start), then ~max_len groups."""
    pieces: list[str] = []
    for s in (x.strip() for x in _SENT_END.split(text or "")):
        while len(s) > max_len:                         # very long sentence: split at a comma/space
            cut = max(s.rfind(", ", 0, max_len - 1), s.rfind(" ", 0, max_len - 1),
                      s.rfind("，", 0, max_len - 1), s.rfind("،", 0, max_len - 1)) + 1
            cut = cut if cut > 40 else max_len
            pieces.append(s[:cut].strip())
            s = s[cut:].strip()
        if s:
            pieces.append(s)
    chunks: list[str] = []
    for p in pieces:
        if len(chunks) >= 2 and len(chunks[-1]) + len(p) + 1 <= max_len:
            chunks[-1] += " " + p
        else:
            chunks.append(p)
    return chunks



class LevelMeter:
    """int16 block -> smoothed 0..1 mouth-opening level."""

    def __init__(self):
        self.value = 0.0

    def __call__(self, block: np.ndarray) -> float:
        if block.size == 0:
            return self.value
        rms = float(np.sqrt(np.mean(np.square(block.astype(np.float32) / 32768.0))))
        target = min(1.0, max(0.0, (rms - 0.008) / 0.12)) ** 0.6
        k = 0.65 if target > self.value else 0.35            # open fast, close a bit slower
        self.value += (target - self.value) * k
        return round(self.value, 3)


def trim_silence(pcm: np.ndarray, lead_s: float | None, tail_s: float, threshold: int = 300) -> np.ndarray:
    """Voices pad every utterance with silence before and after; keep only a natural gap."""
    loud = np.flatnonzero(np.abs(pcm) > threshold)
    if loud.size == 0:
        return pcm
    start = 0 if lead_s is None else max(0, int(loud[0]) - int(SAMPLE_RATE * lead_s))
    end = min(pcm.size, int(loud[-1]) + int(SAMPLE_RATE * tail_s))
    return pcm[start:end]


class Output:
    """One shared sounddevice output stream.

    Opening an audio stream takes ~0.4-0.9 s (device wake-up), so the
    stream stays open between utterances and is closed after `idle_s` of
    silence. `warm()` opens it ahead of time.
    """

    def __init__(self, device=None, idle_s: float = 20.0):
        self.device, self.idle_s = device, idle_s
        self.stream = None
        self.lock = threading.RLock()        # held by the player that is writing
        self._state = threading.Lock()
        self._timer: threading.Timer | None = None
        self._users = 0

    def acquire(self):
        with self._state:
            self._users += 1
            if self._timer:
                self._timer.cancel()
                self._timer = None
            if self.stream is None:
                try:
                    import sounddevice as sd
                    s = sd.OutputStream(samplerate=SAMPLE_RATE, channels=1, dtype="int16", latency="low",
                                        device=self.device)
                    s.start()
                except Exception:
                    self._users -= 1
                    raise
                self.stream = s
            return self.stream

    def release(self, broken: bool = False):
        with self._state:
            self._users = max(0, self._users - 1)
            if broken:
                self._close_locked()
            elif self._users == 0 and self.stream is not None:
                self._timer = threading.Timer(self.idle_s, self._idle_close)
                self._timer.daemon = True
                self._timer.start()

    def _idle_close(self):
        with self._state:
            if self._users == 0:
                self._close_locked()

    def close(self):
        with self._state:
            if self._timer:
                self._timer.cancel()
                self._timer = None
            self._close_locked()

    def _close_locked(self):
        s, self.stream = self.stream, None
        if s is not None:
            try:
                s.abort()
                s.close()
            except Exception:
                log.debug("closing the audio output failed", exc_info=True)
