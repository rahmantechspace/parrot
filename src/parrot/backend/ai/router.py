"""The AI router: which provider + model does each job, with failover, retries and hedging.

Routes are "provider:model" strings. For each job (speech-to-text, dictation clean-up, commands, screen
questions, read-aloud) the router builds an ordered chain:

    1. the user's own picks for that job (Settings → AI providers → Advanced), then
    2. automatic: every configured provider that can do the job, in the user's provider order, with its
       default model.

A route that fails with a model/account problem is benched for a while and the next one is used; a network
error is not retried: only providers on this computer are still asked, then it is reported (so the app can
say "you're offline" quickly). Dictation
clean-up can be *hedged*: the same request goes to the two best routes and the first good answer wins.
"""

from __future__ import annotations

import json
import logging
import random
import re
import threading
import time
from collections.abc import Callable
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass

from parrot import logs, secrets
from parrot.backend.ai.models import model_cache
from parrot.backend.ai.models.catalog import ORDER, SPECS, build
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
)
from parrot.backend.ai.transport.errors import (
    AIError,
    AuthError,
    ModelError,
    NetworkError,
    QuotaError,
    RateLimitError,
    RetryableError,
    is_model_problem,
)

log = logging.getLogger(__name__)

BENCH_S = 10 * 60           # a failing model is skipped this long
QUOTA_BENCH_S = 60 * 60     # an account out of credit: the whole provider is skipped this long
# Someone is waiting for commands, answers and screen questions: when the first route has said nothing for
# this long, the next route is asked as well and the first good answer wins (the slow one rests a while).
STALL_S = {COMMAND: 8.0, VISION: 8.0}
STALL_BENCH_S = 120
_BUSY = (502, 503, 504, 529)   # the server is overloaded: asking it again right away only costs time
_pool = ThreadPoolExecutor(max_workers=6, thread_name_prefix="llm")


@dataclass(frozen=True)
class Route:
    provider: str
    model: str

    def __str__(self) -> str:
        return f"{self.provider}:{self.model}"

    @staticmethod
    def parse(s: str) -> Route | None:
        if not s or ":" not in s:
            return None
        p, m = s.split(":", 1)
        return Route(p.strip(), m.strip()) if p.strip() in SPECS and m.strip() else None


class NoProviderError(AIError):
    """No configured provider can do this job."""


class _StallFailed(Exception):
    """The stall-guarded routes all failed: `error` is the first route's, `asked` the routes that were tried."""

    def __init__(self, error: BaseException, asked: set):
        super().__init__(str(error))
        self.error, self.asked = error, asked


class _LiveText:
    """Hands an answer to the caller while it is being written: `on_text(everything so far)`.

    Several attempts can write during one request (a retry, the next route after a failure, two routes racing
    when the first stalls). Only one of them is shown at a time: the first to write holds the stream until it
    fails, and each attempt reports its own text from the start, so what the user sees is always one coherent
    answer. Once the request is over nothing more is delivered."""

    def __init__(self, on_text: Callable[[str], None]):
        self._on_text = on_text
        self._lock = threading.Lock()
        self._holder: object | None = None
        self._closed = False

    def attempt(self, call: Callable[[Callable[[str], None]], ChatResult]) -> ChatResult:
        """Run one attempt: `call(write)` asks the provider, which passes each new piece to `write`."""
        me, pieces = object(), []

        def write(piece: str) -> None:
            pieces.append(piece)
            with self._lock:
                if self._closed:
                    return
                if self._holder is None:
                    self._holder = me
                if self._holder is not me:
                    return
                text = "".join(pieces)
            self._on_text(text)

        try:
            return call(write)
        except BaseException:
            with self._lock:
                if self._holder is me:
                    self._holder = None                    # the next attempt starts the answer again
            raise

    def writing(self) -> bool:
        """An attempt is putting its answer on the screen right now."""
        with self._lock:
            return self._holder is not None

    def close(self) -> None:
        with self._lock:
            self._closed = True


