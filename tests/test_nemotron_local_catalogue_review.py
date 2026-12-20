from dataclasses import replace

import pytest

from omnix.config import Settings
from omnix.nemotron_local_catalogue_review import review_local_nemotron_catalogue
from omnix.providers import NVIDIA_NEMOTRON_MODEL, ProviderError


def settings(**overrides):
    endpoint = "http://127.0.0.1:8123/v1"
    return replace(Settings(provider="nemotron-local", model=NVIDIA_NEMOTRON_MODEL,
                            base_url=endpoint, nemotron_local_endpoint=endpoint), **overrides)


def test_explicit_catalogue_review_is_bounded_and_does_not_infer():
    calls = []
    class Client:
        def __init__(self, config):
            calls.append(config)
        def list_models(self):
            calls.append("list")
            return [{"id": "local-ultra", "max_model_len": 8192, "owned_by": "untrusted"},
                    {"id": "other/model", "context_length": True}, {"id": "http://unsafe"}]
    result = review_local_nemotron_catalogue(settings(provider_request_timeout_seconds=120), Client)
    assert calls[0].retry_limit == 0 and calls[0].provider_request_timeout_seconds == 10 and calls[1:] == ["list"]
    assert result == {"endpoint": "http://127.0.0.1:8123/v1", "requested_id": NVIDIA_NEMOTRON_MODEL,
                      "models": [{"id": "local-ultra", "context_length": 8192},
                                 {"id": "other/model", "context_length": None}],
                      "omitted": 1, "identity_verified": False, "inference_sent": False}


@pytest.mark.parametrize("config", [
    settings(provider="nvidia"), settings(mode="FREE"),
    settings(base_url="http://127.0.0.1:9999/v1"),
    settings(nemotron_local_endpoint="https://example.com/v1"),
    settings(nemotron_local_alias="local-ultra", nemotron_local_alias_endpoint="http://127.0.0.1:9999/v1"),
])
def test_rejects_unapproved_routes_before_constructing_client(config):
    def unexpected(_):
        pytest.fail("No catalogue request should be attempted")
    with pytest.raises(ValueError):
        review_local_nemotron_catalogue(config, unexpected)


def test_ambiguous_or_failed_catalogue_fails_without_exposing_response():
    class Duplicate:
        def __init__(self, _): pass
        def list_models(self): return [{"id": "same"}, {"id": "same"}]
    class Failed:
        def __init__(self, _): pass
        def list_models(self): raise ProviderError("synthetic private response")
    for client in (Duplicate, Failed):
        with pytest.raises(ValueError, match="could not be reviewed") as error:
            review_local_nemotron_catalogue(settings(), client)
        assert "synthetic private" not in str(error.value)
