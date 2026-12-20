import pytest

from omnix.config import Settings
from omnix.council import CouncilService, ModelRef
from omnix.providers import ProviderError, verified_zero_price_route
from omnix.routing import Route, Router


@pytest.mark.parametrize("provider", ["groq", "cerebras", "gemini"])
@pytest.mark.parametrize("mode,paid", [("FREE", True), ("FREE", False), ("SMART", False)])
def test_account_free_tier_never_authorises_inference(monkeypatch, provider, mode, paid):
    settings = Settings(provider=provider, model="fixture", mode=mode, allow_paid=paid)
    router = Router(settings)
    router.routes = [Route(provider, "fixture")]
    monkeypatch.setattr("omnix.routing.get_secret", lambda *_: pytest.fail("credential accessed"))
    monkeypatch.setattr("omnix.routing.ModelClient", lambda *_: pytest.fail("provider called"))
    with pytest.raises(ProviderError):
        router.complete([])
    with pytest.raises(PermissionError):
        CouncilService(settings).run([])


def test_free_model_names_are_scoped_to_the_official_endpoint():
    official = Settings(provider="openrouter", model="vendor/model:free")
    custom = Settings(provider="openrouter", model="vendor/model:free", base_url="https://example.invalid/v1")
    assert verified_zero_price_route("openrouter", official.model, official)
    assert not verified_zero_price_route("openrouter", custom.model, custom)
    assert not CouncilService(custom)._free_route(ModelRef("openrouter", custom.model))
    assert not verified_zero_price_route("omniroute", "other", Settings(provider="openai", free_models=["other"]))


def test_local_nemotron_address_does_not_prove_zero_cost():
    assert not verified_zero_price_route("nemotron-local", "fixture", Settings(provider="nemotron-local", base_url="http://127.0.0.1:8000/v1"))
    assert not verified_zero_price_route("nemotron-local", "fixture", Settings(provider="nemotron-local", base_url="http://example.invalid/v1"))