class AIRouter:
    def __init__(self, settings, usage=None):
        self.settings = settings
        self.usage = usage                     # optional UsageTracker
        self._providers: dict[str, tuple[tuple, Provider]] = {}
        self._bench: dict[str, float] = {}     # route or "provider:*" -> until
        self._lock = threading.RLock()
        self._last_request = 0.0
        self.last_route: dict[str, str] = {}   # job -> route that answered last (for the UI)
        # called as on_fallback(job, wanted_route, error, used_route) when another provider had to step in
        self.on_fallback: Callable | None = None

    # ------------------------------------------------------------------ configuration
    def provider_config(self, pid: str) -> dict:
        return dict((self.settings.get("providers") or {}).get(pid) or {})

    def is_configured(self, pid: str) -> bool:
        spec = SPECS.get(pid)
        if spec is None:
            return False
        cfg = self.provider_config(pid)
        if not cfg.get("enabled", False):
            return False
        if spec.needs_key and not secrets.get_key(pid):
            return False
        if spec.needs_base_url and not (cfg.get("base_url") or "").strip():
            return False
        if spec.kind == "local":
            from parrot.backend.ai.providers.local_whisper import available
            return available()
        return True

    def default_provider(self) -> str | None:
        """The provider the user chose to use for everything it can do, if it is still connected."""
        d = self.settings.get("default_provider")
        return d if d and self.is_configured(d) else None

    def configured(self) -> list[str]:
        """Connected providers, best first: the user's default, then their saved order, then the built-in one."""
        order: list[str] = []
        for pid in [self.settings.get("default_provider"), *(self.settings.get("provider_order") or []), *ORDER]:
            if pid and pid not in order:
                order.append(pid)
        return [p for p in order if self.is_configured(p)]

    def provider(self, pid: str) -> Provider:
        spec = SPECS[pid]
        cfg = self.provider_config(pid)
        key = secrets.get_key(pid) if spec.needs_key or pid in ("custom", "azure") else None
        sig = (key, cfg.get("base_url") or "")
        with self._lock:
            cached = self._providers.get(pid)
            if cached is None or cached[0] != sig:
                cached = (sig, build(spec, key, cfg.get("base_url") or None))
                self._providers[pid] = cached
            return cached[1]

    def reload(self) -> None:
        """Settings or keys changed: rebuild providers and forget benched routes."""
        with self._lock:
            self._providers.clear()
            self._bench.clear()

    def _default_model(self, pid: str, job: str) -> str | None:
        cfg_models = self.provider_config(pid).get("models") or {}
        if cfg_models.get(job):
            return cfg_models[job]                         # the user's own choice
        best = model_cache.best(pid, job)                  # the best recommended model this account has
        if best:
            return best
        known_good = model_cache.verified(pid, job)        # none recommended: one that was verified to work
        if known_good:
            return known_good
        gone = model_cache.dead(pid, job)                  # models unknown: the default, unless it was retired
        spec = SPECS[pid]
        named = next((m for m in [spec.defaults.get(job), *(spec.suggestions.get(job) or [])] if m and m not in gone),
                     None)
        if named:
            return named
        own = model_cache.listed(pid, job, 1)              # no recommendation at all: the account's own models
        return own[0] if own else spec.defaults.get(job)

    def default_model(self, pid: str, job: str) -> str | None:
        """The model this provider uses for a job: the user's choice, else the recommended one."""
        return self._default_model(pid, job)

    def job_override(self, job: str) -> Route | None:
        """The provider + model the user pinned for this job, if it is still connected."""
        for s in (self.settings.get("routes") or {}).get(job) or []:
            r = Route.parse(s)
            if r and self.is_configured(r.provider) and job in SPECS[r.provider].jobs:
                return r
        return None

    def able(self, job: str) -> list[str]:
        """Connected providers that can do this job, in the order they would be used (ignoring a pinned one)."""
        return [p for p in self.configured() if job in SPECS[p].jobs]

    def chain(self, job: str) -> list[Route]:
        routes: list[Route] = []
        for s in (self.settings.get("routes") or {}).get(job) or []:
            r = Route.parse(s)
            # a pinned provider that cannot do this job (a hand-edited settings file) is no route at all
            if r and self.is_configured(r.provider) and job in SPECS[r.provider].jobs and r not in routes:
                routes.append(r)
        for pid in self.configured():
            if job not in SPECS[pid].jobs:
                continue
            model = self._default_model(pid, job)
            if model:
                r = Route(pid, model)
                if r not in routes:
                    routes.append(r)
                for alt in model_cache.alternatives(pid, job, model):     # same provider first, then the next
                    if Route(pid, alt) not in routes:
                        routes.append(Route(pid, alt))
        return routes

    def can(self, job: str) -> bool:
        return bool(self.chain(job))

    def describe(self, job: str) -> str:
        """"OpenAI · gpt-6-luna" for the UI ("Not set up" if nothing can do it)."""
        c = self.chain(job)
        if not c:
            return "Not set up"
        r = c[0]
        return f"{SPECS[r.provider].name} · {r.model}"

    # ------------------------------------------------------------------ benching
    def _benched(self, r: Route) -> bool:
        now = time.time()
        with self._lock:
            return self._bench.get(str(r), 0) > now or self._bench.get(f"{r.provider}:*", 0) > now

    def bench(self, r: Route, error: Exception) -> None:
        with self._lock:
            if isinstance(error, (QuotaError, AuthError)):
                self._bench[f"{r.provider}:*"] = time.time() + QUOTA_BENCH_S
            elif isinstance(error, RateLimitError):
                self._bench[str(r)] = time.time() + error.retry_s        # just this model, just for now
            else:
                self._bench[str(r)] = time.time() + BENCH_S
        if isinstance(error, ModelError) and error.retired:
            model_cache.mark_dead(r.provider, r.model)                   # retired: never offer or default to it
        log.warning("benched %s: %s", r, error)

    def _ordered(self, job: str) -> list[Route]:
        c = self.chain(job)
        fresh = [r for r in c if not self._benched(r)]
        return fresh or c                      # everything benched: try them all anyway

    # ------------------------------------------------------------------ calling
    def _meter(self, job: str, r: Route, res: ChatResult | None, error: Exception | None, ms: int):
        if self.usage is None:
            return
        try:
            self.usage.record(job, r.provider, r.model, res.usage if res else Usage(), ok=error is None,
                              error=str(error) if error else None, ms=ms)
        except Exception:
            log.debug("usage metering failed", exc_info=True)

    def _attempt(self, job: str, r: Route, fn: Callable[[Provider, str], ChatResult], retries: int = 1) -> ChatResult:
        attempt = 0
        while True:
            t0 = time.perf_counter()
            try:
                res = fn(self.provider(r.provider), r.model)
                self._last_request = time.time()
                ms = int((time.perf_counter() - t0) * 1000)
                self._meter(job, r, res, None, ms)
                try:
                    model_cache.note_success(r.provider, job, r.model, ms)     # known-good, learned for free
                except Exception:
                    log.debug("could not note the working model", exc_info=True)
                return res
            except AIError as e:
                self._last_request = time.time()
                self._meter(job, r, None, e, int((time.perf_counter() - t0) * 1000))
                busy = getattr(e, "status", None) in _BUSY or "took too long" in str(e)
                if isinstance(e, RetryableError) and attempt < retries and not busy and \
                        not isinstance(e, (NetworkError, RateLimitError)):
                    attempt += 1
                    time.sleep(min(2.0, 0.3 * 2 ** (attempt - 1)) * (0.5 + random.random()))
                    continue
                raise

    def _stall_backup(self, routes: list[Route]) -> Route | None:
        """The route to ask when the first one stalls: the next unbenched one; on the same provider when the user
        picked a provider (never spend another provider's key just to be faster)."""
        pinned = self.default_provider() is not None
        return next((r for r in routes[1:] if not self._benched(r) and (not pinned or r.provider == routes[0].provider)),
                    None)

    def _run_with_stall_guard(self, job: str, routes: list[Route], fn, stall_s: float,
                              writing: Callable[[], bool] | None = None) -> ChatResult:
        """Ask routes[0]; if it has said nothing after stall_s, ask the backup too; first good answer wins.
        Raises the first route's error when both fail (the caller then walks the rest of the chain).

        `writing()`: the first route's answer is arriving on the screen. Then it is not stalled, however long
        the answer is: no second request is paid for, and what the user is reading is what they get."""
        primary, backup = routes[0], self._stall_backup(routes)
        futures = {_pool.submit(logs.carry(self._attempt), job, primary, fn): primary}
        pending = set(futures)
        errors: dict[Route, BaseException] = {}
        deadline = time.time() + 120
        hedged = False
        while pending and time.time() < deadline:
            wait_for = stall_s if (backup and not hedged) else max(0.05, deadline - time.time())
            done, pending = wait(pending, timeout=wait_for, return_when=FIRST_COMPLETED)
            for f in done:
                r = futures[f]
                err = f.exception()
                if err is not None:
                    errors[r] = err
                    if isinstance(err, AIError) and is_model_problem(err):
                        self.bench(r, err)
                    continue
                res = f.result()
                self.last_route[job] = str(r)
                if r != primary and primary not in errors:
                    with self._lock:                                  # the slow one rests, the fast one leads
                        self._bench[str(primary)] = time.time() + STALL_BENCH_S
                    log.info("%s answered first for %s; %s rests %ds", r, job, primary, STALL_BENCH_S)
                return res
            if pending and backup and not hedged and primary not in errors and writing is not None and writing():
                continue
            if pending and backup and not hedged and primary not in errors:
                hedged = True
                log.info("%s has not answered %s in %.0fs; also asking %s", primary, job, stall_s, backup)
                f2 = _pool.submit(logs.carry(self._attempt), job, backup, fn)
                futures[f2] = backup
                pending.add(f2)
            elif not pending and backup and not hedged and primary in errors and not self._benched(backup):
                break                                                 # the primary failed fast: the chain goes on
        err = errors.get(primary) or (errors.get(backup) if backup else None) or RetryableError(
            f"{primary} took too long to answer.", provider=primary.provider, model=primary.model)
        raise _StallFailed(err, set(futures.values()))

    def _tell_fallback(self, job: str, wanted: Route, error: BaseException | None) -> None:
        """Another provider did the job because the chosen one failed: let the app say so."""
        used = Route.parse(self.last_route.get(job, ""))
        if error is None or used is None or used.provider == wanted.provider or not self.on_fallback:
            return
        try:
            self.on_fallback(job, wanted, error, used)
        except Exception:
            log.debug("fallback notice failed", exc_info=True)

    def run(self, job: str, fn: Callable[[Provider, str], ChatResult],
            writing: Callable[[], bool] | None = None) -> ChatResult:
        routes = self._ordered(job)
        if not routes:
            raise NoProviderError(_setup_message(job))
        last: BaseException | None = None
        offline: NetworkError | None = None              # a provider on the internet could not be reached
        first_error: BaseException | None = None
        tried: set = set()
        stall_s = STALL_S.get(job)
        left = list(routes)
        # Jobs someone is waiting on: no route is waited for in silence, the first or a later one. Each round
        # asks the next route and, when it says nothing, its backup too; a route that already failed once
        # means trouble, so the next one gets half the patience.
        while stall_s and len(left) > 1 and self._stall_backup(left) is not None:
            try:
                res = self._run_with_stall_guard(job, left, fn, stall_s if first_error is None else stall_s / 2,
                                                 writing)
                self._tell_fallback(job, routes[0], first_error)
                return res
            except _StallFailed as sf:
                last = sf.error
                first_error = first_error or sf.error
                tried |= sf.asked
                if isinstance(sf.error, NetworkError) and any(not SPECS[r.provider].local for r in sf.asked):
                    # Offline: the rest of the internet is not walked slowly. Providers on this computer can
                    # still answer, so only they are left for the loop below.
                    offline = sf.error
                    tried |= {r for r in routes if not SPECS[r.provider].local}
                    break
                left = [r for r in left if r not in tried]
        for i, r in enumerate(routes):                     # what is left of the chain, one route at a time
            if r in tried:
                continue
            if i and self._benched(r) and any(not self._benched(x) for x in routes[i + 1:]):
                continue                                   # its provider was just benched: don't ask it again
            try:
                res = self._attempt(job, r, fn)
                self.last_route[job] = str(r)
                self._tell_fallback(job, routes[0], first_error)
                return res
            except NetworkError as e:
                last = e
                if SPECS[r.provider].local:
                    continue
                # Offline: don't walk the whole chain slowly - only local providers can still help.
                local = [x for x in routes if SPECS[x.provider].local and x != r]
                for lr in local:
                    try:
                        res = self._attempt(job, lr, fn, retries=0)
                        self.last_route[job] = str(lr)
                        return res
                    except AIError as e2:
                        last = e2
                raise e
            except AIError as e:
                last = e
                first_error = first_error or e
                if is_model_problem(e):
                    self.bench(r, e)
                    continue
                raise
        if offline is not None:
            raise offline                                  # "you're offline" says more than a local model's error
        assert last is not None
        raise last

    # ------------------------------------------------------------------ jobs
    def transcribe(self, wav: bytes, language_hint: str | None = None, language_codes: list | None = None,
                   timeout: float = 30) -> str:
        code = language_codes[0] if language_codes and len(language_codes) == 1 else None
        t0 = time.perf_counter()
        heard = self.run(STT, lambda p, m: p.transcribe(wav, m, language_hint, code, timeout))
        # which recogniser it was: the clean-up and command lines name their model, this names the first step
        log.info("recognised by %s:%s in %dms", getattr(heard, "provider", "?"), getattr(heard, "model", "?"),
                 int((time.perf_counter() - t0) * 1000))
        return heard.text

    def chat(self, job: str, system: str, user: str, max_tokens: int = 2000, timeout: float = 45,
             history: list | None = None, image: bytes | None = None,
             on_text: Callable[[str], None] | None = None) -> str:
        """Ask for an answer. With `on_text`, the answer is also handed over while it is being written, as
        `on_text(everything so far)`: the first words can be on screen long before the last."""
        msgs = [Message(h["role"], h["content"]) for h in history or []
                if h.get("role") in ("user", "assistant") and h.get("content")]
        msgs.append(Message("user", user, image))
        if on_text is None:
            return self.run(job, lambda p, m: p.chat(m, system, msgs, max_tokens, timeout, job)).text
        live = _LiveText(on_text)
        try:
            return self.run(job, lambda p, m: live.attempt(
                lambda write: p.chat_stream(m, system, msgs, write, max_tokens, timeout, job)), live.writing).text
        finally:
            live.close()

    def chat_hedged(self, job: str, system: str, user: str, max_tokens: int = 2000, timeout: float = 25,
                    hedge: bool = True) -> tuple[str, str]:
        """Race the two best routes (preferably on different providers); first good answer wins.
        Returns (text, route)."""
        routes = self._ordered(job)
        if not routes:
            raise NoProviderError(_setup_message(job))
        racers = routes[:1]
        if hedge and self.default_provider() is not None:
            # the user picked one provider: never spend another provider's key just to be a little faster
            hedge = False
        if hedge:
            other = next((r for r in routes[1:] if r.provider != routes[0].provider), None) or \
                (routes[1] if len(routes) > 1 else None)
            if other:
                racers.append(other)
        if len(racers) == 1:
            text = self.chat(job, system, user, max_tokens, timeout)
            return text, self.last_route.get(job, str(racers[0]))
        msgs = [Message("user", user)]
        futures = {_pool.submit(logs.carry(self._attempt), job, r,
                                lambda p, m: p.chat(m, system, msgs, max_tokens, timeout, job), 0): r for r in racers}
        pending = set(futures)
        last: BaseException | None = None
        end = time.time() + timeout + 5
        while pending and time.time() < end:
            done, pending = wait(pending, timeout=max(0.05, end - time.time()), return_when=FIRST_COMPLETED)
            for f in done:
                r = futures[f]
                err = f.exception()
                if err is not None:
                    last = err
                    if isinstance(err, AIError) and is_model_problem(err):
                        self.bench(r, err)
                    continue
                res = f.result()
                if res.text:
                    self.last_route[job] = str(r)
                    return res.text, str(r)
        if isinstance(last, NetworkError):
            raise last
        # both racers failed: fall back to the normal chain (which skips the benched ones)
        text = self.chat(job, system, user, max_tokens, timeout)
        return text, self.last_route.get(job, "")

    def chat_json(self, job: str, system: str, user: str, timeout: float = 30) -> dict:
        text = self.chat(job, system, user, max_tokens=1200, timeout=timeout)
        m = re.search(r"\{.*\}", text, re.S)
        if not m:
            return {}
        try:
            return json.loads(m.group(0))
        except Exception:
            return {}

    def speak(self, text: str, voice: str | None = None, speed: float = 1.0, timeout: float | None = None):
        """Cloud voice -> (audio bytes, mime)."""
        if timeout is None:
            timeout = speak_timeout(text)
        routes = self._ordered(TTS)
        if not routes:
            raise NoProviderError(_setup_message(TTS))
        last: AIError | None = None
        last_first: AIError | None = None      # why the chosen voice did not work
        for r in routes:
            try:
                from parrot.backend.voice.tts.audio_codec import voice_for, voices_for
                mine = (self.settings.get("cloud_voices") or {}).get(r.provider)
                chosen = mine if mine in voices_for(r.provider) else voice_for(r.provider, voice)
                t0 = time.perf_counter()
                out = self.provider(r.provider).speak(text, r.model, chosen, speed, timeout)
                self.last_route[TTS] = str(r)
                log.info("read aloud: %s, voice %s, %d characters in %.1fs", r, chosen, len(text),
                         time.perf_counter() - t0)
                if self.usage is not None:
                    try:
                        self.usage.record_tts_chars(r.provider, r.model, len(text))
                    except Exception:
                        log.debug("usage metering failed", exc_info=True)
                if last is not None and self.on_fallback:      # another voice stepped in: say which one
                    try:
                        self.on_fallback(TTS, routes[0], last_first, r)
                    except Exception:
                        log.debug("fallback notice failed", exc_info=True)
                return out
            except AIError as e:
                last = e
                last_first = last_first or e
                if is_model_problem(e):
                    self.bench(r, e)
                    continue
                raise
        raise last  # type: ignore[misc]

    # ------------------------------------------------------------------ connection
    def warm(self, idle_s: float = 25.0) -> None:
        """Re-open the pooled connections in the background if they may have gone cold."""
        if time.time() - self._last_request < idle_s:
            return
        self._last_request = time.time()
        seen = set()
        for job in (STT, POLISH):
            for r in self.chain(job)[:1]:
                if r.provider not in seen:
                    seen.add(r.provider)
                    _pool.submit(self.provider(r.provider).warm)

    def reachable(self, timeout: float = 4.0) -> bool:
        ids = self.configured()
        if not ids:
            return False
        if all(SPECS[p].local for p in ids):
            return True
        return any(self.provider(p).reachable(timeout) for p in ids if not SPECS[p].local)

    # ------------------------------------------------------------------ setup helpers
    @staticmethod
    def test(pid: str, key: str | None, base_url: str | None = None, timeout: float = 15
             ) -> tuple[bool, str, list[ModelInfo]]:
        """Check a key/endpoint before saving it. -> (ok, message for the user, models)."""
        spec = SPECS[pid]
        p = build(spec, key, base_url)
        try:
            models = p.list_models(timeout=timeout)
        except AIError as e:
            return False, str(e), []
        except Exception as e:
            return False, f"Couldn't check {spec.name}: {e}", []
        if not models and spec.kind != "local":
            # Some servers don't list models: try a tiny request with the default model.
            model = spec.defaults.get(POLISH) or spec.defaults.get(COMMAND)
            if not model:
                return True, f"Connected to {spec.name}.", []
            try:
                p.chat(model, "Reply with exactly: ok", [Message("user", "ping")], max_tokens=5, timeout=timeout,
                       job=POLISH)
            except AIError as e:
                return False, str(e), []
        n = len(models)
        return True, (f"Connected · {n} models available" if n else f"Connected to {spec.name}"), models


def speak_timeout(text: str) -> float:
    """How long to wait for a voice before trying the next one. A sentence normally comes back in about 3 s;
    someone is waiting to hear the answer, so a stuck model must not hold it for half a minute."""
    return max(8.0, min(30.0, 6.0 + len(text) / 30.0))


_JOB_NEED = {STT: "speech-to-text", POLISH: "dictation clean-up", COMMAND: "commands and answers",
             VISION: "questions about your screen", TTS: "a cloud voice"}


def _setup_message(job: str) -> str:
    return f"No AI provider is set up for {_JOB_NEED.get(job, job)}. Open Parrot → AI providers to add one."


__all__ = ["AIRouter", "Route", "NoProviderError", "STT", "POLISH", "COMMAND", "VISION", "TTS"]
