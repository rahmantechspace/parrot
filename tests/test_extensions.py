"""Providers that aren't built in: a `parrot_ext` package registers them through `catalog.add_spec`."""
import sys
import textwrap
import types

import pytest

from parrot import config
from parrot.backend.ai.models import catalog
from parrot.backend.ai.providers.base import COMMAND, POLISH, STT, Provider, ProviderSpec
from parrot.backend.ai.router import AIRouter, Route
from parrot.backend.storage.json_store import Store


class GatewayProvider(Provider):
    def chat(self, model, system, messages, max_tokens=2000, timeout=45, job=COMMAND):
        raise NotImplementedError


@pytest.fixture
def gateway():
    spec = ProviderSpec(id="gateway", name="Company gateway", tagline="", kind="gateway", base_url="https://gw",
                        jobs=frozenset({STT, POLISH, COMMAND}), defaults={POLISH: "small", COMMAND: "big",
                                                                           STT: "ears"})
    yield spec
    for seq in (catalog.ORDER, catalog.ONBOARDING, catalog.GROUPS["main"]):
        if "gateway" in seq:
            seq.remove("gateway")
    catalog.SPECS.pop("gateway", None)
    catalog.KINDS.pop("gateway", None)


def test_a_featured_extension_comes_first_everywhere(gateway):
    catalog.add_spec(gateway, GatewayProvider, featured=True)
    assert catalog.ORDER[0] == "gateway" and catalog.ONBOARDING[0] == "gateway"
    assert catalog.GROUPS["main"][0] == "gateway"
    assert catalog.ORDER.count("gateway") == 1
    catalog.add_spec(gateway, GatewayProvider, featured=True)          # registering twice doesn't duplicate
    assert catalog.ORDER.count("gateway") == 1


def test_an_unfeatured_extension_goes_last(gateway):
    catalog.add_spec(gateway, GatewayProvider)
    assert catalog.ORDER[-1] == "gateway" and catalog.ONBOARDING[-1] == "gateway"


def test_the_extension_builds_its_own_provider_and_gets_routed(gateway, tmp_path, monkeypatch):
    monkeypatch.setenv("PARROT_GATEWAY_API_KEY", "gw-test-key-0000000000")
    catalog.add_spec(gateway, GatewayProvider, featured=True)
    p = catalog.build(gateway, "k", None)
    assert isinstance(p, GatewayProvider) and p.base_url == "https://gw"
    s = Store(tmp_path / "settings.json", config.DEFAULT_SETTINGS)
    s.set("providers", {"gateway": {"enabled": True}})
    r = AIRouter(s)
    assert r.configured() == ["gateway"]
    assert r.chain(POLISH)[0] == Route("gateway", "small")
    assert Route.parse("gateway:big") == Route("gateway", "big")


def test_a_parrot_ext_package_on_the_path_is_loaded(tmp_path, monkeypatch, gateway):
    pkg = tmp_path / "parrot_ext"
    pkg.mkdir()
    (pkg / "__init__.py").write_text(textwrap.dedent("""
        from parrot.backend.ai.providers.base import COMMAND, POLISH, ProviderSpec
        PROVIDERS = ("gateway",)

        def register(add_spec):
            add_spec(ProviderSpec(id="gateway", name="Company gateway", tagline="", kind="openai",
                                  base_url="https://gw", jobs=frozenset({POLISH, COMMAND})), featured=True)
    """))
    monkeypatch.syspath_prepend(str(tmp_path))
    sys.modules.pop("parrot_ext", None)
    try:
        catalog._load_extensions()
        assert "gateway" in catalog.SPECS and catalog.ORDER[0] == "gateway"
        assert type(catalog.build(catalog.SPECS["gateway"], "k")).__name__ == "OpenAICompatProvider"
    finally:
        sys.modules.pop("parrot_ext", None)


def test_without_an_extension_nothing_changes():
    sys.modules.pop("parrot_ext", None)
    before = list(catalog.ORDER)
    catalog._load_extensions()
    assert catalog.ORDER == before and "parrot_ext" not in sys.modules


def test_a_company_build_can_switch_the_update_feed_and_homepage_off(monkeypatch):
    from parrot import config
    from parrot.backend.ai.models.catalog import SPECS, build
    monkeypatch.setattr(config, "HOMEPAGE", "")
    assert "HTTP-Referer" not in build(SPECS["openrouter"], "sk-or-test")._headers()
    monkeypatch.setattr(config, "HOMEPAGE", "https://example.org/parrot")
    assert build(SPECS["openrouter"], "sk-or-test")._headers()["HTTP-Referer"] == "https://example.org/parrot"
    monkeypatch.setattr(config, "UPDATE_FEED", None)
    from parrot.app import ParrotApp
    got = []
    fake_app = types.SimpleNamespace(settings=types.SimpleNamespace(get=lambda k, d=None: None))
    ParrotApp.check_updates(fake_app, manual=True, on_result=lambda ok, msg, url: got.append((ok, msg, url)))
    assert got and got[0][0] and "handed out" in got[0][1] and got[0][2] == ""
