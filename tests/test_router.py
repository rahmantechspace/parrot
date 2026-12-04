"""Choosing which AI provider Parrot uses when several are connected."""
import time

import pytest

from parrot import config
from parrot.backend.ai.models import catalog, model_cache
from parrot.backend.ai.providers.base import ModelInfo
from parrot.backend.ai.router import AIRouter, Route
from parrot.backend.storage.json_store import Store


@pytest.fixture
def settings(tmp_path, monkeypatch):
    for var in ("OPENAI_API_KEY", "GROQ_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY",
                "XAI_API_KEY", "OPENROUTER_API_KEY", "MISTRAL_API_KEY", "DEEPSEEK_API_KEY"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-openai-000000000000")
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test_groq_000000000000")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test-000000000000")
    s = Store(tmp_path / "settings.json", config.DEFAULT_SETTINGS)
    s.set("providers", {"openai": {"enabled": True}, "groq": {"enabled": True}, "anthropic": {"enabled": True}})
    return s


def providers(router, job):
    """Providers in the order they would be tried (each may contribute a main model and backups)."""
    out = []
    for r in router.chain(job):
        if r.provider not in out:
            out.append(r.provider)
    return out


def test_automatic_uses_the_built_in_order(settings):
    r = AIRouter(settings)
    assert r.default_provider() is None
    assert providers(r, "polish")[0] == "openai"
    assert providers(r, "stt")[0] == "openai"


def test_the_default_provider_is_used_for_everything_it_can_do(settings):
    settings.set("default_provider", "groq")
    r = AIRouter(settings)
    assert r.default_provider() == "groq"
    assert providers(r, "polish")[0] == "groq" and providers(r, "stt")[0] == "groq"
    assert providers(r, "polish")[1:] == ["openai", "anthropic"]         # the others stay as backup
    assert r.describe("polish").startswith("Groq")


def test_jobs_the_default_cannot_do_go_to_the_next_provider(settings):
    settings.set("default_provider", "anthropic")                        # Claude doesn't transcribe speech
    r = AIRouter(settings)
    assert providers(r, "polish")[0] == "anthropic"
    assert "anthropic" not in providers(r, "stt") and providers(r, "stt")[0] == "openai"


def test_a_default_that_is_no_longer_connected_falls_back_to_automatic(settings):
    settings.set("default_provider", "gemini")                           # no Gemini key
    r = AIRouter(settings)
    assert r.default_provider() is None and providers(r, "polish")[0] == "openai"


def test_picking_one_provider_never_races_a_second_key(settings, monkeypatch):
    used = []

    def attempt(self, job, route, call, depth=0):
        used.append(route.provider)

        class Res:
            text = "ok"
        return Res()

    monkeypatch.setattr(AIRouter, "_attempt", attempt)
    monkeypatch.setattr(AIRouter, "chat", lambda self, job, system, user, max_tokens=2000, timeout=25:
                        (used.append(self.chain(job)[0].provider), "ok")[1])
    settings.set("default_provider", "groq")
    r = AIRouter(settings)
    text, _route = r.chat_hedged("polish", "sys", "hello", hedge=True)
    assert text == "ok" and used == ["groq"]                             # only the chosen key was spent
    used.clear()
    settings.set("default_provider", None)                               # automatic: racing is allowed
    r = AIRouter(settings)
    r.chat_hedged("polish", "sys", "hello", hedge=True)
    import time
    end = time.time() + 2
    while len(set(used)) < 2 and time.time() < end:                      # the second racer runs on another thread
        time.sleep(0.01)
    assert len(set(used)) == 2


