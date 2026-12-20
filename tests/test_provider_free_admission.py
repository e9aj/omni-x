import pytest

from omnix.config import Settings
from omnix.providers import ModelClient, ProviderError


@pytest.mark.parametrize("provider", ["openai", "anthropic", "openrouter", "groq", "gemini"])
@pytest.mark.parametrize("method", ["complete", "stream"])
def test_direct_smart_client_requires_paid_authorisation_before_transport(monkeypatch, provider, method):
    client = ModelClient(Settings(provider=provider, model="paid-fixture", mode="SMART", allow_paid=False),
                         credential_override="synthetic-fixture")
    monkeypatch.setattr(client, "_post", lambda *_: pytest.fail("inference sent"))
    monkeypatch.setattr(client, "_anthropic", lambda *_: pytest.fail("inference sent"))
    monkeypatch.setattr(client, "_anthropic_stream", lambda *_: pytest.fail("stream sent"))
    monkeypatch.setattr("urllib.request.build_opener", lambda *_: pytest.fail("stream sent"))
    with pytest.raises(ProviderError, match="explicit paid-use authorisation"):
        getattr(client, method)([{"role": "user", "content": "synthetic fixture"}])


@pytest.mark.parametrize("mode", ["FREE", "SMART"])
@pytest.mark.parametrize("method", ["complete", "stream"])
def test_nemotron_free_endpoint_blocks_private_context_before_transport(monkeypatch, mode, method):
    client = ModelClient(Settings(provider="openrouter", model="nvidia/nemotron-3-ultra-550b-a55b:free",
                                 mode=mode, allow_paid=True), credential_override="synthetic-fixture")
    monkeypatch.setattr(client, "_post", lambda *_: pytest.fail("inference sent"))
    monkeypatch.setattr("urllib.request.build_opener", lambda *_: pytest.fail("stream sent"))
    with pytest.raises(ProviderError, match="personal or confidential"):
        getattr(client, method)([{"role": "user", "content": "synthetic private context"}])


@pytest.mark.parametrize("method", ["complete", "stream"])
def test_direct_chatgpt_requires_request_authorisation(monkeypatch, method):
    monkeypatch.setattr("omnix.chatgpt_plan.stream", lambda *_a, **_k: pytest.fail("plan inference sent"))
    settings = Settings(provider="chatgpt", model="fixture", mode="SMART", allow_paid=True)
    with pytest.raises(ProviderError, match="request-level financial authorisation"):
        getattr(ModelClient(settings), method)([])
    client = ModelClient(settings, plan_usage_authorized=True, plan_account_id="oaiapp_fixture")
    monkeypatch.setattr("omnix.chatgpt_plan.stream", lambda *_a, **kwargs: kwargs)
    assert getattr(client, method)([])["account_id"] == "oaiapp_fixture"
    settings.mode = "FREE"
    with pytest.raises(ProviderError, match="Strict Free"):
        getattr(client, method)([])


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
    monkeypatch.setattr("omnix.discovery.current_free_model", lambda _settings, _model: {"id": "fixture-free"})
    assert client.complete([{"role": "user", "content": "fixture"}]) == {"choices": []}


@pytest.mark.parametrize("method", ["complete", "stream"])
def test_strict_free_rechecks_gateway_before_sending_content(monkeypatch, method):
    client = ModelClient(Settings(provider="omniroute", model="formerly-free", mode="FREE",
                                  free_models=["formerly-free"]), credential_override="synthetic-fixture")

    def changed(_settings, _model):
        raise ValueError("not advertised as free")

    monkeypatch.setattr("omnix.discovery.current_free_model", changed)
    monkeypatch.setattr(client, "_post", lambda *_: pytest.fail("inference sent"))
    monkeypatch.setattr("urllib.request.build_opener", lambda *_: pytest.fail("stream sent"))
    with pytest.raises(ProviderError, match="could not be verified"):
        getattr(client, method)([{"role": "user", "content": "fixture"}])


def test_strict_free_tools_require_current_declared_capability(monkeypatch):
    client = ModelClient(Settings(provider="omniroute", model="fixture-free", mode="FREE",
                                  free_models=["fixture-free"]), credential_override="synthetic-fixture")
    monkeypatch.setattr("omnix.discovery.current_free_model", lambda *_: {"id": "fixture-free", "capabilities": {"tool_calling": False}})
    monkeypatch.setattr(client, "_post", lambda *_: pytest.fail("inference sent"))
    with pytest.raises(ProviderError, match="tool calling is not verified"):
        client.complete([], [{"type": "function", "function": {"name": "fixture"}}])


@pytest.mark.parametrize("method", ["complete", "stream"])
def test_smart_gateway_also_blocks_undeclared_tools(monkeypatch, method):
    client = ModelClient(Settings(provider="omniroute", model="fixture", mode="SMART", allow_paid=True),
                         credential_override="synthetic-fixture")
    monkeypatch.setattr("omnix.discovery.current_gateway_model", lambda *_: {"id": "fixture"})
    monkeypatch.setattr(client, "_post", lambda *_: pytest.fail("inference sent"))
    monkeypatch.setattr("urllib.request.build_opener", lambda *_: pytest.fail("stream sent"))
    with pytest.raises(ProviderError, match="tool calling is not verified"):
        getattr(client, method)([], [{"type": "function", "function": {"name": "fixture"}}])


@pytest.mark.parametrize("method", ["complete", "stream"])
def test_smart_gateway_without_paid_authorisation_requires_current_free_evidence(monkeypatch, method):
    client = ModelClient(Settings(provider="omniroute", model="unknown", mode="SMART", allow_paid=False),
                         credential_override="synthetic-fixture")
    monkeypatch.setattr(client, "_post", lambda *_: pytest.fail("inference sent"))
    monkeypatch.setattr("urllib.request.build_opener", lambda *_: pytest.fail("stream sent"))
    with pytest.raises(ProviderError, match="verified free eligibility"):
        getattr(client, method)([])
