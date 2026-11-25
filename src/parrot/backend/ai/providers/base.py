"""The provider interface every AI backend implements, plus the shared request/response types."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field

# Jobs Parrot routes to models
STT, POLISH, COMMAND, VISION, TTS = "stt", "polish", "command", "vision", "tts"
JOBS = (STT, POLISH, COMMAND, VISION, TTS)
JOB_LABELS = {
    STT: "Speech to text",
    POLISH: "Dictation clean-up",
    COMMAND: "Commands & answers",
    VISION: "Screen questions",
    TTS: "Read aloud",
}


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    audio_seconds: float = 0.0
    characters: int = 0


@dataclass
class ChatResult:
    text: str
    model: str
    provider: str
    usage: Usage = field(default_factory=Usage)


@dataclass
class Message:
    role: str                         # "user" | "assistant"
    text: str
    image: bytes | None = None     # JPEG/PNG bytes (user messages only)


@dataclass(frozen=True)
class ModelInfo:
    id: str
    name: str = ""
    jobs: frozenset = frozenset()     # jobs this model can do (best guess when the API doesn't say)


@dataclass(frozen=True)
class ProviderSpec:
    """Static description of a provider (shown on its card in onboarding / Settings)."""

    id: str
    name: str
    tagline: str
    kind: str                           # "openai" | "xai" | "anthropic" | "gemini" | "local"
    base_url: str = ""
    key_url: str = ""                   # where to get a key
    key_hint: str = ""                  # placeholder in the key field
    key_prefixes: tuple = ()            # used to recognise a pasted key
    needs_key: bool = True
    needs_base_url: bool = False        # Azure / custom: the user enters an endpoint
    auth_header: str = "bearer"         # "bearer" | "api-key"
    jobs: frozenset = frozenset()
    defaults: dict = field(default_factory=dict)      # job -> default model
    suggestions: dict = field(default_factory=dict)   # job -> [model, ...] shown in the picker
    local: bool = False                 # runs on this computer (private, works offline)
    badge: str = ""                     # short marketing badge ("Fastest", "Free tier", ...)


class Provider:
    """One configured provider (spec + key + endpoint). Methods raise parrot.backend.ai.transport.errors.AIError subclasses."""

    def __init__(self, spec: ProviderSpec, api_key: str | None = None, base_url: str | None = None):
        self.spec = spec
        self.api_key = api_key or ""
        self.base_url = (base_url or spec.base_url or "").rstrip("/")

    @property
    def id(self) -> str:
        return self.spec.id

    def supports(self, job: str) -> bool:
        return job in self.spec.jobs

    # --- jobs (override what the provider can do)
    def chat(self, model: str, system: str, messages: list[Message], max_tokens: int = 2000,
             timeout: float = 45, job: str = COMMAND) -> ChatResult:
        raise NotImplementedError

    def chat_stream(self, model: str, system: str, messages: list[Message], on_text: Callable[[str], None],
                    max_tokens: int = 2000, timeout: float = 45, job: str = COMMAND) -> ChatResult:
        """`chat`, handing each piece of the answer to `on_text` as it is written. Returns the whole answer.
        A provider without streaming answers in one piece."""
        res = self.chat(model, system, messages, max_tokens, timeout, job)
        if res.text:
            on_text(res.text)
        return res

    def transcribe(self, wav: bytes, model: str, language_hint: str | None = None,
                   language_code: str | None = None, timeout: float = 30) -> ChatResult:
        raise NotImplementedError

    def speak(self, text: str, model: str, voice: str | None = None, speed: float = 1.0,
              timeout: float = 30) -> tuple[bytes, str]:
        """-> (audio bytes, mime type)."""
        raise NotImplementedError

    def list_models(self, timeout: float = 15) -> list[ModelInfo]:
        return []

    def warm(self) -> None:
        """Open the connection ahead of a request (TLS handshakes are the biggest latency cost)."""

    def reachable(self, timeout: float = 4.0) -> bool:
        return True


# --------------------------------------------------------------------------- speech-to-text hygiene
_CONTEXT_HEADER = re.compile(r"(?im)^\s*(context|prompt|instructions?)\s*:\s*#*\s*$|#{2,}")


def _words(s: str) -> list[str]:
    return re.sub(r"[^\w\s]+", " ", s.lower()).split()


def strip_prompt_echo(text: str, prompt: str | None) -> str:
    """Speech models sometimes read their own instructions back when they hear only noise or silence
    ("context: ### The speaker speaks English, Telugu and Hindi..."). Remove those parts, keep the speech."""
    if not text:
        return text
    t = _CONTEXT_HEADER.sub(" ", text)
    t = re.sub(r"(?i)\bcontext\s*:\s*", " ", t) if "###" in text else t
    if prompt:
        vocab = set(_words(prompt))
        kept = []
        for sent in re.split(r"(?<=[.!?])\s+|\n+", t):
            w = _words(sent)
            if len(w) >= 3 and sum(x in vocab for x in w) / len(w) >= 0.8:
                continue                                  # this sentence is the instructions read back
            kept.append(sent.strip())
        t = " ".join(k for k in kept if k)
    return re.sub(r"\s{2,}", " ", t).strip()