def test_a_job_can_be_pinned_to_its_own_provider_and_model(settings):
    """Speech on Groq, writing on Claude: each job can have its own provider and model."""
    settings.set("default_provider", "openai")
    settings.set("routes", {"stt": ["groq:whisper-large-v3"], "polish": ["anthropic:claude-haiku-4-5"]})
    r = AIRouter(settings)
    assert str(r.chain("stt")[0]) == "groq:whisper-large-v3"
    assert str(r.chain("polish")[0]) == "anthropic:claude-haiku-4-5"
    assert r.chain("command")[0].provider == "openai"                    # not pinned: follows the default
    assert providers(r, "polish")[1] == "openai"                         # the default is the backup
    assert r.job_override("stt").provider == "groq" and r.job_override("command") is None
    assert r.able("stt") == ["openai", "groq"]                           # Claude can't transcribe


def test_a_pin_to_a_removed_provider_is_ignored(settings):
    settings.set("routes", {"polish": ["gemini:gemini-2.5-flash"]})      # no Gemini key
    r = AIRouter(settings)
    assert r.job_override("polish") is None and r.chain("polish")[0].provider == "openai"


def test_model_lists_are_remembered_between_runs(tmp_path, monkeypatch):
    from parrot.backend.ai.models import model_cache
    from parrot.backend.ai.providers.base import ModelInfo
    monkeypatch.setenv("PARROT_DATA_DIR", str(tmp_path))
    assert model_cache.stale("openai") and model_cache.get("openai") == []
    model_cache.save("openai", [ModelInfo("gpt-6-luna", "GPT-6 Luna", frozenset({"polish", "command"})),
                                ModelInfo("gpt-transcribe", "", frozenset({"stt"})),
                                ModelInfo("my-fine-tune", "", frozenset({"polish"}))])
    assert not model_cache.stale("openai")
    polish = model_cache.choices("openai", "polish")
    assert "my-fine-tune" in polish and "gpt-6-luna" in polish and "gpt-transcribe" not in polish
    assert model_cache.choices("openai", "polish", current="typed-by-hand")[0] == "typed-by-hand"
    model_cache.forget("openai")
    assert model_cache.get("openai") == []


def test_model_lists_leave_out_models_that_cannot_write_text():
    from parrot.backend.ai.providers.openai_compat import classify_model
    for good in ("gpt-4.1-mini", "gpt-5-mini", "o4-mini", "llama-3.3-70b-versatile", "grok-4-fast-non-reasoning"):
        assert "polish" in classify_model(good), good
    for bad in ("gpt-realtime-mini", "gpt-audio", "gpt-4o-mini-search-preview", "sora-2", "gpt-5.1-codex",
                "gpt-3.5-turbo-instruct", "text-embedding-3-small", "omni-moderation-latest", "gpt-image-1"):
        assert classify_model(bad) == frozenset(), bad
    assert classify_model("gpt-4o-mini-transcribe") == frozenset({"stt"})
    assert classify_model("whisper-large-v3-turbo") == frozenset({"stt"})
    assert classify_model("gpt-4o-mini-tts") == frozenset({"tts"})       # still a voice on other servers
    assert classify_model("gpt-realtime-2.1-mini") == frozenset({"tts"})


# ----------------------------------------------------------------------------- OpenAI's voices: Realtime only
class _Socket:
    """A Realtime server on the other end of the socket: answers session.created, then reads the text."""

    def __init__(self, transcripts, status="completed", error=None):
        self.transcripts, self.status, self.error = transcripts, status, error
        self.sent, self.inbox, self.opened, self.closed = [], [], [], 0

    def connect(self, url, header=None, timeout=None):
        import json
        self.opened.append((url, header))
        self.inbox = [json.dumps({"type": "session.created"})]
        return self

    def settimeout(self, t):
        pass

    def send(self, raw):
        import base64
        import json
        event = json.loads(raw)
        self.sent.append(event)
        if event["type"] == "response.create":
            if self.error:
                self.inbox.append(json.dumps({"type": "error", "error": self.error}))
                return
            said = self.transcripts.pop(0)
            self.inbox += [json.dumps(e) for e in (
                {"type": "response.output_audio.delta", "delta": base64.b64encode(b"\x01\x00" * 6).decode()},
                {"type": "response.output_audio.delta", "delta": base64.b64encode(b"\x02\x00" * 6).decode()},
                {"type": "response.output_audio_transcript.done", "transcript": said},
                {"type": "response.done", "response": {"status": self.status,
                                                       "usage": {"input_tokens": 70, "output_tokens": 120}}})]

    def recv(self):
        return self.inbox.pop(0) if self.inbox else ""

    def close(self):
        self.closed += 1


