"""Every provider Parrot can use: what it's good at, where to get a key, default models per job.

Defaults are starting points: Settings → AI providers lists the provider's live models so users can pick
newer ones without an app update.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable

from parrot.backend.ai.providers.base import COMMAND, POLISH, STT, TTS, VISION, Provider, ProviderSpec

log = logging.getLogger(__name__)

_ALL_TEXT = frozenset({POLISH, COMMAND, VISION})

SPECS: dict[str, ProviderSpec] = {}
KINDS: dict[str, Callable[[ProviderSpec, str | None, str | None], Provider]] = {}   # extension kinds


def _spec(**kw) -> None:
    s = ProviderSpec(**kw)
    SPECS[s.id] = s


_spec(id="gemini", name="Google Gemini", kind="gemini", base_url="https://generativelanguage.googleapis.com/v1beta",
      tagline="Fast and multilingual. Best at keeping mixed languages (Hinglish, Tenglish…) as spoken.",
      badge="Free tier", key_url="https://aistudio.google.com/app/apikey", key_hint="AIza…",
      key_prefixes=("AIza",), jobs=frozenset({STT, POLISH, COMMAND, VISION, TTS}),
      # "-latest" names always point at Google's current model, so a retired version never breaks Parrot.
      # Lists are best first; Parrot uses the first one the account really has and keeps the next as backup.
      defaults={STT: "gemini-flash-lite-latest", POLISH: "gemini-flash-lite-latest", COMMAND: "gemini-flash-latest",
                VISION: "gemini-flash-latest", TTS: "gemini-2.5-flash-preview-tts"},
      suggestions={STT: ["gemini-flash-lite-latest", "gemini-3.5-flash-lite", "gemini-flash-latest",
                         "gemini-2.5-flash"],
                   POLISH: ["gemini-flash-lite-latest", "gemini-3.5-flash-lite", "gemini-3.1-flash-lite",
                            "gemini-2.5-flash-lite"],
                   COMMAND: ["gemini-flash-latest", "gemini-flash-lite-latest", "gemini-3.5-flash",
                             "gemini-2.5-flash"],
                   VISION: ["gemini-flash-latest", "gemini-flash-lite-latest", "gemini-3.5-flash",
                            "gemini-2.5-flash"],
                   # best first: the newest voice models answer about twice as fast as the 2.5 previews
                   TTS: ["gemini-3.8-flash-lite-tts", "gemini-3.8-flash-tts", "gemini-3.1-flash-tts-preview",
                         "gemini-2.5-flash-preview-tts", "gemini-2.5-pro-preview-tts"]})

_spec(id="openai", name="OpenAI", kind="openai", base_url="https://api.openai.com/v1",
      tagline="Accurate speech-to-text, great writing and natural voices. The all-rounder.",
      badge="All-in-one", key_url="https://platform.openai.com/api-keys", key_hint="sk-…",
      key_prefixes=("sk-proj-", "sk-svcacct-", "sk-admin-", "sk-"),
      jobs=frozenset({STT, POLISH, COMMAND, VISION, TTS}),
      # Lists are best first; Parrot uses the first one the account really has. Models OpenAI has announced
      # the end of are not here and not used at all (RETIRED below). OpenAI reads aloud through its Realtime
      # model: the /audio/speech voices stop on 6 Jan 2027.
      # Clean-up is waited on after every dictation, so it gets the quickest model that writes as well:
      # measured on 5 Dec 2026 with Parrot's own prompt, gpt-5.4-mini 0.9 s against 1.5 s for gpt-6-luna
      # (same text from both, also for Hindi in English letters). Thinking less did not make gpt-6-luna faster.
      defaults={STT: "gpt-transcribe", POLISH: "gpt-5.4-mini", COMMAND: "gpt-5.6-terra",
                VISION: "gpt-6-luna", TTS: "gpt-realtime-2.1-mini"},
      suggestions={STT: ["gpt-transcribe"],
                   POLISH: ["gpt-5.4-mini", "gpt-6-luna", "gpt-5.6-luna"],
                   COMMAND: ["gpt-6.1-terra", "gpt-5.6-terra", "gpt-6-luna"],
                   VISION: ["gpt-6-luna", "gpt-5.6-luna"],
                   TTS: ["gpt-realtime-2.1-mini"]})

_spec(id="xai", name="xAI Grok", kind="xai", base_url="https://api.x.ai/v1",
      tagline="Grok: quick answers, image understanding, speech-to-text and natural voices.",
      badge="Voice", key_url="https://console.x.ai/", key_hint="xai-…", key_prefixes=("xai-",),
      jobs=frozenset({STT, POLISH, COMMAND, VISION, TTS}),
      # Names from xAI's model page on 26 Nov 2026. Clean-up is waited on, so it gets the model that does not
      # stop to think. The grok-4-fast names are no longer listed there; they stay last for accounts that
      # still have them. A spoken instruction is waited on too: measured on 5 Dec 2026 ("rewrite this email
      # with action items"), the non-reasoning model answered in 1.0 s and grok-4.3 in 11 to 15 s, with the
      # same content. Screen questions keep grok-4.3.
      defaults={STT: "grok-voice-transcribe-2.0", POLISH: "grok-4.20-0309-non-reasoning",
                COMMAND: "grok-4.20-0309-non-reasoning", VISION: "grok-4.3", TTS: "grok-tts"},
      suggestions={STT: ["grok-voice-transcribe-2.0"],
                   POLISH: ["grok-4.20-0309-non-reasoning", "grok-4.3", "grok-4-fast-non-reasoning"],
                   COMMAND: ["grok-4.20-0309-non-reasoning", "grok-4-fast-non-reasoning", "grok-4.3", "grok-4.7"],
                   VISION: ["grok-4.3", "grok-4.7", "grok-4-fast-non-reasoning"],
                   TTS: ["grok-tts"]})

_spec(id="anthropic", name="Anthropic Claude", kind="anthropic", base_url="https://api.anthropic.com",
      tagline="Claude: careful, natural writing and excellent answers and screen understanding.",
      badge="Best writing", key_url="https://console.anthropic.com/settings/keys", key_hint="sk-ant-…",
      key_prefixes=("sk-ant-",), jobs=_ALL_TEXT,
      # Clean-up is a short job someone is waiting on: the small fast model. Commands, answers and screen
      # questions keep the most capable one.
      defaults={POLISH: "claude-haiku-4-5", COMMAND: "claude-opus-5-5", VISION: "claude-opus-5-5"},
      suggestions={POLISH: ["claude-haiku-4-5", "claude-sonnet-5-5", "claude-opus-5-5"],
                   COMMAND: ["claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-4-5"],
                   VISION: ["claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-4-5"]})

_spec(id="groq", name="Groq", kind="openai", base_url="https://api.groq.com/openai/v1",
      tagline="Blazing fast Whisper speech-to-text and open models. Text appears almost instantly.",
      badge="Fastest", key_url="https://console.groq.com/keys", key_hint="gsk_…", key_prefixes=("gsk_",),
      jobs=frozenset({STT, POLISH, COMMAND, VISION}),
      defaults={STT: "whisper-large-v3-turbo", POLISH: "llama-3.3-70b-versatile",
                COMMAND: "llama-3.3-70b-versatile", VISION: "meta-llama/llama-4-scout-17b-16e-instruct"},
      suggestions={STT: ["whisper-large-v3-turbo", "whisper-large-v3"],
                   POLISH: ["llama-3.3-70b-versatile", "openai/gpt-oss-20b", "llama-3.1-8b-instant"],
                   COMMAND: ["llama-3.3-70b-versatile", "openai/gpt-oss-120b"],
                   VISION: ["meta-llama/llama-4-scout-17b-16e-instruct"]})

_spec(id="openrouter", name="OpenRouter", kind="openai", base_url="https://openrouter.ai/api/v1",
      tagline="One key for hundreds of models from every lab. Switch any time.",
      badge="Any model", key_url="https://openrouter.ai/keys", key_hint="sk-or-…", key_prefixes=("sk-or-",),
      jobs=_ALL_TEXT,
      defaults={POLISH: "google/gemini-2.5-flash-lite", COMMAND: "anthropic/claude-sonnet-4.5",
                VISION: "google/gemini-2.5-flash"},
      suggestions={POLISH: ["google/gemini-2.5-flash-lite", "openai/gpt-4.1-mini", "meta-llama/llama-3.3-70b-instruct"],
                   COMMAND: ["anthropic/claude-sonnet-4.5", "openai/gpt-4.1", "google/gemini-2.5-pro"],
                   VISION: ["google/gemini-2.5-flash", "openai/gpt-4.1-mini"]})

_spec(id="mistral", name="Mistral", kind="openai", base_url="https://api.mistral.ai/v1",
      tagline="European models with excellent French, German and Spanish, plus Voxtral speech-to-text.",
      badge="EU", key_url="https://console.mistral.ai/api-keys", key_hint="Mistral API key",
      jobs=frozenset({STT, POLISH, COMMAND, VISION}),
      defaults={STT: "voxtral-mini-latest", POLISH: "mistral-small-latest", COMMAND: "mistral-medium-latest",
                VISION: "mistral-medium-latest"},
      suggestions={STT: ["voxtral-mini-latest"], POLISH: ["mistral-small-latest", "ministral-8b-latest"],
                   COMMAND: ["mistral-medium-latest", "mistral-large-latest"], VISION: ["mistral-medium-latest"]})

_spec(id="deepseek", name="DeepSeek", kind="openai", base_url="https://api.deepseek.com/v1",
      tagline="Very low cost, strong writing and reasoning.", badge="Low cost",
      key_url="https://platform.deepseek.com/api_keys", key_hint="sk-…", jobs=frozenset({POLISH, COMMAND}),
      defaults={POLISH: "deepseek-chat", COMMAND: "deepseek-chat"},
      suggestions={POLISH: ["deepseek-chat"], COMMAND: ["deepseek-chat", "deepseek-reasoner"]})

_spec(id="ollama", name="Ollama", kind="openai", base_url="http://localhost:11434/v1",
      tagline="Run open models on this computer: private and free. Pair with offline speech-to-text.",
      badge="Private", key_url="https://ollama.com/download", needs_key=False, local=True, jobs=_ALL_TEXT,
      defaults={POLISH: "llama3.2", COMMAND: "llama3.1", VISION: "llama3.2-vision"},
      suggestions={POLISH: ["llama3.2", "qwen2.5", "gemma3"], COMMAND: ["llama3.1", "qwen2.5", "gemma3"],
                   VISION: ["llama3.2-vision", "gemma3"]})

_spec(id="lmstudio", name="LM Studio", kind="openai", base_url="http://localhost:1234/v1",
      tagline="Use whatever model LM Studio is serving on this computer.", badge="Private",
      key_url="https://lmstudio.ai/", needs_key=False, local=True, jobs=_ALL_TEXT, defaults={}, suggestions={})

_spec(id="azure", name="Azure OpenAI", kind="openai", base_url="",
      tagline="Your organization's Azure OpenAI resource (uses your deployment names as models).",
      badge="Enterprise", key_url="https://portal.azure.com/", key_hint="Azure key", needs_base_url=True,
      auth_header="api-key", jobs=frozenset({STT, POLISH, COMMAND, VISION, TTS}), defaults={}, suggestions={})

_spec(id="custom", name="Custom (OpenAI-compatible)", kind="openai", base_url="",
      tagline="Any server that speaks the OpenAI API: vLLM, LiteLLM, Together, Fireworks, a company gateway…",
      badge="Advanced", key_hint="API key (if needed)", needs_key=False, needs_base_url=True,
      jobs=frozenset({STT, POLISH, COMMAND, VISION, TTS}), defaults={}, suggestions={})

_spec(id="local", name="Offline speech-to-text", kind="local",
      tagline="Whisper on this computer: dictation works with no internet and no account.",
      badge="Offline", needs_key=False, local=True, jobs=frozenset({STT}),
      defaults={STT: "small"}, suggestions={STT: ["base", "small", "large-v3-turbo"]})

# Models a provider has announced the end of and Parrot no longer uses, offers or keeps as someone's choice,
# from the day the replacement works here (not from the day they stop). Matched against the whole model id.
# OpenAI (its deprecations page, read 26 Nov and 2 Dec 2026): gpt-5, -mini, -nano stop on 11 Dec 2026; the
# /audio/speech voices on 6 Jan 2027; gpt-4.1, gpt-4.1-mini, gpt-4o-mini on 14 Jan; the gpt-4o transcribe
# models and whisper-1 on 26 Feb. A dated snapshot ("-2025-04-14") goes with its model.
RETIRED = {"openai": re.compile(r"(tts-1(-hd)?|gpt-4o-mini-tts|gpt-5(-mini|-nano)?|gpt-4\.1(-mini)?|gpt-4o-mini|"
                                r"gpt-4o(-mini)?-transcribe|whisper-1)(-\d[\w-]*)?", re.I)}


def retired(pid: str, model: str) -> bool:
    pattern = RETIRED.get(pid)
    return bool(pattern and model and pattern.fullmatch(model))


# Automatic routing order. Gemini, OpenAI and Grok lead: each does speech-to-text, writing, screen questions
# and read-aloud with one key, so a single sign-up covers everything Parrot does. Mutable, so an extension can
# put its provider first.
ORDER = ["gemini", "openai", "xai", "anthropic", "groq", "openrouter", "mistral", "deepseek", "ollama",
         "lmstudio", "azure", "custom", "local"]
# Providers offered in onboarding, and the groups on the AI providers page
ONBOARDING = ["gemini", "openai", "xai", "anthropic", "groq", "openrouter", "mistral", "ollama", "custom"]
GROUPS = {"main": ["gemini", "openai", "xai", "anthropic", "groq", "openrouter"],
          "more": ["mistral", "deepseek", "azure", "custom"],
          "local": ["ollama", "lmstudio"]}


def detect_provider(key: str) -> str | None:
    """Which provider a pasted key belongs to (by its prefix), or None if it can't be told."""
    k = (key or "").strip()
    if not k:
        return None
    best, best_len = None, 0
    for pid in ORDER:
        for prefix in SPECS[pid].key_prefixes:
            if k.startswith(prefix) and len(prefix) > best_len:
                best, best_len = pid, len(prefix)
    return best


