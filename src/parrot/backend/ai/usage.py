"""Local usage and cost tracking, for any provider.

Every AI call is metered here (tokens, audio seconds, characters, errors, latency). Costs are estimated
from a built-in price list (USD per million tokens / per audio minute) that users can't be billed by -
it's for awareness. With a monthly budget set in Settings, Parrot warns at 80% and 95%.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from parrot.backend.storage.files import read_json, write_json

log = logging.getLogger(__name__)

# Live prices a provider (or an extension) knows better than the built-in list: fn(route) -> ($/1M input tokens,
# $/1M output tokens) or None. Asked first, in order.
PRICE_HOOKS: list[Callable[[str], tuple | None]] = []


def register_prices(fn: Callable[[str], tuple | None]) -> None:
    if fn not in PRICE_HOOKS:
        PRICE_HOOKS.append(fn)

# Prices read from the providers' own pricing pages on 26 Nov 2026 (standard tier, short prompts). They are for
# awareness: nobody is billed from this list. Re-read the pages before each release (CHECKLIST.md, section 6).
#
# (input $/1M tokens, output $/1M tokens) - matched by regex on "provider:model", first hit wins, so a specific
# name comes before the family it belongs to.
TOKEN_PRICES = [
    (r"anthropic:claude-opus-5-5", 4.0, 20.0), (r"anthropic:claude-opus", 5.0, 25.0),
    (r"anthropic:claude-sonnet-5", 2.0, 10.0), (r"anthropic:claude-sonnet", 3.0, 15.0),
    (r"anthropic:claude-haiku", 1.0, 5.0), (r"anthropic:claude-fable", 10.0, 50.0),
    (r"openai:gpt-6-luna", 0.10, 0.50), (r"openai:gpt-5\.6-luna", 0.20, 1.20), (r"openai:gpt-6\.1-terra", 1.0, 5.0),
    (r"openai:gpt-5\.6-terra", 2.0, 12.0), (r"openai:gpt-5\.6-sol", 4.0, 20.0), (r"openai:gpt-6\.2-astra", 8.0, 40.0),
    (r"openai:gpt-6[\d.]*-astra", 10.0, 50.0), (r"openai:gpt-6[\d.]*-sol", 2.0, 10.0),
    (r"openai:gpt-4\.1-nano", 0.10, 0.40), (r"openai:gpt-4\.1-mini", 0.40, 1.60), (r"openai:gpt-4\.1", 2.0, 8.0),
    (r"openai:gpt-4o-mini", 0.15, 0.60), (r"openai:gpt-4o", 2.5, 10.0), (r"openai:gpt-5-nano", 0.05, 0.40),
    (r"openai:gpt-5-mini", 0.25, 2.0),
    (r"openai:gpt-5\.4-mini", 0.75, 4.50),                   # OpenAI's model page, read on 5 Dec 2026
    (r"openai:gpt-5", 1.25, 10.0),
    (r"gemini:gemini-2\.5-flash-lite", 0.10, 0.40), (r"gemini:gemini-3\.1-flash-lite", 0.25, 1.50),
    (r"gemini:.*flash-lite", 0.30, 2.50),                    # 3.5 flash-lite, and what "-latest" points at
    (r"gemini:gemini-2\.5-flash", 0.30, 2.50), (r"gemini:gemini-3-flash", 0.50, 3.00),
    (r"gemini:.*flash", 0.75, 3.75),                         # 3.6 / 3.8 flash and "-latest"; see PRICE_CHANGES
    (r"gemini:gemini-4-(carbon|argon)", 4.0, 20.0), (r"gemini:gemini-4-neon", 3.0, 15.0),
    (r"gemini:gemini-4-hydrogen", 1.50, 7.50), (r"gemini:.*pro", 2.0, 12.0),
    (r"groq:llama-3\.3-70b", 0.59, 0.79), (r"groq:llama-3\.1-8b", 0.05, 0.08), (r"groq:", 0.2, 0.6),
    (r"xai:grok-4\.(3|20)", 1.25, 2.50), (r"xai:grok-4-fast", 0.20, 0.50), (r"xai:grok-3-mini", 0.30, 0.50),
    (r"xai:", 2.0, 6.0),                                     # grok-4.5 to 4.7
    (r"deepseek:", 0.27, 1.10), (r"mistral:.*small", 0.10, 0.30), (r"mistral:", 0.40, 2.0),
    (r"(ollama|lmstudio|local):", 0.0, 0.0),
]
# Prices a provider has announced for a later date: (first day "YYYY-MM-DD", regex, input, output). Asked before
# TOKEN_PRICES once that day has come.
PRICE_CHANGES = [
    ("2027-01-01", r"gemini:gemini-3\.[68]-flash(?!-lite)|gemini:gemini-flash-latest", 1.50, 7.50),
]
# $ per audio minute (speech-to-text). Gemini bills its speech-to-text as tokens, priced above.
AUDIO_PRICES = [(r"openai:gpt-transcribe", 0.0045), (r"openai:gpt-4o-mini-transcribe", 0.003), (r"openai:", 0.006),
                (r"xai:", 0.10 / 60),                        # $0.10 an hour
                (r"groq:whisper-large-v3-turbo", 0.0007), (r"groq:", 0.0019), (r"mistral:", 0.001),
                (r"local:", 0.0)]
# $ per 1M characters read aloud. OpenAI and xAI publish a price per character. Gemini bills its voices per
# token of audio; the figures here are that price worked out at about 25 tokens a second and 15 characters a
# second of speech, so they are a rougher estimate than the rest. OpenAI's Realtime voice is billed per token
# too: one measured sentence (2 Dec 2026: 51 characters, 66 audio + 56 text tokens out, 72 in) comes to about
# $29 per 1M characters at $20 / $2.40 / $0.60 per 1M tokens.
CHAR_PRICES = [(r"openai:gpt-realtime-[\d.]+-mini", 29.0),
               (r"openai:gpt-4o-mini-tts", 12.0), (r"openai:tts-1-hd", 30.0), (r"openai:", 15.0),
               (r"xai:", 15.0),
               (r"gemini:.*flash-lite-tts", 10.0), (r"gemini:gemini-3\.8-flash-tts", 15.0), (r"gemini:.*tts", 33.0)]


def _lookup(table, route: str):
    for row in table:
        if re.search(row[0], route, re.I):
            return row[1:]
    return None


def _token_price(route: str, now: float | None = None):
    today = datetime.fromtimestamp(time.time() if now is None else now).strftime("%Y-%m-%d")
    for since, pattern, cost_in, cost_out in PRICE_CHANGES:
        if today >= since and re.search(pattern, route, re.I):
            return cost_in, cost_out
    return _lookup(TOKEN_PRICES, route) or _via_reseller(route, now)


# OpenRouter names a model "maker/model" and charges about what its maker does. Without this, everything asked
# through OpenRouter counted as free and the monthly budget alert never came.
_MAKERS = {"google": "gemini", "anthropic": "anthropic", "openai": "openai", "x-ai": "xai", "mistralai": "mistral",
           "deepseek": "deepseek"}


def _via_reseller(route: str, now: float | None = None):
    provider, _, model = route.partition(":")
    maker, _, name = model.partition("/")
    if provider != "openrouter" or maker not in _MAKERS or not name:
        return None
    for spelling in (name, name.replace(".", "-")):         # "claude-sonnet-4.5" is "claude-sonnet-4-5" at home
        price = _token_price(f"{_MAKERS[maker]}:{spelling}", now)
        if price:
            return price
    return None


def estimate_cost(route: str, input_tokens=0, output_tokens=0, audio_seconds=0.0, characters=0,
                  now: float | None = None) -> float | None:
    """What a request cost in USD, or None when Parrot has no price for the route."""
    cost, known = 0.0, False
    if input_tokens or output_tokens:
        p = next((r for r in (h(route) for h in PRICE_HOOKS) if r), None) or _token_price(route, now)
        if p:
            cost += input_tokens / 1e6 * p[0] + output_tokens / 1e6 * p[1]
            known = True
    if audio_seconds:
        p = _lookup(AUDIO_PRICES, route)
        if p:
            cost += audio_seconds / 60.0 * p[0]
            known = True
    if characters:
        p = _lookup(CHAR_PRICES, route)
        if p:
            cost += characters / 1e6 * p[0]
            known = True
    return cost if known else None


class UsageTracker:
    KEEP_DAYS = 120

    def __init__(self, settings, path: Path, clock=time.time):
        self.settings = settings
        self.path = Path(path)
        self.clock = clock
        self._lock = threading.RLock()
        self._dirty = False
        self._save_timer: threading.Timer | None = None
        self.data = self._load()
        self.on_alert: Callable[[str, str], None] | None = None     # (level, message), set by the app

    # ------------------------------------------------------------------ storage
    def _load(self) -> dict:
        try:
            d = read_json(self.path)
            if isinstance(d, dict) and isinstance(d.get("days"), dict):
                return d
        except FileNotFoundError:
            pass
        except Exception:
            log.exception("usage file unreadable; starting fresh")
        return {"days": {}, "alerts": {}}

    def save(self) -> None:
        with self._lock:
            cutoff = (datetime.fromtimestamp(self.clock()) - timedelta(days=self.KEEP_DAYS)).strftime("%Y-%m-%d")
            for k in [k for k in self.data["days"] if k < cutoff]:
                del self.data["days"][k]
            write_json(self.path, self.data, indent=1)
            self._dirty = False

    def flush(self) -> None:
        if self._dirty:
            try:
                self.save()
            except Exception:
                log.exception("usage save failed")

    def _schedule_save(self) -> None:
        with self._lock:
            self._dirty = True
            if self._save_timer is None or not self._save_timer.is_alive():
                self._save_timer = threading.Timer(5.0, self.flush)
                self._save_timer.daemon = True
                self._save_timer.start()

    # ------------------------------------------------------------------ recording
    def _day(self, ts: float | None = None) -> dict:
        key = datetime.fromtimestamp(ts or self.clock()).strftime("%Y-%m-%d")
        return self.data["days"].setdefault(key, {"routes": {}, "dictations": 0, "words": 0})

    def record(self, job: str, provider: str, model: str, usage, ok: bool = True, error: str | None = None,
               ms: int = 0) -> None:
        route = f"{provider}:{model}"
        with self._lock:
            day = self._day()
            row = day["routes"].setdefault(route, {"requests": 0, "errors": 0, "in": 0, "out": 0, "audio_s": 0.0,
                                                   "chars": 0, "cost": 0.0, "ms": 0, "jobs": {}})
            row["requests"] += 1
            row["jobs"][job] = row["jobs"].get(job, 0) + 1
            if not ok:
                row["errors"] += 1
                row["last_error"] = (error or "")[:200]
            else:
                row["in"] += int(getattr(usage, "input_tokens", 0) or 0)
                row["out"] += int(getattr(usage, "output_tokens", 0) or 0)
                row["audio_s"] += float(getattr(usage, "audio_seconds", 0) or 0)
                row["chars"] += int(getattr(usage, "characters", 0) or 0)
                c = estimate_cost(route, getattr(usage, "input_tokens", 0), getattr(usage, "output_tokens", 0),
                                  getattr(usage, "audio_seconds", 0), getattr(usage, "characters", 0),
                                  now=self.clock())
                if c:
                    row["cost"] += c
            row["ms"] += int(ms)
        self._schedule_save()
        if ok:
            self.check_budget()

    def record_tts_chars(self, provider: str, model: str, chars: int) -> None:
        from parrot.backend.ai.providers.base import TTS, Usage
        self.record(TTS, provider, model, Usage(characters=chars))

    def record_dictation(self, words: int) -> None:
        with self._lock:
            d = self._day()
            d["dictations"] += 1
            d["words"] += int(words)
        self._schedule_save()

    # ------------------------------------------------------------------ reporting
    def _sum(self, days: list[str]) -> dict:
        tot: dict[str, Any] = {"requests": 0, "errors": 0, "cost": 0.0, "in": 0, "out": 0, "audio_s": 0.0, "dictations": 0,
               "words": 0, "routes": {}, "providers": {}}
        with self._lock:
            for k in days:
                d = self.data["days"].get(k)
                if not d:
                    continue
                tot["dictations"] += d.get("dictations", 0)
                tot["words"] += d.get("words", 0)
                for route, row in d["routes"].items():
                    for f in ("requests", "errors", "in", "out"):
                        tot[f] += row.get(f, 0)
                    tot["audio_s"] += row.get("audio_s", 0.0)
                    tot["cost"] += row.get("cost", 0.0)
                    pid = route.partition(":")[0]
                    for agg in (tot["routes"].setdefault(route, {"requests": 0, "cost": 0.0, "errors": 0, "in": 0,
                                                                 "out": 0}),
                                tot["providers"].setdefault(pid, {"requests": 0, "cost": 0.0, "errors": 0, "in": 0,
                                                                  "out": 0})):
                        for f in ("requests", "errors", "in", "out"):
                            agg[f] += row.get(f, 0)
                        agg["cost"] += row.get("cost", 0.0)
        return tot

    @staticmethod
    def top_provider(tot: dict) -> str | None:
        """The provider that answered most requests in this summary, or None."""
        provs = tot.get("providers") or {}
        return max(provs, key=lambda k: provs[k]["requests"]) if provs else None

    def _days_back(self, n: int) -> list[str]:
        now = datetime.fromtimestamp(self.clock())
        return [(now - timedelta(days=i)).strftime("%Y-%m-%d") for i in range(n)]

    def month_keys(self) -> list[str]:
        now = datetime.fromtimestamp(self.clock())
        with self._lock:                                   # a request on another thread may be adding today
            return [k for k in self.data["days"] if k.startswith(now.strftime("%Y-%m"))]

    def summary(self) -> dict:
        month = self._sum(self.month_keys())
        return {"today": self._sum(self._days_back(1)), "week": self._sum(self._days_back(7)),
                "month": month, "top_provider": self.top_provider(month),
                "budget": self.settings.get("budget_monthly_usd"),
                "daily": [(k, self._sum([k])["cost"], self._sum([k])["words"]) for k in reversed(self._days_back(14))]}

    def daily_summary(self) -> str | None:
        """One-line recap of yesterday, or None if Parrot wasn't used."""
        key = self._days_back(2)[1]
        tot = self._sum([key])
        if not (tot["dictations"] or tot["requests"]):
            return None
        parts = []
        if tot["dictations"]:
            parts.append(f"{tot['dictations']:,} dictation{'s' if tot['dictations'] != 1 else ''}")
        if tot["words"]:
            parts.append(f"{tot['words']:,} words")
        if tot["cost"] >= 0.005:
            parts.append(f"about ${tot['cost']:.2f}")
        line = "Yesterday: " + ", ".join(parts) if parts else None
        budget = self.settings.get("budget_monthly_usd")
        if line and budget:
            left = float(budget) - self._sum(self.month_keys())["cost"]
            line += f". ${max(0.0, left):.2f} of your monthly budget left"
        return line

    def should_show_daily_summary(self) -> bool:
        """True once per local day, and only if there was usage yesterday (remembered across restarts)."""
        with self._lock:
            today = self._days_back(1)[0]
            if self.data.get("summary_shown") == today or not self.daily_summary():
                return False
            self.data["summary_shown"] = today
        self._schedule_save()
        return True

    def check_budget(self) -> None:
        budget = self.settings.get("budget_monthly_usd")
        if not budget:
            return
        spent = self._sum(self.month_keys())["cost"]
        pct = spent / float(budget) if budget else 0
        level = "exhausted" if pct >= 1 else "critical" if pct >= 0.95 else "warning" if pct >= 0.8 else None
        if level is None:
            return
        month = datetime.fromtimestamp(self.clock()).strftime("%Y-%m")
        key = f"{month}:{level}"
        with self._lock:
            if self.data["alerts"].get(key):
                return
            self.data["alerts"][key] = True
        self._schedule_save()
        msg = (f"You've used ${spent:.2f} of your ${float(budget):.2f} monthly AI budget ({pct:.0%})."
               if level != "exhausted" else f"Monthly AI budget reached (${spent:.2f}). Parrot keeps working.")
        if self.on_alert:
            try:
                self.on_alert(level, msg)
            except Exception:
                log.exception("usage alert failed")