def _realtime(monkeypatch, sock):
    import websocket
    monkeypatch.setattr(websocket, "create_connection", sock.connect)
    return catalog.build(catalog.SPECS["openai"], "sk-test")


def test_openai_reads_aloud_through_its_realtime_model(monkeypatch):
    from parrot.backend.voice.tts.audio_codec import decode_audio
    text = "What is the capital of France? Tell me in one word."
    sock = _Socket([text])
    p = _realtime(monkeypatch, sock)
    audio, mime = p.speak(text, "gpt-realtime-2.1-mini", voice="nova")
    assert sock.opened == [("wss://api.openai.com/v1/realtime?model=gpt-realtime-2.1-mini",
                            ["Authorization: Bearer sk-test"])]
    update, item, create = sock.sent
    session = update["session"]
    assert update["type"] == "session.update" and session["output_modalities"] == ["audio"]
    assert session["audio"]["output"] == {"format": {"type": "audio/pcm", "rate": 24000}, "voice": "marin"}
    assert "exactly as written" in session["instructions"]            # it reads; it does not answer
    assert item["item"]["content"] == [{"type": "input_text", "text": text}]
    assert create["type"] == "response.create"
    pcm, rate = decode_audio(audio, mime)
    assert rate == 24000 and pcm.size == 12 and sock.closed == 1


def test_a_reply_instead_of_a_reading_is_asked_for_again_and_never_played(monkeypatch):
    from parrot.backend.ai.transport.errors import RetryableError
    text = "What is the capital of France? Tell me in one word."
    sock = _Socket(["Paris.", text])                                  # it answered; asked again, it reads
    audio, _ = _realtime(monkeypatch, sock).speak(text, "gpt-realtime-2.1-mini", voice="alloy")
    assert len(sock.opened) == 2 and audio
    sock = _Socket(["Paris.", "Paris, of course!"])
    with pytest.raises(RetryableError, match="did not read the text"):
        _realtime(monkeypatch, sock).speak(text, "gpt-realtime-2.1-mini", voice="alloy")
    from parrot.backend.ai.providers.openai_realtime import reads_the_text
    assert reads_the_text("The meeting is at 3 pm on 12 Jan, room 4.", "The meeting is at three p.m. on twelfth January, room four.")
    assert reads_the_text("Hi!", "Hello there, how are you?")           # too short to judge


def test_realtime_voice_errors_are_the_usual_ones(monkeypatch):
    import websocket

    from parrot.backend.ai.transport.errors import AuthError, ModelError, NetworkError, RetryableError
    sock = _Socket([], error={"type": "invalid_request_error", "code": "model_not_found",
                              "message": "The model gpt-realtime-9 does not exist"})
    with pytest.raises(ModelError):
        _realtime(monkeypatch, sock).speak("Hello there.", "gpt-realtime-9", voice="alloy")
    assert sock.closed == 1
    sock = _Socket(["Hello there."], status="incomplete")
    with pytest.raises(RetryableError):
        _realtime(monkeypatch, sock).speak("Hello there.", "gpt-realtime-2.1-mini", voice="alloy")

    def refuse(url, header=None, timeout=None):
        raise websocket.WebSocketBadStatusException("Handshake status %d %s", 401, "Unauthorized",
                                                    resp_body=b'{"error": {"message": "Incorrect API key"}}')
    p = catalog.build(catalog.SPECS["openai"], "sk-test")
    monkeypatch.setattr(websocket, "create_connection", refuse)
    with pytest.raises(AuthError):
        p.speak("Hello there.", "gpt-realtime-2.1-mini", voice="alloy")

    def offline(url, header=None, timeout=None):
        raise OSError("no route to host")
    monkeypatch.setattr(websocket, "create_connection", offline)
    with pytest.raises(NetworkError):
        p.speak("Hello there.", "gpt-realtime-2.1-mini", voice="alloy")