def looks_like_key(key: str) -> bool:
    k = (key or "").strip()
    return len(k) >= 16 and not re.search(r"\s", k)


def build(spec: ProviderSpec, api_key: str | None, base_url: str | None = None) -> Provider:
    if spec.kind in KINDS:
        return KINDS[spec.kind](spec, api_key, base_url)
    if spec.kind == "anthropic":
        from parrot.backend.ai.providers.anthropic_provider import AnthropicProvider
        return AnthropicProvider(spec, api_key, base_url)
    if spec.kind == "gemini":
        from parrot.backend.ai.providers.gemini import GeminiProvider
        return GeminiProvider(spec, api_key, base_url)
    if spec.kind == "local":
        from parrot.backend.ai.providers.local_whisper import LocalWhisperProvider
        return LocalWhisperProvider(spec, api_key, base_url)
    if spec.kind == "xai":
        from parrot.backend.ai.providers.xai import XaiProvider
        return XaiProvider(spec, api_key, base_url)
    from parrot.backend.ai.providers.openai_compat import OpenAICompatProvider
    return OpenAICompatProvider(spec, api_key, base_url)


# --------------------------------------------------------------------------- extensions
def add_spec(spec: ProviderSpec, builder: Callable | None = None, featured: bool = False) -> None:
    """Register a provider that isn't built in. `builder(spec, api_key, base_url) -> Provider` handles a new
    `spec.kind`; a spec of a built-in kind ("openai", ...) needs none. `featured` puts it first everywhere:
    automatic routing, onboarding and the top of the AI providers page."""
    SPECS[spec.id] = spec
    if builder is not None:
        KINDS[spec.kind] = builder
    for seq in (ORDER, ONBOARDING, GROUPS["main"]):
        if spec.id in seq:
            seq.remove(spec.id)
        if featured:
            seq.insert(0, spec.id)
        else:
            seq.append(spec.id)


def _load_extensions() -> None:
    """A `parrot_ext` package on the path (a company build, a private gateway) adds providers through
    `parrot_ext.register(add_spec)`. Parrot itself ships without one."""
    try:
        import parrot_ext  # type: ignore[import-not-found]
    except ImportError:
        return
    try:
        parrot_ext.register(add_spec)
        log.info("extensions: %s", ", ".join(getattr(parrot_ext, "PROVIDERS", ()) or ("parrot_ext",)))
    except Exception:
        log.exception("extension parrot_ext failed to register")


_load_extensions()
