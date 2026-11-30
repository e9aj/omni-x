import pytest

from omnix.config import Settings
from omnix.providers import ModelClient, ProviderError


def test_direct_provider_refuses_custom_origin_before_loading_credentials(monkeypatch):
    monkeypatch.setattr("omnix.providers.get_secret", lambda _: pytest.fail("credential was read"))
    with pytest.raises(ProviderError, match="official origin"):
        ModelClient(Settings(provider="openai", base_url="https://other.example/v1"))


def test_direct_provider_accepts_official_origin(monkeypatch):
    monkeypatch.setattr("omnix.providers.get_secret", lambda _: "synthetic")
    client = ModelClient(Settings(provider="openai", base_url="https://api.openai.com/v1"))
    assert client.provider.name == "openai"