def test_openai_voice_models_being_switched_off_are_not_used_from_day_one(settings, tmp_path, monkeypatch):
    spec = catalog.SPECS["openai"]
    assert spec.defaults["tts"] == "gpt-realtime-2.1-mini" and spec.suggestions["tts"] == ["gpt-realtime-2.1-mini"]
    for old in ("tts-1", "tts-1-hd", "gpt-4o-mini-tts", "gpt-4o-mini-tts-2025-12-15"):
        assert catalog.retired("openai", old), old
    # the same for every other OpenAI model with an end date; the ones that follow them are untouched
    for old in ("gpt-5", "gpt-5-mini", "gpt-5-nano-2025-08-07", "gpt-4.1", "gpt-4.1-mini", "gpt-4o-mini",
                "gpt-4o-transcribe", "gpt-4o-mini-transcribe", "whisper-1"):
        assert catalog.retired("openai", old), old
        assert all(old not in names for names in spec.suggestions.values()), old
    for current in ("gpt-5.6-terra", "gpt-6-luna", "gpt-4o", "gpt-5.1-codex", "o4-mini"):
        assert not catalog.retired("openai", current), current
    assert not catalog.retired("groq", "whisper-1")
    assert not catalog.retired("openai", "gpt-realtime-2.1-mini") and not catalog.retired("openai", "gpt-transcribe")
    assert not catalog.retired("custom", "tts-1")                      # another server's own "tts-1" is its business
    # the account's list still names them until 6 Jan: they are not offered, and a remembered success is not used
    model_cache.save("openai", [ModelInfo("gpt-4o-mini-tts", jobs=frozenset({"tts"})),
                                ModelInfo("tts-1", jobs=frozenset({"tts"})),
                                ModelInfo("gpt-realtime-2.1-mini", jobs=frozenset({"tts"}))])
    model_cache.save_health("openai", "tts", {"job": "tts", "model": "gpt-4o-mini-tts", "ok": True, "ms": 900,
                                              "at": time.time()})
    assert [m.id for m in model_cache.get("openai")] == ["gpt-realtime-2.1-mini"]
    assert model_cache.verified("openai", "tts") is None
    assert model_cache.choices("openai", "tts") == ["gpt-realtime-2.1-mini"]
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-key-000000000000000000000000")
    settings.set("providers", {**settings.get("providers"), "openai": {"enabled": True}})
    assert AIRouter(settings).chain("tts")[0] == Route("openai", "gpt-realtime-2.1-mini")


def test_a_saved_choice_of_a_retired_voice_model_is_dropped_on_upgrade(tmp_path):
    import json

    from parrot import config
    f = tmp_path / "settings.json"
    f.write_text(json.dumps({"settings_version": 8, "cloud_voice": "nova", "cloud_voices": {"openai": "onyx"},
                             "providers": {"openai": {"enabled": True, "models": {"tts": "gpt-4o-mini-tts",
                                                                                  "stt": "gpt-transcribe"}}},
                             "routes": {"tts": ["openai:tts-1", "gemini:gemini-3.8-flash-tts"]}}), encoding="utf-8")
    s = Store(f, config.DEFAULT_SETTINGS)
    config.migrate(s)
    assert s.get("providers")["openai"]["models"] == {"stt": "gpt-transcribe"}
    assert s.get("routes")["tts"] == ["gemini:gemini-3.8-flash-tts"]
    assert s.get("cloud_voices") == {"openai": "cedar"} and s.get("settings_version") == config.SETTINGS_VERSION


