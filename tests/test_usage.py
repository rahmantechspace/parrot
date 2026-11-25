"""Token economics: what was spent, on which provider, and prices a provider knows better than the table."""
from parrot import config
from parrot.backend.ai import usage as U
from parrot.backend.ai.providers.base import Usage
from parrot.frontend.pages.usage import tokens


def tracker(tmp_path):
    s = config.Store(tmp_path / "settings.json", config.DEFAULT_SETTINGS)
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
    def dial_prices(route):
        return (2.5, 10.0) if route == "acme:gpt-4o" else None
    U.register_prices(dial_prices)
    U.register_prices(dial_prices)                                   # idempotent
    try:
        assert U.PRICE_HOOKS.count(dial_prices) == 1
        assert abs(U.estimate_cost("acme:gpt-4o", 1_000_000, 100_000) - 3.5) < 1e-9
        assert U.estimate_cost("acme:whisper-001", 10, 10) is None    # no hook answer, not in the table
        assert U.estimate_cost("openai:gpt-4o", 1_000_000, 0) == 2.5  # the table still prices the rest
        u = tracker(tmp_path)
        u.record("command", "acme", "gpt-4o", Usage(1_000_000, 0))
        assert abs(u.summary()["month"]["providers"]["acme"]["cost"] - 2.5) < 1e-9
    finally:
        U.PRICE_HOOKS.remove(dial_prices)


def test_token_counts_read_short():
    assert [tokens(n) for n in (0, 12, 999, 1_000, 2_345, 10_000, 123_456, 1_234_567)] == \
        ["0", "12", "999", "1.0k", "2.3k", "10k", "123k", "1.2M"]
