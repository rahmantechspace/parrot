"""Anthropic (Claude) through the official `anthropic` SDK.

- Effort per job: dictation clean-up runs at "low" effort (fast), commands and screen questions at "medium".
- Models that support it get the server-side refusal fallback (`fallbacks: "default"`), so a safety
  decline on one model is retried on another inside the same request.
- The router owns retries and failover, so the SDK's own retries are off.
"""

from __future__ import annotations

import base64
import logging
import re
import threading
from typing import Any

from parrot.backend.ai.providers.base import COMMAND, POLISH, VISION, ChatResult, ModelInfo, Provider, Usage
from parrot.backend.ai.transport.errors import (
    AIError,
    AuthError,
    ModelError,
    NetworkError,
    QuotaError,
    RateLimitError,
    RefusalError,
    RetryableError,
)

log = logging.getLogger(__name__)

# Models with adaptive thinking + effort, where temperature is not accepted.
_EFFORT = re.compile(r"claude-(opus-(4-[5-9]|5)|sonnet-5|fable|mythos)", re.I)
# Models that accept the "default" server-side fallback form.
_FALLBACK = re.compile(r"claude-(opus-5|fable-5-1|sonnet-5-5)", re.I)
FALLBACK_BETA = "server-side-fallback-2026-07-01"


class _Passed(Exception):
    """Carries an error raised by the caller's `on_text` out of the block that maps Anthropic's own errors."""

    def __init__(self, error: Exception):
        super().__init__(str(error))
        self.error = error