def test_gemini_can_read_aloud_so_a_gemini_default_covers_every_job(settings, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaTestKey0000000000000000000000000000")
    settings.set("providers", {**settings.get("providers"), "gemini": {"enabled": True}})
    settings.set("default_provider", "gemini")
    r = AIRouter(settings)
    for job in ("stt", "polish", "command", "vision", "tts"):
        assert r.chain(job)[0].provider == "gemini", job


def test_gemini_speak_returns_the_audio_and_uses_a_gemini_voice(monkeypatch):
    import base64

    from parrot.backend.ai.models.catalog import SPECS, build
    from parrot.backend.ai.providers import gemini as g
    sent = {}

    def fake_post(url, body, headers, provider, model, timeout):
        sent.update(url=url, body=body)
        return {"candidates": [{"content": {"parts": [{"inlineData": {
            "mimeType": "audio/L16;codec=pcm;rate=24000", "data": base64.b64encode(bytes([1, 0]) * 2400).decode()}}]}}]}

    monkeypatch.setattr(g.http, "post_json", fake_post)
    p = build(SPECS["gemini"], "AIzaTestKey", None)
    audio, mime = p.speak("Hello there.", "gemini-2.5-flash-preview-tts", "alloy")     # an OpenAI voice name was saved
    assert len(audio) == 4800 and "24000" in mime
    cfg = sent["body"]["generationConfig"]
    assert cfg["responseModalities"] == ["AUDIO"]
    assert cfg["speechConfig"]["voiceConfig"]["prebuiltVoiceConfig"]["voiceName"] == "Kore"
    assert sent["url"].endswith("gemini-2.5-flash-preview-tts:generateContent")


def test_voices_follow_the_provider():
    from parrot.backend.voice.tts.audio_codec import voice_for, voices_for
    assert "Kore" in voices_for("gemini") and "alloy" in voices_for("openai")
    assert voice_for("gemini", "Puck") == "Puck" and voice_for("gemini", "nova") == "Zephyr"
    assert voice_for("openai", "alloy") == "alloy" and voice_for("openai", "Zephyr") == "marin"
    assert voice_for("gemini", None) in voices_for("gemini") and voice_for("openai", "???") in voices_for("openai")


def test_the_default_model_is_the_best_one_the_account_really_has(settings, tmp_path, monkeypatch):
    from parrot.backend.ai.models import model_cache
    from parrot.backend.ai.providers.base import ModelInfo
    monkeypatch.setenv("PARROT_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaTestKey0000000000000000000000000000")
    settings.set("providers", {"gemini": {"enabled": True}})
    r = AIRouter(settings)
    assert r.default_model("gemini", "tts") == "gemini-2.5-flash-preview-tts"          # models unknown: safe default
    model_cache.save("gemini", [ModelInfo("gemini-2.5-flash-preview-tts", "", frozenset({"tts"})),
                                ModelInfo("gemini-3.8-flash-tts", "", frozenset({"tts"}))])
    assert r.default_model("gemini", "tts") == "gemini-3.8-flash-tts"                  # the faster one it has
    settings.set("providers", {"gemini": {"enabled": True, "models": {"tts": "gemini-2.5-pro-preview-tts"}}})
    assert AIRouter(settings).default_model("gemini", "tts") == "gemini-2.5-pro-preview-tts"   # the user's pick wins


def test_a_retired_model_is_remembered_and_never_used_again(settings, tmp_path, monkeypatch):
    """Gemini listed gemini-2.5-flash but answered 'no longer available': every job silently went to OpenAI."""
    from parrot.backend.ai.models import model_cache
    from parrot.backend.ai.router import Route
    from parrot.backend.ai.transport.errors import ModelError
    monkeypatch.setenv("PARROT_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaTestKey0000000000000000000000000000")
    settings.set("providers", {"gemini": {"enabled": True}, "openai": {"enabled": True}})
    settings.set("default_provider", "gemini")
    r = AIRouter(settings)
    first = r.chain("command")[0]
    assert first.provider == "gemini"
    r.bench(first, ModelError("retired", status=404, provider="gemini", model=first.model))
    assert first.model in model_cache.dead("gemini")
    again = AIRouter(settings).chain("command")
    assert again[0].provider == "gemini" and again[0].model != first.model      # the next Gemini model, not OpenAI
    assert first.model not in [x.model for x in again if x.provider == "gemini"]
    assert first.model not in model_cache.choices("gemini", "command")
    assert Route("gemini", first.model) not in again


def test_a_rate_limit_rests_one_model_briefly_not_the_whole_provider(settings, monkeypatch):
    import types

    from parrot.backend.ai.transport import http
    from parrot.backend.ai.transport.errors import QuotaError, RateLimitError
    resp = types.SimpleNamespace(ok=False, status_code=429, text='{"error": {"message": "You exceeded your current '
                                 'quota, please check your plan and billing details.", "details": [{"retryDelay": "37s"}]}}')
    with pytest.raises(RateLimitError) as e:
        http.raise_for(resp, "gemini", "gemini-flash-latest")
    assert 30 <= e.value.retry_s <= 60
    empty = types.SimpleNamespace(ok=False, status_code=429, text='{"error": {"message": "You exceeded your current '
                                  'quota, please check your plan and billing details.", "type": "insufficient_quota"}}')
    with pytest.raises(QuotaError):                                        # an explicit "no credit" code
        http.raise_for(empty, "openai", "gpt-4.1-mini")
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaTestKey0000000000000000000000000000")
    settings.set("providers", {"gemini": {"enabled": True}, "openai": {"enabled": True}})
    settings.set("default_provider", "gemini")
    r = AIRouter(settings)
    chain = r.chain("command")
    r.bench(chain[0], e.value)
    ordered = r._ordered("command")
    assert ordered[0].provider == "gemini" and ordered[0] != chain[0]      # Gemini's backup model, not OpenAI


def test_the_user_is_told_when_another_provider_steps_in(settings, monkeypatch):
    from parrot.backend.ai.transport.errors import ModelError
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaTestKey0000000000000000000000000000")
    settings.set("providers", {"gemini": {"enabled": True}, "openai": {"enabled": True}})
    settings.set("default_provider", "gemini")
    r = AIRouter(settings)
    told = []
    r.on_fallback = lambda job, wanted, error, used: told.append((job, wanted.provider, used.provider))

    def attempt(job, route, fn, retries=1):
        if route.provider == "gemini":
            raise ModelError("Gemini doesn't offer that model.", status=404, provider="gemini", model=route.model)

        class Res:
            text = "ok"
        return Res()

    monkeypatch.setattr(r, "_attempt", attempt)
    monkeypatch.setattr("parrot.backend.ai.models.model_cache.mark_dead", lambda pid, model: None)
    assert r.run("command", lambda p, m: None).text == "ok"
    assert told == [("command", "gemini", "openai")]


def test_a_route_that_hangs_after_the_first_one_failed_is_not_waited_for(settings, monkeypatch):
    """Seen live: the first Gemini model said "busy" after 4 s, the second kept silent for 25 s before saying
    the same. The second must be overtaken like a first route would be."""
    import time
    import types

    from parrot.backend.ai import router as R
    from parrot.backend.ai.transport.errors import RetryableError
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaTestKey0000000000000000000000000000")
    settings.set("providers", {"gemini": {"enabled": True}})
    settings.set("default_provider", "gemini")
    r = AIRouter(settings)
    monkeypatch.setitem(R.STALL_S, "command", 0.4)
    chain = r.chain("command")
    assert len(chain) >= 3
    asked = []

    def attempt(job, route, fn, retries=1):
        asked.append(route)
        if route == chain[0]:
            raise RetryableError("Google Gemini is busy (503).", status=503, provider="gemini", model=route.model)
        if route == chain[1]:
            time.sleep(2.0)
            raise RetryableError("Google Gemini is busy (503).", status=503, provider="gemini", model=route.model)
        return types.SimpleNamespace(text="ok", usage=None)

    monkeypatch.setattr(r, "_attempt", attempt)
    t0 = time.perf_counter()
    assert r.run("command", lambda p, m: None).text == "ok"
    assert time.perf_counter() - t0 < 1.0                     # half the usual patience (0.2 s), not the 2 s hang
    assert asked == chain[:3] and r.last_route["command"] == str(chain[2])


def test_gemini_thinking_switch_matches_the_model_family():
    from parrot.backend.ai.providers.gemini import GeminiProvider
    cfg = GeminiProvider._gen_config
    assert cfg("gemini-flash-lite-latest", 100, 0.1)["thinkingConfig"] == {"thinkingLevel": "minimal"}
    assert cfg("gemini-flash-latest", 100, 0.1)["thinkingConfig"] == {"thinkingLevel": "low"}
    assert cfg("gemini-2.5-flash", 100, 0.1)["thinkingConfig"] == {"thinkingBudget": 0}
    assert "thinkingConfig" not in cfg("gemini-3.5-transcribe", 100, 0.1)


def test_the_user_is_told_when_another_voice_steps_in(settings, monkeypatch):
    from parrot.backend.ai.transport.errors import ModelError
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaTestKey0000000000000000000000000000")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-000000000000000000000000000000000000")
    settings.set("providers", {"gemini": {"enabled": True}, "openai": {"enabled": True}})
    settings.set("default_provider", "openai")
    r = AIRouter(settings)
    told = []
    r.on_fallback = lambda job, wanted, error, used: told.append((job, wanted.provider, str(error), used.provider))

    class Voice:
        def __init__(self, pid):
            self.pid = pid

        def speak(self, text, model, voice, speed, timeout):
            if self.pid == "openai":
                raise ModelError("OpenAI doesn't offer that voice model.", status=404, provider="openai", model=model)
            return b"audio", "audio/wav"

    monkeypatch.setattr(r, "provider", lambda pid: Voice(pid))
    assert r.speak("Hello there.") == (b"audio", "audio/wav")
    assert told == [("tts", "openai", "OpenAI doesn't offer that voice model.", "gemini")]
    assert r.last_route["tts"].startswith("gemini:")


