"""Any OpenAI-compatible API: OpenAI, Groq, xAI (Grok), OpenRouter, Mistral, DeepSeek, Together, Ollama,
LM Studio, Azure OpenAI (v1 API) and custom servers.

    chat        POST {base}/chat/completions
    transcribe  POST {base}/audio/transcriptions   (multipart; Whisper-style)
    speak       POST {base}/audio/speech          (OpenAI's own voices: the Realtime socket, openai_realtime.py)
    models      GET  {base}/models
"""

from __future__ import annotations

import base64
import logging
import re

from parrot.backend.ai.models import adapt
from parrot.backend.ai.providers.base import (
    COMMAND,
    POLISH,
    STT,
    TTS,
    VISION,
    ChatResult,
    Message,
    ModelInfo,
    Provider,
    Usage,
    strip_prompt_echo,
)
from parrot.backend.ai.transport import http
from parrot.backend.ai.transport.errors import AIError

log = logging.getLogger(__name__)

# Reasoning models reject temperature and take max_completion_tokens. A "-non-reasoning" model is the opposite.
_REASONING = re.compile(r"(^|/)(?!.*non-reasoning)(o\d|gpt-5|gpt-6|grok-4|grok-3-mini|deepseek-reasoner|.*-reasoning)",
                        re.I)
_STT_HINT = re.compile(r"whisper|transcri|voxtral|parakeet|canary|distil", re.I)
_TTS_HINT = re.compile(r"tts|speech|voice", re.I)
_VISION_HINT = re.compile(r"gpt-4o|gpt-4\.1|gpt-5|gpt-6|vision|vl\b|-vl-|llava|pixtral|llama-4|grok-4|grok-2-vision|"
                          r"gemini|claude|qwen2\.5-vl|gemma-?3|mistral-medium|mistral-small-3", re.I)


def classify_model(model_id: str) -> frozenset:
    m = model_id.lower()
    if re.search(r"(^|/)gpt-realtime-\d", m):
        return frozenset({TTS})               # OpenAI's voices: read aloud over the Realtime socket
    if re.search(r"realtime|-live|^gpt-live", m):
        return frozenset()                    # speech-to-speech sessions, not the request/answer endpoints
    if _STT_HINT.search(m):
        return frozenset({STT})
    if _TTS_HINT.search(m) and not re.search(r"gpt-4o(?!-mini-tts)(?!-tts)", m):
        return frozenset({TTS})
    if re.search(r"embed|moderation|rerank|dall-e|image|davinci|babbage|whisper|realtime|audio|turbo-instruct|"
                 r"search|sora|video|codex|computer-use|-live|^gpt-live|guard", m):
        return frozenset()                    # not for writing: speech-to-speech, search, video, code agents...
    jobs = {POLISH, COMMAND}
    if _VISION_HINT.search(m):
        jobs.add(VISION)
    return frozenset(jobs)


def _effort(model: str, job: str) -> str | None:
    """How hard an OpenAI reasoning model should think. Left alone they think at "medium", which adds seconds
    to a clean-up someone is waiting for. "minimal" is the lowest the gpt-5 family takes; "low" is the lowest
    every gpt-6 model takes."""
    if re.search(r"gpt-6", model):
        return "low"
    if re.search(r"gpt-5|o\d", model):
        return "minimal" if job == POLISH else "low"
    return None


def _text(content) -> str:
    """Message content as text: a string, or a list of typed parts."""
    if isinstance(content, list):
        return "".join(p.get("text", "") for p in content if isinstance(p, dict))
    return content or ""


def _usage(data: dict) -> Usage:
    u = data.get("usage") or {}
    return Usage(int(u.get("prompt_tokens") or 0), int(u.get("completion_tokens") or 0))


