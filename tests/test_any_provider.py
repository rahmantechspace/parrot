"""One pipeline for every provider: the same rules whoever answers, learned only from real requests."""
import types

import pytest

from parrot import config
from parrot.backend.ai.models import adapt, model_cache
from parrot.backend.ai.models.catalog import ORDER
from parrot.backend.ai.providers.base import ModelInfo
from parrot.backend.ai.router import AIRouter, Route
from parrot.backend.ai.transport import http
from parrot.backend.ai.transport.errors import (
    AIError,
    AuthError,
    ModelError,
    QuotaError,
    RateLimitError,
    RetryableError,
)
from parrot.backend.storage.json_store import Store


@pytest.fixture(autouse=True)
def _own_data(tmp_path, monkeypatch):
    monkeypatch.setenv("PARROT_DATA_DIR", str(tmp_path))
    model_cache._last_note.clear()


def _resp(status, text, headers=None):
    return types.SimpleNamespace(ok=False, status_code=status, text=text, headers=headers or {})


# ----------------------------------------------------------------------------- the same error rules for everyone
@pytest.mark.parametrize("pid", [p for p in ORDER if p != "local"])
def test_every_provider_gets_the_same_error_rules(pid):
    with pytest.raises(AuthError):
        http.raise_for(_resp(401, '{"error": {"message": "bad key"}}'), pid, "m")
    with pytest.raises(ModelError):
        http.raise_for(_resp(404, '{"error": {"message": "This model is no longer available"}}'), pid, "m")
    with pytest.raises(QuotaError):
        http.raise_for(_resp(402, '{"error": {"message": "payment required"}}'), pid, "m")
    with pytest.raises(RateLimitError) as e:                       # vague "quota" wording is a rate limit...
        http.raise_for(_resp(429, '{"error": {"message": "You exceeded your current quota"}}',
                             {"retry-after": "12"}), pid, "m")
    assert e.value.retry_s == 12                                   # ...rested for as long as the provider says
    with pytest.raises(RateLimitError) as e:
        http.raise_for(_resp(429, '{"error": {"message": "Requests per day limit reached"}}'), pid, "m")
    assert e.value.retry_s == 3600


# ----------------------------------------------------------------------------- optional settings adapt, once
def test_a_rejected_setting_is_dropped_and_remembered():
    sent = []

    def call(body):
        sent.append(dict(body))
        if "temperature" in body:
            raise AIError("Unsupported parameter: 'temperature' is not supported with this model.", status=400)
        return "ok"

    body = {"model": "m1", "temperature": 0.2, "max_tokens": 100}
    assert adapt.send(call, body, ["temperature", "max_tokens"], "anyone", "m1") == "ok"
    assert len(sent) == 2 and "temperature" not in sent[1] and sent[1]["max_tokens"] == 100   # only that knob
    sent.clear()
    assert adapt.send(call, body, ["temperature", "max_tokens"], "anyone", "m1") == "ok"
    assert len(sent) == 1 and "temperature" not in sent[0]         # learned: no failed request the second time
    sent.clear()
    adapt.send(call, {"model": "m2", "temperature": 0.2}, ["temperature"], "anyone", "m2")
    assert len(sent) == 2                                          # each model learns for itself


def test_a_renamed_setting_moves_its_value_and_nested_ones_are_found():
    def call(body):
        if "max_tokens" in body:
            raise AIError("Unsupported parameter: 'max_tokens'. Use 'max_completion_tokens' instead.", status=400)
        return body

    out = adapt.send(call, {"max_tokens": 300, "temperature": 0.1}, ["temperature", "max_tokens"], "x", "o-model",
                     swap={"max_tokens": "max_completion_tokens"})
    assert out == {"max_completion_tokens": 300, "temperature": 0.1}

    def gem(body):
        if "thinkingConfig" in body["generationConfig"]:
            raise AIError("Thinking level is not supported for this model.", status=400)
        return body

    out = adapt.send(gem, {"generationConfig": {"maxOutputTokens": 50, "thinkingConfig": {"thinkingLevel": "low"}}},
                     ["generationConfig.thinkingConfig"], "y", "g-model")
    assert out == {"generationConfig": {"maxOutputTokens": 50}}