def test_a_stuck_voice_is_given_up_on_quickly_for_short_text():
    from parrot.backend.ai.router import speak_timeout
    assert speak_timeout("Paris is the capital of France.") == 8      # was 30 s: the answer waited half a minute
    assert 15 < speak_timeout("x" * 300) < 20
    assert speak_timeout("x" * 5000) == 30


def test_clean_up_defaults_to_each_providers_fast_model():
    from parrot.backend.ai.models.catalog import SPECS
    assert SPECS["anthropic"].defaults["polish"] == "claude-haiku-4-5"
    assert SPECS["anthropic"].defaults["command"] == "claude-opus-5-5"     # answers keep the most capable model
    assert SPECS["gemini"].defaults["polish"] == "gemini-flash-lite-latest"


def test_the_stall_backup_stays_on_the_picked_provider(settings):
    from parrot.backend.ai.router import Route
    r = AIRouter(settings)
    routes = r.chain("command")
    assert routes[0].provider == "openai"
    assert r._stall_backup(routes) is not None                        # automatic: any next route
    settings.set("default_provider", "anthropic")
    r = AIRouter(settings)
    routes = r.chain("command")
    backup = r._stall_backup(routes)
    assert routes[0].provider == "anthropic" and (backup is None or backup.provider == "anthropic")
    assert r._stall_backup([Route("anthropic", "claude-opus-5-5")]) is None


