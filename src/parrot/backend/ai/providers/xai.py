"""xAI (Grok): chat and vision through the OpenAI-compatible API, speech through xAI's own endpoints.

    chat        POST {base}/chat/completions       (inherited)
    transcribe  POST {base}/stt                    (multipart; the file must be the last field)
    speak       POST {base}/tts                    (JSON in, raw audio out)

The speech endpoints take no model name: the model id in a route ("grok-voice-transcribe-2.0", "grok-tts")
only labels the route for the router, the usage page and the logs.
"""

from __future__ import annotations

from parrot.backend.ai.providers.base import STT, TTS, ChatResult, ModelInfo, Usage, strip_prompt_echo
from parrot.backend.ai.providers.openai_compat import OpenAICompatProvider
from parrot.backend.ai.transport import http

SPEECH_RATE = 24000                 # asked for explicitly, so the reply is the PCM the speaker plays as-is
SPEED_RANGE = (0.7, 1.5)


class XaiProvider(OpenAICompatProvider):
    def transcribe(self, wav, model, language_hint=None, language_code=None, timeout=30) -> ChatResult:
        self._require_base()
        fields: list[tuple] = []
        if language_code:
            fields.append(("language", (None, language_code)))
        fields.append(("file", ("dictation.wav", wav, "audio/wav")))          # last, as the API requires
        r = http.request("POST", f"{self.base_url}/stt", self.id, model, timeout, files=fields,
                         headers=self._headers(json_body=False))
        try:
            payload = r.json()
        except ValueError:
            payload = {}
        text = str(payload.get("text") or "") if isinstance(payload, dict) else ""
        seconds = max(0.0, (len(wav) - 44) / 32000.0)
        return ChatResult(text=strip_prompt_echo(text.strip(), None), model=model, provider=self.id,
                          usage=Usage(audio_seconds=seconds))

    def speak(self, text, model, voice=None, speed=1.0, timeout=30) -> tuple[bytes, str]:
        self._require_base()
        from parrot.backend.voice.tts.audio_codec import voice_for
        body: dict = {"text": text, "voice_id": voice_for(self.id, voice), "language": "auto",
                      "output_format": {"codec": "pcm", "sample_rate": SPEECH_RATE}}
        if abs(speed - 1.0) > 0.01:
            body["speed"] = max(SPEED_RANGE[0], min(SPEED_RANGE[1], speed))
        r = http.request("POST", f"{self.base_url}/tts", self.id, model, timeout, json=body, headers=self._headers())
        return r.content, r.headers.get("Content-Type") or "audio/pcm"

    def list_models(self, timeout=15) -> list[ModelInfo]:
        """The account's chat models, plus the speech routes (the models endpoint doesn't list them)."""
        models = super().list_models(timeout)
        listed = {m.id for m in models}
        for job in (STT, TTS):
            name = self.spec.defaults.get(job)
            if name and name not in listed:
                models.append(ModelInfo(id=name, name=name, jobs=frozenset({job})))
        return sorted(models, key=lambda m: m.id)
