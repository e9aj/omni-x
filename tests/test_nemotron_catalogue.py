import pytest

from omnix.nemotron_catalogue import catalogue_models
from omnix.config import Settings
from omnix.providers import ModelClient, NVIDIA_NEMOTRON_MODEL, ProviderError


def test_local_catalogue_uses_deployment_limits_without_claiming_hosted_capabilities():
    models = catalogue_models("nemotron-local", [
        {"id": "other", "context_length": 999},
        {"id": NVIDIA_NEMOTRON_MODEL, "max_model_len": 8192, "context_length": 1_000_000,
         "owned_by": "service", "capabilities": {"reasoning": True, "function_calling": True}},
    ])
    assert models == [{"id": NVIDIA_NEMOTRON_MODEL, "owned_by": "service", "free": False,
                       "context_length": 8192, "capabilities": {}}]


@pytest.mark.parametrize("value", [None, True, 0, -1, 10_000_001, "1000000", float("nan")])
def test_local_catalogue_does_not_assume_model_card_context(value):
    model = catalogue_models("nemotron-local", [{"id": NVIDIA_NEMOTRON_MODEL,
                              "max_model_len": value, "owned_by": "\nspoof"}])[0]
    assert model["context_length"] is None
    assert model["capabilities"] == {}
    assert model["owned_by"] == "Local service"
    assert model["free"] is False


def test_hosted_published_metadata_does_not_grant_free_or_tools():
    reviewed, other = catalogue_models("nvidia", [
        {"id": NVIDIA_NEMOTRON_MODEL}, {"id": "unreviewed", "capabilities": {"function_calling": True}},
    ])
    assert reviewed["context_length"] is None
    assert reviewed["capabilities"]["reasoning"] is True
    assert reviewed["capabilities"]["function_calling"] is False
    assert reviewed["free"] is False
    assert other["context_length"] is None and other["capabilities"] == {}


@pytest.mark.parametrize("value", [None, True, 0, -1, "1000000", 10_000_001])
def test_hosted_catalogue_never_substitutes_published_maximum_for_missing_limit(value):
    model = catalogue_models("nvidia", [{"id": NVIDIA_NEMOTRON_MODEL, "context_length": value}])[0]
    assert model["context_length"] is None
    assert model["free"] is False


def test_hosted_catalogue_preserves_explicit_endpoint_limit():
    model = catalogue_models("nvidia", [{"id": NVIDIA_NEMOTRON_MODEL, "context_length": 262144}])[0]
    assert model["context_length"] == 262144


@pytest.mark.parametrize("method", ["complete", "stream"])
@pytest.mark.parametrize(("provider", "mode", "error"), [
    ("nvidia", "SMART", "hosted inference is disabled"),
    ("nvidia", "FREE", "hosted inference is disabled"),
    ("nemotron-local", "FREE", "Strict Free mode blocks"),
])
def test_direct_transport_cannot_bypass_nemotron_admission(monkeypatch, method, provider, mode, error):
    client = ModelClient(Settings(provider=provider, model=NVIDIA_NEMOTRON_MODEL,
                                  mode=mode, allow_paid=True), credential_override="synthetic-fixture")
    monkeypatch.setattr(ModelClient, "_post", lambda *_args: pytest.fail("request reached transport"))
    monkeypatch.setattr("urllib.request.build_opener", lambda *_args: pytest.fail("stream reached transport"))
    with pytest.raises(ProviderError, match=error):
        getattr(client, method)([{"role": "user", "content": "synthetic"}])