def _ok(text="ok"):
    import types
    return types.SimpleNamespace(text=text, usage=None)


def _gemini_and_ollama(settings, monkeypatch, default):
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaTestKey0000000000000000000000000000")
    settings.set("providers", {"gemini": {"enabled": True}, "ollama": {"enabled": True, "models": {
        "command": "llama3.2", "polish": "llama3.2"}}})
    settings.set("default_provider", default)
    return AIRouter(settings)


def test_offline_a_command_is_still_answered_by_a_model_on_this_computer(settings, monkeypatch):
    """Commands go through the stall guard; a network error there used to end the request before Ollama was asked."""
    from parrot.backend.ai.transport.errors import NetworkError
    r = _gemini_and_ollama(settings, monkeypatch, None)
    asked = []

    def attempt(job, route, fn, retries=1):
        asked.append(route.provider)
        if route.provider == "gemini":
            raise NetworkError("Can't reach Google Gemini.", provider="gemini", model=route.model)
        return _ok("from ollama")

    monkeypatch.setattr(r, "_attempt", attempt)
    assert r.run("command", lambda p, m: None).text == "from ollama"
    assert asked.count("gemini") == 1                    # the internet is not walked model by model


def test_offline_with_no_local_model_says_so(settings, monkeypatch):
    from parrot.backend.ai.transport.errors import NetworkError
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaTestKey0000000000000000000000000000")
    settings.set("providers", {"gemini": {"enabled": True}, "openai": {"enabled": True}})
    r = AIRouter(settings)
    asked = []

    def attempt(job, route, fn, retries=1):
        asked.append(route)
        raise NetworkError("Can't reach it.", provider=route.provider, model=route.model)

    monkeypatch.setattr(r, "_attempt", attempt)
    with pytest.raises(NetworkError):
        r.run("command", lambda p, m: None)
    assert len(asked) == 1