class OpenAICompatProvider(Provider):
    def _headers(self, json_body: bool = True) -> dict:
        h = {}
        if json_body:
            h["Content-Type"] = "application/json"
        if self.api_key:
            if self.spec.auth_header == "api-key":
                h["api-key"] = self.api_key
            else:
                h["Authorization"] = f"Bearer {self.api_key}"
        if self.spec.id == "openrouter":
            from parrot import config
            if config.HOMEPAGE:
                h["HTTP-Referer"] = config.HOMEPAGE
            h["X-Title"] = "Parrot"
        return h

    def _require_base(self):
        if not self.base_url:
            raise AIError(f"Add the {self.spec.name} endpoint URL in Settings → AI providers.", provider=self.id)

    # ------------------------------------------------------------------ chat
    @staticmethod
    def _content(m: Message):
        if m.image is None:
            return m.text
        mime = "image/png" if m.image[:8] == b"\x89PNG\r\n\x1a\n" else "image/jpeg"
        b64 = base64.b64encode(m.image).decode("ascii")
        return [{"type": "text", "text": m.text},
                {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}}]

    _KNOBS = ["temperature", "reasoning_effort", "max_tokens", "max_completion_tokens", "stream_options"]
    _SWAP = {"max_tokens": "max_completion_tokens", "max_completion_tokens": "max_tokens"}

    def _chat_body(self, model: str, system: str, messages: list[Message], max_tokens: int, job: str) -> dict:
        msgs = [{"role": "system", "content": system}] if system else []
        msgs += [{"role": m.role, "content": self._content(m)} for m in messages]
        body: dict = {"model": model, "messages": msgs, "stream": False}
        if _REASONING.search(model):
            body["max_completion_tokens"] = max_tokens + (2000 if job == COMMAND else 600)
            effort = _effort(model, job) if self.spec.id == "openai" else None
            if effort:
                body["reasoning_effort"] = effort
        else:
            body["max_tokens"] = max_tokens
            body["temperature"] = 0.2 if job != POLISH else 0.1
        return body

    def chat(self, model, system, messages, max_tokens=2000, timeout=45, job=COMMAND) -> ChatResult:
        self._require_base()
        body = self._chat_body(model, system, messages, max_tokens, job)
        url = f"{self.base_url}/chat/completions"
        # The optional settings adapt to the model (see adapt.py): a rejected one is dropped and remembered.
        data = adapt.send(lambda b: http.post_json(url, b, self._headers(), self.id, model, timeout), body,
                          self._KNOBS, self.id, model, swap=self._SWAP)
        choices = data.get("choices") or []
        content = (choices[0].get("message") or {}).get("content") if choices else ""
        return ChatResult(text=_text(content).strip(), model=model, provider=self.id, usage=_usage(data))

    def chat_stream(self, model, system, messages, on_text, max_tokens=2000, timeout=45, job=COMMAND) -> ChatResult:
        self._require_base()
        body = self._chat_body(model, system, messages, max_tokens, job)
        body["stream"] = True
        body["stream_options"] = {"include_usage": True}          # token counts arrive in the last event
        url = f"{self.base_url}/chat/completions"
        r = adapt.send(lambda b: http.post_events(url, b, self._headers(), self.id, model, timeout), body,
                       self._KNOBS, self.id, model, swap=self._SWAP)
        pieces: list[str] = []
        usage = Usage()
        for event in http.events(r, self.id, model):
            if event.get("usage"):
                usage = _usage(event)
            choices = event.get("choices") or []
            piece = _text((choices[0].get("delta") or {}).get("content")) if choices else ""
            if piece:
                pieces.append(piece)
                on_text(piece)
        return ChatResult(text="".join(pieces).strip(), model=model, provider=self.id, usage=usage)

    # ------------------------------------------------------------------ speech to text
    def transcribe(self, wav, model, language_hint=None, language_code=None, timeout=30) -> ChatResult:
        self._require_base()
        data = {"model": model, "response_format": "json", "temperature": "0"}
        if language_code:
            data["language"] = language_code
        if language_hint and re.search(r"gpt-4o|transcribe", model, re.I):
            data["prompt"] = f"The speaker speaks {language_hint}. Transcribe exactly what is said; do not translate."
        r = adapt.send(lambda d: http.request("POST", f"{self.base_url}/audio/transcriptions", self.id, model,
                                              timeout, data=d, files={"file": ("dictation.wav", wav, "audio/wav")},
                                              headers=self._headers(json_body=False)),
                       data, ["prompt", "temperature", "language", "response_format"], self.id, model)
        try:
            payload = r.json()
            text = payload.get("text", "") if isinstance(payload, dict) else str(payload)
        except ValueError:
            text = r.text
        seconds = max(0.0, (len(wav) - 44) / 32000.0)
        text = strip_prompt_echo((text or "").strip(), data.get("prompt"))
        return ChatResult(text=text, model=model, provider=self.id, usage=Usage(audio_seconds=seconds))

    # ------------------------------------------------------------------ text to speech
    def speak(self, text, model, voice=None, speed=1.0, timeout=30) -> tuple[bytes, str]:
        self._require_base()
        from parrot.backend.ai.providers import openai_realtime
        if openai_realtime.is_realtime(model):
            if voice not in openai_realtime.VOICES:
                from parrot.backend.voice.tts.audio_codec import voice_for
                voice = voice_for("openai", voice)
            return openai_realtime.speak(self.base_url, self.api_key, self.id, model, text, voice, timeout)
        body = {"model": model, "input": text, "voice": voice or "alloy", "response_format": "wav"}
        if abs(speed - 1.0) > 0.01:
            body["speed"] = max(0.25, min(4.0, speed))
        r = http.request("POST", f"{self.base_url}/audio/speech", self.id, model, timeout, json=body,
                         headers=self._headers())
        return r.content, r.headers.get("Content-Type", "audio/wav")

    # ------------------------------------------------------------------ models
    def list_models(self, timeout=15) -> list[ModelInfo]:
        self._require_base()
        from parrot.backend.ai.models.catalog import retired
        r = http.request("GET", f"{self.base_url}/models", self.id, "", timeout, headers=self._headers(False))
        try:
            data = r.json()
        except ValueError:
            return []
        items = data.get("data") if isinstance(data, dict) else data
        out = []
        for it in items or []:
            mid = it.get("id") if isinstance(it, dict) else str(it)
            if not mid or retired(self.id, mid):
                continue
            jobs = classify_model(mid)
            arch = (it.get("architecture") or {}) if isinstance(it, dict) else {}
            mods = arch.get("input_modalities") or []
            if "image" in mods:
                jobs = jobs | {VISION}
            if jobs:
                out.append(ModelInfo(id=mid, name=(it.get("name") if isinstance(it, dict) else "") or mid, jobs=jobs))
        return sorted(out, key=lambda m: m.id)

    def warm(self) -> None:
        if not self.base_url:
            return
        try:
            http.session().head(self.base_url + "/", timeout=(4, 4))
        except Exception:
            pass   # a head start only: the real request reports a connection problem

    def reachable(self, timeout: float = 4.0) -> bool:
        if not self.base_url:
            return False
        try:
            http.session().head(self.base_url + "/", timeout=(timeout, timeout))
            return True
        except Exception:
            return False
