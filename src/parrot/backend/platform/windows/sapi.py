"""Windows offline voices (SAPI 5 / OneCore) synthesised into memory.

Voices are listed from the registry (Speech_OneCore first: the 24 kHz "modern" voices) and spoken through
comtypes dynamic dispatch, so no generated COM wrappers are needed. Synthesis goes to an in-memory 24 kHz
stream; playback, levels for the parrot's beak and pacing are handled by parrot.backend.voice.
"""

from __future__ import annotations

import ctypes
import logging
import sys
import threading
import winreg

import numpy as np

from parrot.backend.core import lang as _lang
from parrot.backend.platform.base import SystemVoice

log = logging.getLogger(__name__)

SAMPLE_RATE = 24000
_SAFT24K16BIT_MONO = 26
_SVSF_IS_NOT_XML = 16           # SpeechVoiceSpeakFlags: do not look for markup in the text

_HIVES = {winreg.HKEY_LOCAL_MACHINE: "HKEY_LOCAL_MACHINE", winreg.HKEY_CURRENT_USER: "HKEY_CURRENT_USER"}
_CATEGORIES = ((r"SOFTWARE\Microsoft\Speech_OneCore\Voices\Tokens", True),
               (r"SOFTWARE\Microsoft\Speech\Voices\Tokens", False))


def _reg_value(key, sub, name=""):
    try:
        with winreg.OpenKey(key, sub) as k:
            return str(winreg.QueryValueEx(k, name)[0])
    except OSError:
        return ""


def _language_of(lcids: str) -> str:
    for code in _lang.SUPPORTED:
        if _lang.lcid_matches(code, lcids):
            return code
    return ""


def _quality(name: str, onecore: bool) -> int:
    n = name.lower()
    s = 0
    if "natural" in n or "neural" in n:
        s += 200
    if "online" in n:
        s -= 150                # needs the internet; the offline voice must work offline
    if onecore:
        s += 40
    for i, fav in enumerate(("aria", "jenny", "ava", "emma", "andrew", "guy", "brian", "zira", "mark", "hazel",
                             "susan", "george", "david")):
        if fav in n:
            s += 30 - i * 2
            break
    return s


def list_voices() -> list[SystemVoice]:
    found: dict[str, SystemVoice] = {}
    for hive, hive_name in _HIVES.items():
        for path, onecore in _CATEGORIES:
            try:
                root = winreg.OpenKey(hive, path)
            except OSError:
                continue
            with root:
                i = 0
                while True:
                    try:
                        sub = winreg.EnumKey(root, i)
                    except OSError:
                        break
                    i += 1
                    name = _reg_value(root, sub) or _reg_value(root, sub + r"\Attributes", "Name") or sub
                    langs = _reg_value(root, sub + r"\Attributes", "Language")
                    found.setdefault(name.lower(), SystemVoice(id=f"{hive_name}\\{path}\\{sub}", name=name,
                                                               language=_language_of(langs),
                                                               quality=_quality(name, onecore)))
    return sorted(found.values(), key=lambda v: (-(v.quality + (100 if v.language == "en" else 0)), v.name))


_local = threading.local()


def _com_init():
    if "comtypes" not in sys.modules:
        had = hasattr(sys, "coinit_flags")
        old = getattr(sys, "coinit_flags", None)
        sys.coinit_flags = 0
        try:
            import comtypes  # noqa: F401
        finally:
            if had:
                sys.coinit_flags = old
            else:
                del sys.coinit_flags
    try:
        ctypes.oledll.ole32.CoInitializeEx(None, 0)
    except OSError:
        pass


def _create(progid):
    import comtypes.client
    return comtypes.client.CreateObject(progid, dynamic=True)


def synthesize(text: str, voice_id: str | None = None, rate: float = 1.0) -> tuple[np.ndarray, int]:
    """Speak `text` into memory: (int16 pcm, 24000). One SpVoice per calling thread."""
    v = getattr(_local, "voice", None)
    if v is None:
        _com_init()
        v = _create("SAPI.SpVoice")
        _local.voice = v
        _local.voice_id = None
    if voice_id and voice_id != getattr(_local, "voice_id", None):
        try:
            tok = _create("SAPI.SpObjectToken")
            tok.SetId(voice_id, "", False)
            v.Voice = tok
            _local.voice_id = voice_id
        except Exception as e:
            log.info("voice: could not select %s (%s)", voice_id, e)
    stream = _create("SAPI.SpMemoryStream")
    stream.Format.Type = _SAFT24K16BIT_MONO
    v.AudioOutputStream = stream
    v.Rate = max(-10, min(10, int(round((rate - 1.0) * 10))))
    v.Volume = 100
    v.Speak(text, _SVSF_IS_NOT_XML)             # plain text: an answer starting with "<br>" is read, not parsed
    return np.frombuffer(bytes(stream.GetData()), dtype=np.int16), SAMPLE_RATE