def test_a_local_model_that_is_not_running_does_not_stop_a_command(settings, monkeypatch):
    from parrot.backend.ai.transport.errors import NetworkError
    r = _gemini_and_ollama(settings, monkeypatch, "ollama")
    assert r.chain("command")[0].provider == "ollama"

    def attempt(job, route, fn, retries=1):
        if route.provider == "ollama":
            raise NetworkError("Can't reach Ollama.", provider="ollama", model=route.model)
        return _ok("from gemini")

    monkeypatch.setattr(r, "_attempt", attempt)
    assert r.run("command", lambda p, m: None).text == "from gemini"


def test_an_answer_that_is_being_written_is_not_raced(settings, monkeypatch):
    """A long streamed answer takes more than the stall time. It is not stalled: no second request, no bench,
    and the text returned is the text that was on the screen."""
    from parrot.backend.ai import router as R
    monkeypatch.setitem(R.STALL_S, "command", 0.2)
    r = AIRouter(settings)
    chain = r.chain("command")
    asked = []

    def attempt(job, route, fn, retries=1):
        asked.append(route)
        if route == chain[0]:
            time.sleep(0.9)
            return _ok("the long answer")
        return _ok("FAST ANSWER")

    monkeypatch.setattr(r, "_attempt", attempt)
    assert r.run("command", lambda p, m: None, writing=lambda: True).text == "the long answer"
    assert asked == [chain[0]] and not r._benched(chain[0])
    asked.clear()
    assert r.run("command", lambda p, m: None, writing=lambda: False).text == "FAST ANSWER"   # silent: overtaken


def test_a_pinned_provider_that_cannot_do_the_job_is_not_in_the_chain(settings):
    settings.set("routes", {"stt": ["anthropic:claude-haiku-4-5"]})
    r = AIRouter(settings)
    assert all(route.provider != "anthropic" for route in r.chain("stt")) and r.chain("stt")


def test_the_log_names_the_model_that_recognised_the_speech(caplog):
    """Asked on 5 Dec: the log named the clean-up and command models, but not the speech-to-text one."""
    import logging

    from parrot.backend.ai.providers.base import ChatResult
    from parrot.backend.ai.router import AIRouter

    class R(AIRouter):
        def __init__(self):
            pass

        def run(self, job, call):
            return ChatResult(text="hello there", model="gpt-transcribe", provider="openai")
    with caplog.at_level(logging.INFO, logger="parrot.backend.ai.router"):
        assert R().transcribe(b"wav") == "hello there"
    assert any("recognised by openai:gpt-transcribe" in r.getMessage() for r in caplog.records)
    assert not any("hello there" in r.getMessage() for r in caplog.records)      # the model, never the words
