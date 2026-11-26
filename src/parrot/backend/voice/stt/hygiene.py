"""Transcripts that are not speech: text the recogniser invents over silence or noise, and text that could
not have been said in the time recorded."""

import re

from parrot.backend.core.dictionary import _norm

WHISPER_HALLUCINATIONS = {
    "thank you.", "thanks for watching!", "thank you for watching.", "you", "bye.", ".",
    "thanks for watching.", "subtitles by the amara.org community",
}
# Phrases Whisper invents from silence / background noise (seen in real logs).
# Each entry is a specific credit/outro phrase, never a bare word, so legitimate text in any
# language survives (e.g. a Chinese sentence about 字幕 "subtitles").
_NOISE_PHRASES = re.compile(
    r"(MBC\s*뉴스[^.]*\.?|(?:Untertitel\s+(?:der|von)\s+)?\S*Amara\.org[-\w]*\.?|"
    r"Untertitel\s+(?:im\s+Auftrag|der|von|:)[^.]*\.?|Untertitelung\s+(?:des|im\s+Auftrag)[^.]*\.?|"
    r"napisy\s+(?:stworzone|wykonane|przygotowane)\s+przez(?:[^.]|\.(?=\w))*\.?|ご視聴ありがとうございました。?|"
    r"字幕(?:由|提供|製作|制作|组|組|志愿者|by)[^。]*。?|(?:中文)?字幕\s*[:：][^。]*。?|"
    r"请不吝点赞[^。]*。?|明镜与点点栏目。?|"
    r"thanks? (you )?for watching[.!]?|subtitles? by (?:the )?amara.*$|"
    r"please subscribe[^.]*\.?|[♪♫]+[^♪♫]*[♪♫]*|"
    # es / fr / ru / ar credits and outros from Whisper's well-known hallucination lists
    r"subt[ií]tulos? (?:realizados? )?por (?:la comunidad de )?amara(?:[^.]|\.(?=\w))*\.?|"
    r"sous-titr(?:age|es)(?: réalisés)?(?: par)?(?: la communauté d'amara(?:[^.]|\.(?=\w))*| ST' ?501|"
    r" Société Radio-Canada)\.?|"
    r"субтитры (?:сделал|создавал|подготовил|делал)(?:[^.]|\.(?=\w))*\.?|редактор субтитров[^.]*\.?|"
    r"продолжение следует\.*|"
    r"ترجمة نانسي قنقر\.?|اشتركوا? في القناة\.?)",
    re.IGNORECASE)


def strip_noise_phrases(text):
    return re.sub(r"\s{2,}", " ", _NOISE_PHRASES.sub(" ", text or "")).strip()


def is_hallucination(text):
    return _norm(text) in {_norm(h) for h in WHISPER_HALLUCINATIONS} or not _norm(text)


# Speech models given a multilingual hint invent whole sentences from a second of keyboard noise ("nuvvu pedda
# movie chusthe, naku kuda chudalani anipistundi" for 1.1 s). Letters per second tell them apart: fast real
# speech peaks around 20-22 letters/s ("What do you see on my screen? Can you summarize it?" in 2.3 s is 17);
# the invented ones run 25-45. Words per second would not do: short English words come fast.
MAX_LETTERS_PER_SECOND = 24.0


def implausible_speech(text, seconds) -> str | None:
    """Why this transcript cannot have come from `seconds` of audio, or None when it is plausible."""
    words = len((text or "").split())
    if words < 3 or not seconds or seconds <= 0:
        return None
    letters = sum(1 for ch in (text or "") if ch.isalnum())
    rate = letters / float(seconds)
    if rate > MAX_LETTERS_PER_SECOND:
        return f"{letters} letters in {seconds:.1f}s of audio ({rate:.0f}/s)"
    return None