class AnthropicProvider(Provider):
    def __init__(self, spec, api_key=None, base_url=None):
        super().__init__(spec, api_key, base_url)
        self._client = None
        self._lock = threading.Lock()

    def client(self):
        with self._lock:
            if self._client is None:
                import anthropic
                kw: dict[str, Any] = {"api_key": self.api_key or None, "max_retries": 0, "timeout": 60.0}
                if self.base_url and self.base_url != self.spec.base_url:
                    kw["base_url"] = self.base_url
                self._client = anthropic.Anthropic(**kw)
            return self._client

    def _map_error(self, e: Exception, model: str) -> AIError:
        import anthropic
        kw: dict[str, Any] = {"provider": self.id, "model": model}
        status = getattr(e, "status_code", None)
        msg = str(getattr(e, "message", "") or e)
        low = msg.lower()
        if isinstance(e, anthropic.AuthenticationError):
            return AuthError("Anthropic rejected the API key. Check it in Settings → AI providers.", status=status, **kw)
        if isinstance(e, anthropic.PermissionDeniedError):
            return ModelError(f"Your Anthropic key can't use {model}.", status=status, **kw)
        if isinstance(e, anthropic.NotFoundError):
            return ModelError(f"Anthropic doesn't offer {model} (or it was retired).", status=status, **kw)
        if isinstance(e, anthropic.RateLimitError):
            # rest this model for as long as Anthropic says, like every other provider's rate limit
            try:
                wait_s = float(e.response.headers.get("retry-after") or "")
            except (AttributeError, TypeError, ValueError):
                wait_s = 30.0
            return RateLimitError(f"Anthropic's limit for {model or 'this model'} is used up for now.",
                                  retry_s=max(5.0, min(wait_s, 3600.0)), status=status, **kw)
        if isinstance(e, anthropic.BadRequestError):
            if "credit balance" in low or "billing" in low:
                return QuotaError("Your Anthropic account is out of credit. Top it up, or switch provider.",
                                  status=status, **kw)
            return AIError(f"Anthropic couldn't handle that request: {msg[:160]}", status=status, **kw)
        if isinstance(e, anthropic.APITimeoutError):
            return RetryableError("Anthropic took too long to answer.", **kw)
        if isinstance(e, anthropic.APIConnectionError):
            return NetworkError("Can't reach Anthropic. Check your internet connection.", **kw)
        if isinstance(e, anthropic.APIStatusError):
            if status and status >= 500:
                return RetryableError(f"Anthropic is busy ({status}). Trying again…", status=status, **kw)
            return AIError(f"Anthropic error {status}: {msg[:160]}", status=status, **kw)
        return AIError(f"Anthropic request failed: {msg[:160]}", **kw)

    @staticmethod
    def _content(m):
        if m.image is None:
            return m.text
        mime = "image/png" if m.image[:8] == b"\x89PNG\r\n\x1a\n" else "image/jpeg"
        return [{"type": "image", "source": {"type": "base64", "media_type": mime,
                                             "data": base64.standard_b64encode(m.image).decode("ascii")}},
                {"type": "text", "text": m.text}]

    def _request(self, model: str, system: str, messages, max_tokens: int, job: str) -> dict:
        kw: dict = {"model": model, "messages": [{"role": m.role, "content": self._content(m)} for m in messages]}
        if system:
            kw["system"] = system
        if _EFFORT.search(model):
            # Thinking counts toward max_tokens: leave room for it.
            kw["max_tokens"] = max(4000, max_tokens * 2)
            kw["output_config"] = {"effort": "low" if job == POLISH else "medium"}
        else:
            kw["max_tokens"] = max_tokens
            kw["temperature"] = 0.1 if job == POLISH else 0.2
        return kw

    def _result(self, resp, model: str) -> ChatResult:
        if getattr(resp, "stop_reason", None) == "refusal":
            raise RefusalError("Claude declined that request.", provider=self.id, model=model)
        text = "".join(getattr(b, "text", "") for b in resp.content if getattr(b, "type", "") == "text")
        u = getattr(resp, "usage", None)
        usage = Usage(int(getattr(u, "input_tokens", 0) or 0), int(getattr(u, "output_tokens", 0) or 0))
        return ChatResult(text=text.strip(), model=getattr(resp, "model", model) or model, provider=self.id,
                          usage=usage)

    def chat(self, model, system, messages, max_tokens=2000, timeout=45, job=COMMAND) -> ChatResult:
        kw = self._request(model, system, messages, max_tokens, job)
        client = self.client().with_options(timeout=timeout)
        try:
            if _FALLBACK.search(model):
                resp = client.beta.messages.create(betas=[FALLBACK_BETA], fallbacks="default", **kw)
            else:
                resp = client.messages.create(**kw)
        except Exception as e:
            raise self._map_error(e, model) from e
        return self._result(resp, model)

    def chat_stream(self, model, system, messages, on_text, max_tokens=2000, timeout=45, job=COMMAND) -> ChatResult:
        kw = self._request(model, system, messages, max_tokens, job)
        client = self.client().with_options(timeout=timeout)
        try:
            if _FALLBACK.search(model):
                opened = client.beta.messages.stream(betas=[FALLBACK_BETA], fallbacks="default", **kw)
            else:
                opened = client.messages.stream(**kw)
            with opened as stream:
                for piece in stream.text_stream:
                    if piece:
                        try:
                            on_text(piece)
                        except Exception as shown:            # the caller's own fault is not Anthropic's
                            raise _Passed(shown) from shown
                resp = stream.get_final_message()
        except _Passed as p:
            raise p.error from None
        except Exception as e:
            raise self._map_error(e, model) from e
        return self._result(resp, model)

    def list_models(self, timeout=15) -> list[ModelInfo]:
        try:
            page = self.client().with_options(timeout=timeout).models.list(limit=100)
            ids = [m.id for m in page]
        except Exception as e:
            raise self._map_error(e, "") from e
        return [ModelInfo(id=i, name=i, jobs=frozenset({POLISH, COMMAND, VISION})) for i in ids]

    def _address(self) -> str:
        return (self.base_url or "https://api.anthropic.com").rstrip("/") + "/"

    def warm(self) -> None:
        try:
            from parrot.backend.ai.transport import http
            http.session().head(self._address(), timeout=(4, 4))
        except Exception:
            pass   # a head start only: the real request reports a connection problem

    def reachable(self, timeout: float = 4.0) -> bool:
        try:
            from parrot.backend.ai.transport import http
            http.session().head(self._address(), timeout=(timeout, timeout))
            return True
        except Exception:
            return False
