"""Google Gemini (native API): chat, vision and speech-to-text that follows a language hint.

    POST {base}/models/{model}:generateContent      header x-goog-api-key
    GET  {base}/models
"""

from __future__ import annotations

import base64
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
from parrot.backend.ai.transport.errors import AIError, RefusalError

STT_SYSTEM = ("You are a speech-to-text engine. Write exactly the words spoken in the audio, in the language "
              "and script they were spoken in. Do not translate, summarise, answer or add anything. "
              "Transcribe only the main speaker talking close to the microphone. If there is no clear speech "
              "from them - only silence, noise, music, a TV or video, or other people talking in the "
              "background - output nothing. Never guess, invent or complete words that weren't clearly said.")


class GeminiProvider(Provider):
    def _headers(self):
        return {"Content-Type": "application/json", "x-goog-api-key": self.api_key}

    @staticmethod
    def _gen_config(model: str, max_tokens: int, temperature: float) -> dict:
        """Short jobs want an answer, not hidden thinking (it adds seconds and eats the output budget). Each
        model family takes a different switch for that."""
        cfg: dict = {"maxOutputTokens": max_tokens, "temperature": temperature}
        if re.search(r"transcribe|tts", model):
            return cfg
        if re.search(r"2\.5-flash", model):
            cfg["thinkingConfig"] = {"thinkingBudget": 0}
        elif "lite" in model:
            cfg["thinkingConfig"] = {"thinkingLevel": "minimal"}
        elif re.search(r"flash|gemini-3", model):
            cfg["thinkingConfig"] = {"thinkingLevel": "low"}
        return cfg

    _KNOBS = ["generationConfig.thinkingConfig"]     # optional: a model that rejects it is asked again without

    def _refused(self, data: dict) -> bool:
        cands = data.get("candidates") or []
        if not cands:
            return bool((data.get("promptFeedback") or {}).get("blockReason"))
        return cands[0].get("finishReason") in ("SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST")

    @staticmethod
    def _answer_text(data: dict) -> str:
        cands = data.get("candidates") or []
        parts = ((cands[0].get("content") or {}).get("parts")) or [] if cands else []
        return "".join(p.get("text", "") for p in parts if isinstance(p, dict) and not p.get("thought"))

    @staticmethod
    def _usage(data: dict) -> Usage:
        u = data.get("usageMetadata") or {}
        return Usage(int(u.get("promptTokenCount") or 0), int(u.get("candidatesTokenCount") or 0))

    def _generate(self, model: str, body: dict, timeout: float) -> ChatResult:
        url = f"{self.base_url}/models/{model}:generateContent"
        data = adapt.send(lambda b: http.post_json(url, b, self._headers(), self.id, model, timeout), body,
                          self._KNOBS, self.id, model)
        text = self._answer_text(data)
        if not text and self._refused(data):
            raise RefusalError("Gemini declined that request.", provider=self.id, model=model)
        return ChatResult(text=text.strip(), model=model, provider=self.id, usage=self._usage(data))

    def _chat_body(self, model: str, system: str, messages: list[Message], max_tokens: int, job: str) -> dict:
        contents = []
        for m in messages:
            parts: list = []
            if m.image is not None:
                mime = "image/png" if m.image[:8] == b"\x89PNG\r\n\x1a\n" else "image/jpeg"
                parts.append({"inline_data": {"mime_type": mime, "data": base64.b64encode(m.image).decode("ascii")}})
            parts.append({"text": m.text})
            contents.append({"role": "model" if m.role == "assistant" else "user", "parts": parts})
        body = {"contents": contents,
                "generationConfig": self._gen_config(model, max_tokens, 0.1 if job == POLISH else 0.2)}
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        return body

    def chat(self, model, system, messages: list[Message], max_tokens=2000, timeout=45, job=COMMAND) -> ChatResult:
        return self._generate(model, self._chat_body(model, system, messages, max_tokens, job), timeout)

    def chat_stream(self, model, system, messages: list[Message], on_text, max_tokens=2000, timeout=45,
                    job=COMMAND) -> ChatResult:
        body = self._chat_body(model, system, messages, max_tokens, job)
        url = f"{self.base_url}/models/{model}:streamGenerateContent?alt=sse"
        r = adapt.send(lambda b: http.post_events(url, b, self._headers(), self.id, model, timeout), body,
                       self._KNOBS, self.id, model)
        pieces: list[str] = []
        usage, refused = Usage(), False
        for event in http.events(r, self.id, model):
            if event.get("usageMetadata"):
                usage = self._usage(event)                     # running totals: the last event has the final ones
            refused = refused or self._refused(event)
            piece = self._answer_text(event)
            if piece:
                pieces.append(piece)
                on_text(piece)
        if not pieces and refused:
            raise RefusalError("Gemini declined that request.", provider=self.id, model=model)
        return ChatResult(text="".join(pieces).strip(), model=model, provider=self.id, usage=usage)

    def transcribe(self, wav, model, language_hint=None, language_code=None, timeout=30) -> ChatResult:
        system = STT_SYSTEM + (f" The speaker speaks {language_hint}." if language_hint else "")
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [
                {"inline_data": {"mime_type": "audio/wav", "data": base64.b64encode(wav).decode("ascii")}},
                {"text": "Transcribe this audio."}]}],
            "generationConfig": self._gen_config(model, 2048, 0.0),
        }
        res = self._generate(model, body, timeout)
        res.usage.audio_seconds = max(0.0, (len(wav) - 44) / 32000.0)
        res.text = strip_prompt_echo(res.text, system)
        return res

    def list_models(self, timeout=15) -> list[ModelInfo]:
        r = http.request("GET", f"{self.base_url}/models?pageSize=200", self.id, "", timeout,
                         headers=self._headers())
        try:
            items = r.json().get("models") or []
        except ValueError:
            return []
        out = []
        for it in items:
            if "generateContent" not in (it.get("supportedGenerationMethods") or []):
                continue
            mid = str(it.get("name", "")).removeprefix("models/")
            if not mid.startswith("gemini") or re.search(r"image|embedding|live|native-audio|computer-use|robotics|"
                                                         r"customtools", mid):
                continue
            if "tts" in mid:                                 # voices only: read aloud
                out.append(ModelInfo(id=mid, name=it.get("displayName") or mid, jobs=frozenset({TTS})))
                continue
            out.append(ModelInfo(id=mid, name=it.get("displayName") or mid,
                                 jobs=frozenset({STT, POLISH, COMMAND, VISION})))
        return sorted(out, key=lambda m: m.id)

    def warm(self) -> None:
        try:
            http.session().head(self.base_url + "/", timeout=(4, 4))
        except Exception:
            pass   # a head start only: the real request reports a connection problem

    def reachable(self, timeout: float = 4.0) -> bool:
        try:
            http.session().head(self.base_url + "/", timeout=(timeout, timeout))
            return True
        except Exception:
            return False

    def speak(self, text, model, voice=None, speed=1.0, timeout=30) -> tuple[bytes, str]:
        """Read aloud with a Gemini text-to-speech model -> (raw 24 kHz 16-bit PCM, mime)."""
        from parrot.backend.voice.tts.audio_codec import voice_for
        body = {
            "contents": [{"role": "user", "parts": [{"text": text}]}],
            "generationConfig": {
                "responseModalities": ["AUDIO"],
                "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice_for("gemini", voice)}}},
            },
        }
        data = http.post_json(f"{self.base_url}/models/{model}:generateContent", body, self._headers(), self.id,
                              model, timeout)
        for cand in data.get("candidates") or []:
            for part in ((cand.get("content") or {}).get("parts")) or []:
                blob = part.get("inlineData") or part.get("inline_data") if isinstance(part, dict) else None
                if blob and blob.get("data"):
                    return base64.b64decode(blob["data"]), str(blob.get("mimeType") or "audio/L16;rate=24000")
        raise AIError("Gemini returned no audio for that text.", provider=self.id, model=model)