def test_an_error_that_is_not_about_a_setting_is_raised_unchanged():
    def call(body):
        raise AIError("The audio file is corrupt.", status=400)

    with pytest.raises(AIError, match="corrupt"):
        adapt.send(call, {"temperature": 0.2}, ["temperature"], "z", "m")
    assert model_cache.quirks("z", "m") == set()                   # nothing wrongly "learned"
    with pytest.raises(RateLimitError):
        adapt.send(lambda b: (_ for _ in ()).throw(RateLimitError("busy", status=429)), {"temperature": 1},
                   ["temperature"], "z", "m")


# ----------------------------------------------------------------------------- a provider Parrot has never seen
@pytest.fixture
def custom(tmp_path):
    s = Store(tmp_path / "settings.json", config.DEFAULT_SETTINGS)
    s.set("providers", {"custom": {"enabled": True, "base_url": "http://my-server.example/v1"}})
    model_cache.save("custom", [ModelInfo("acme-large", "", frozenset({"polish", "command"})),
                                ModelInfo("acme-mini", "", frozenset({"polish", "command"})),
                                ModelInfo("acme-whisper", "", frozenset({"stt"}))])
    return AIRouter(s)


def test_an_unknown_server_works_from_its_own_model_list(custom):
    assert custom.chain("polish")[0] == Route("custom", "acme-mini")       # quick-looking model first
    assert custom.chain("stt")[0] == Route("custom", "acme-whisper")
    assert [r.model for r in custom.chain("polish")] == ["acme-mini", "acme-large"]   # its own backup


def test_a_retired_model_costs_one_failed_request_then_is_never_tried_again(custom, monkeypatch):
    asked = []

    def attempt(job, route, fn, retries=1):
        asked.append(route.model)
        if route.model == "acme-mini":
            raise ModelError("gone", status=404, provider="custom", model=route.model)
        model_cache.note_success(route.provider, job, route.model, 800)
        return types.SimpleNamespace(text="ok")

    monkeypatch.setattr(custom, "_attempt", attempt)
    assert custom.run("polish", lambda p, m: None).text == "ok"
    assert asked == ["acme-mini", "acme-large"]                    # one real failure, then the backup
    asked.clear()
    assert custom.run("polish", lambda p, m: None).text == "ok"
    assert asked == ["acme-large"]                                 # no test requests, no second failure
    assert custom.chain("polish")[0].model == "acme-large"
    assert model_cache.verified("custom", "polish") == "acme-large"   # known-good, learned from real use


def test_an_overloaded_model_is_not_asked_twice_the_next_route_answers(custom, monkeypatch):
    """6 Oct: Gemini's flash model answered 503 all afternoon; the retry on the same model doubled the wait."""
    from parrot.backend.ai.router import Route
    asked = []

    class P:
        def chat(self, model, *a, **k):
            asked.append(model)
            if model == "acme-mini":
                raise RetryableError("busy (503)", status=503, provider="custom", model=model)
            return types.SimpleNamespace(text="from large", usage=None)
    monkeypatch.setattr(custom, "provider", lambda pid: P())
    assert custom.run("command", lambda p, m: p.chat(m)).text == "from large"
    assert asked == ["acme-mini", "acme-large"]                    # one failure, straight to the backup
    assert custom._benched(Route("custom", "acme-mini"))


