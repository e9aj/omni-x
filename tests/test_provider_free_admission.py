import pytest

from omnix.config import Settings
from omnix.providers import ModelClient, ProviderError


@pytest.mark.parametrize("provider,model,base", [
    ("openai", "gpt-test", ""),
    ("anthropic", "claude-test", ""),
    ("chatgpt", "plan-test", ""),
    ("omniroute", "unverified", ""),
    ("openrouter", "example:free", "https://example.invalid/v1"),
])
@pytest.mark.parametrize("method", ["complete", "stream"])
def test_direct_strict_free_clients_reject_unverified_routes_before_dispatch(provider, model, base, method):
    with pytest.raises(ProviderError, match="Strict Free|official origin"):
        client = ModelClient(Settings(provider=provider, model=model, base_url=base, mode="FREE", allow_paid=True),
                             credential_override="synthetic-fixture")
        getattr(client, method)([{"role": "user", "content": "fixture"}])


def test_direct_strict_free_client_accepts_scoped_gateway_model(monkeypatch):
    client = ModelClient(Settings(provider="omniroute", model="fixture-free", mode="FREE",
                                  free_models=["fixture-free"]), credential_override="synthetic-fixture")
    monkeypatch.setattr(client, "_post", lambda *_: {"choices": []})
    assert client.complete([{"role": "user", "content": "fixture"}]) == {"choices": []}
