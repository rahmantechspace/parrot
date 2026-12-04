"""Token economics: what was spent, on which provider, and prices a provider knows better than the table."""
from parrot import config
from parrot.backend.ai import usage as U
from parrot.backend.ai.providers.base import Usage
from parrot.backend.storage.json_store import Store
from parrot.frontend.pages.usage import tokens


def tracker(tmp_path):
    s = Store(tmp_path / "settings.json", config.DEFAULT_SETTINGS)
    return U.UsageTracker(s, tmp_path / "usage.json")


def test_tokens_are_summed_per_route_and_per_provider_with_the_most_used_one_on_top(tmp_path):
    u = tracker(tmp_path)
    u.record("polish", "acme", "gemini-3.1-flash-lite", Usage(1200, 300))
    u.record("polish", "acme", "gemini-3.1-flash-lite", Usage(800, 200))
    u.record("command", "acme", "gpt-4o", Usage(500, 100))
    u.record("polish", "openai", "gpt-4.1-mini", Usage(100, 50))
    u.record("polish", "openai", "gpt-4.1-mini", Usage(0, 0), ok=False, error="boom")
    s = u.summary()
    m = s["month"]
    assert m["in"] == 2600 and m["out"] == 650 and m["requests"] == 5 and m["errors"] == 1
    assert m["routes"]["acme:gemini-3.1-flash-lite"] == {"requests": 2, "cost": 0.0, "errors": 0, "in": 2000, "out": 500}
    assert m["providers"]["acme"]["requests"] == 3 and m["providers"]["acme"]["in"] == 2500
    assert m["providers"]["openai"] == {"requests": 2, "errors": 1, "in": 100, "out": 50,
                                        "cost": m["providers"]["openai"]["cost"]}
    assert m["providers"]["openai"]["cost"] > 0                       # priced from the built-in table
    assert s["top_provider"] == "acme"
    assert U.UsageTracker.top_provider({"providers": {}}) is None


def test_a_price_hook_beats_the_built_in_table_and_unknown_routes_cost_nothing(tmp_path):
    def extension_prices(route):
        return (2.5, 10.0) if route == "acme:gpt-4o" else None
    U.register_prices(extension_prices)
    U.register_prices(extension_prices)                                   # idempotent
    try:
        assert U.PRICE_HOOKS.count(extension_prices) == 1
        assert abs(U.estimate_cost("acme:gpt-4o", 1_000_000, 100_000) - 3.5) < 1e-9
        assert U.estimate_cost("acme:whisper-001", 10, 10) is None    # no hook answer, not in the table
        assert U.estimate_cost("openai:gpt-4o", 1_000_000, 0) == 2.5  # the table still prices the rest
        u = tracker(tmp_path)
        u.record("command", "acme", "gpt-4o", Usage(1_000_000, 0))
        assert abs(u.summary()["month"]["providers"]["acme"]["cost"] - 2.5) < 1e-9
    finally:
        U.PRICE_HOOKS.remove(extension_prices)


def test_token_counts_read_short():
    assert [tokens(n) for n in (0, 12, 999, 1_000, 2_345, 10_000, 123_456, 1_234_567)] == \
        ["0", "12", "999", "1.0k", "2.3k", "10k", "123k", "1.2M"]


# ----------------------------------------------------------------------------- the built-in price list
def test_the_models_parrot_picks_by_default_all_have_a_price():
    """A default with no price would show as free on the Usage page and never trip the budget alert."""
    from parrot.backend.ai.models import catalog
    from parrot.backend.ai.providers.base import STT, TTS
    missing = []
    for pid in ("gemini", "openai", "xai", "anthropic", "groq", "mistral", "deepseek"):
        for job, model in catalog.SPECS[pid].defaults.items():
            route = f"{pid}:{model}"
            kind = {"audio_seconds": 60} if job == STT and pid != "gemini" else \
                {"characters": 1000} if job == TTS else {"input_tokens": 1000, "output_tokens": 1000}
            if not U.estimate_cost(route, **kind):
                missing.append(f"{route} ({job})")
    assert missing == []


def test_a_specific_model_is_priced_before_its_family():
    def per_million(route):
        return U.estimate_cost(route, 1_000_000, 1_000_000, now=0)
    assert per_million("openai:gpt-6-luna") == 0.10 + 0.50
    assert per_million("openai:gpt-5.6-terra") == 2.0 + 12.0          # not the retired gpt-5 price
    assert per_million("openai:gpt-6.1-terra") == 1.0 + 5.0
    assert per_million("openai:gpt-5.4-mini") == 0.75 + 4.50           # the clean-up default, not the gpt-5 price
    assert per_million("openai:gpt-6.2-astra") == 8.0 + 40.0 and per_million("openai:gpt-6-astra") == 10.0 + 50.0
    assert per_million("gemini:gemini-3.5-flash-lite") == 0.30 + 2.50
    assert per_million("gemini:gemini-2.5-flash-lite") == 0.10 + 0.40
    assert per_million("xai:grok-4.20-0309-non-reasoning") == 1.25 + 2.50 and per_million("xai:grok-4.7") == 2.0 + 6.0


def test_speech_is_priced_by_the_minute_in_and_by_the_character_out():
    assert abs(U.estimate_cost("openai:gpt-transcribe", audio_seconds=600) - 0.045) < 1e-9
    assert abs(U.estimate_cost("xai:grok-voice-transcribe-2.0", audio_seconds=3600) - 0.10) < 1e-9
    assert abs(U.estimate_cost("xai:grok-tts", characters=1_000_000) - 15.0) < 1e-9
    assert U.estimate_cost("gemini:gemini-3.8-flash-lite-tts", characters=1_000_000) == 10.0


def test_an_announced_price_change_applies_from_its_day():
    from datetime import datetime
    before, after = datetime(2026, 12, 31, 12).timestamp(), datetime(2027, 1, 1, 12).timestamp()
    for route in ("gemini:gemini-flash-latest", "gemini:gemini-3.8-flash"):
        assert U.estimate_cost(route, 1_000_000, 0, now=before) == 0.75
        assert U.estimate_cost(route, 1_000_000, 0, now=after) == 1.50
    assert U.estimate_cost("gemini:gemini-flash-lite-latest", 1_000_000, 0, now=after) == 0.30     # lite is unchanged