def test_a_stalled_route_is_overtaken_by_the_next_one(custom, monkeypatch):
    import time

    from parrot.backend.ai import router as R
    from parrot.backend.ai.router import Route
    monkeypatch.setitem(R.STALL_S, "command", 0.3)
    asked = []

    def attempt(job, route, fn, retries=1):
        asked.append(route.model)
        if route.model == "acme-mini":
            time.sleep(1.0)                                            # the provider is dragging its feet
            return types.SimpleNamespace(text="slow", usage=None)
        return types.SimpleNamespace(text="fast", usage=None)
    monkeypatch.setattr(custom, "_attempt", attempt)
    t0 = time.perf_counter()
    assert custom.run("command", lambda p, m: None).text == "fast"
    assert time.perf_counter() - t0 < 0.9                              # didn't wait for the slow one
    assert asked == ["acme-mini", "acme-large"]
    assert custom.last_route["command"] == "custom:acme-large"
    assert custom._benched(Route("custom", "acme-mini"))              # the slow one rests for a while
    # a route that answers in time is never hedged
    asked.clear()
    monkeypatch.setattr(custom, "_attempt", lambda job, route, fn, retries=1: (asked.append(route.model),
                                                                              types.SimpleNamespace(text="quick", usage=None))[1])
    for r in list(custom._bench):
        custom._bench.pop(r)
    assert custom.run("command", lambda p, m: None).text == "quick" and asked == ["acme-mini"]


def test_a_busy_model_rests_for_the_providers_time_and_the_account_stays_usable(custom):
    first = custom.chain("command")[0]
    custom.bench(first, RateLimitError("busy", retry_s=40, status=429, provider="custom", model=first.model))
    ordered = custom._ordered("command")
    assert ordered[0].provider == "custom" and ordered[0] != first
    assert not custom._benched(Route("custom", "acme-whisper"))    # other jobs are untouched


@pytest.mark.parametrize("body", [
    "Unsupported parameter: 'max_tokens' is not supported with this model. Use 'max_completion_tokens' instead.",
    "Unsupported value: 'temperature' is not supported with this model.",
    "Thinking level is not supported for this model.",
    "thinking_budget is not supported by this model"])
def test_a_rejected_setting_is_not_a_missing_model(body):
    """These used to read as "the model was retired": no retry without the setting, and ten minutes on the bench."""
    import json
    with pytest.raises(AIError) as e:
        http.raise_for(_resp(400, json.dumps({"error": {"message": body}})), "azure", "my-deploy")
    assert not isinstance(e.value, ModelError) and e.value.status == 400


def test_a_wrong_address_is_not_a_retired_model():
    with pytest.raises(ModelError) as e:                       # still a reason to ask the next route
        http.raise_for(_resp(404, "404 page not found"), "custom", "m")
    assert not e.value.retired and "URL" in str(e.value)
    with pytest.raises(ModelError) as e:
        http.raise_for(_resp(404, '{"error": {"message": "The model `m` does not exist"}}'), "openai", "m")
    assert e.value.retired
    with pytest.raises(ModelError):
        http.raise_for(_resp(400, '{"error": {"message": "The model `m` has been decommissioned"}}'), "groq", "m")


def test_every_built_in_model_is_classified_for_the_job_it_is_listed_for():
    """`classify_model` decides what a fetched model list offers. A default it does not recognise for its own
    job disappears from the choices as soon as the list is fetched."""
    from parrot.backend.ai.models.catalog import SPECS
    from parrot.backend.ai.providers.openai_compat import classify_model
    missed = []
    for pid, spec in SPECS.items():
        if spec.kind not in ("openai", "xai"):
            continue
        named = {(job, m) for job, m in spec.defaults.items() if m}
        named |= {(job, m) for job, ms in spec.suggestions.items() for m in ms}
        missed += [f"{pid}:{m} for {job}" for job, m in sorted(named) if job not in classify_model(m)]
    assert not missed, missed


def test_non_reasoning_models_keep_their_temperature():
    from parrot.backend.ai.providers.openai_compat import _REASONING
    for m in ("grok-4.20-0309-non-reasoning", "grok-4-fast-non-reasoning"):
        assert not _REASONING.search(m), m
    for m in ("grok-4.3", "gpt-6-luna", "o3", "grok-4-fast-reasoning", "openai/gpt-5.6-terra", "deepseek-reasoner"):
        assert _REASONING.search(m), m


def test_openrouter_requests_are_not_counted_as_free():
    from parrot.backend.ai import usage
    from parrot.backend.ai.models.catalog import SPECS
    for model in {m for m in SPECS["openrouter"].defaults.values() if m}:
        maker = model.split("/")[0]
        if maker in usage._MAKERS:
            assert usage.estimate_cost(f"openrouter:{model}", 1_000_000, 1_000_000), model
