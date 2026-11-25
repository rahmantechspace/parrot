"""Offline speech-to-text with faster-whisper (optional extra: `pip install parrot-voice[local]`).

Nothing leaves the computer. The model downloads once (to the app's data folder) on first use:
base ≈ 150 MB, small ≈ 500 MB, large-v3-turbo ≈ 1.6 GB. Runs on the CPU (int8), or CUDA when available.
"""

from __future__ import annotations

import io
import logging
import threading
import wave

import numpy as np

from parrot.backend.ai.providers.base import STT, ChatResult, ModelInfo, Provider, Usage, strip_prompt_echo
from parrot.backend.ai.transport.errors import AIError

log = logging.getLogger(__name__)

MODELS = {"base": "Fast · 150 MB", "small": "Balanced · 500 MB", "large-v3-turbo": "Most accurate · 1.6 GB"}


def available() -> bool:
    try:
        import faster_whisper  # noqa: F401
        return True
    except Exception:
        return False


class LocalWhisperProvider(Provider):
    _models: dict = {}
    _lock = threading.Lock()

    def _model(self, name: str):
        with self._lock:
            m = self._models.get(name)
            if m is None:
                if not available():
                    raise AIError("Offline speech-to-text isn't installed in this build.", provider=self.id)
                from faster_whisper import WhisperModel

                from parrot.config import data_dir
                log.info("loading offline whisper model %s", name)
                m = WhisperModel(name, device="auto", compute_type="int8",
                                 download_root=str(data_dir() / "models"))
                self._models[name] = m
            return m

    def transcribe(self, wav, model, language_hint=None, language_code=None, timeout=30) -> ChatResult:
        with wave.open(io.BytesIO(wav), "rb") as w:
            pcm = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
            seconds = w.getnframes() / float(w.getframerate() or 16000)
        prompt = f"The speaker speaks {language_hint}." if language_hint else None
        segments, _info = self._model(model or "small").transcribe(
            pcm, language=language_code, vad_filter=True, beam_size=1, initial_prompt=prompt)
        text = strip_prompt_echo(" ".join(s.text.strip() for s in segments), prompt)
        return ChatResult(text=text, model=model, provider=self.id, usage=Usage(audio_seconds=seconds))

    def list_models(self, timeout=15) -> list[ModelInfo]:
        return [ModelInfo(id=k, name=f"Whisper {k} ({v})", jobs=frozenset({STT})) for k, v in MODELS.items()]

    def reachable(self, timeout: float = 4.0) -> bool:
        return True
