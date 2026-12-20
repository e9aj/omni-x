from omnix.config import Settings
from omnix.providers import ProviderError
from omnix.routing import Router, Route
from omnix.store import Store
import pytest
import threading
from types import SimpleNamespace


def test_shared_inference_admission_does_not_spend_request_on_token_rejection(monkeypatch, tmp_path):
    calls = []

    class FakeClient:
        def __init__(self, _settings):
            pass

        def complete(self, *_args):
            calls.append('provider-called')
            return {"choices": [{"message": {"content": "synthetic result"}}],
                    "usage": {"prompt_tokens": 3, "completion_tokens": 2}}

    monkeypatch.setattr("omnix.routing.ModelClient", FakeClient)
    store = Store(tmp_path / 'router-admission.sqlite')
    try:
        store.create_request_budget('shared', 2)
        store.create_token_budget('shared', 500)
        router = Router(Settings(provider='omniroute', model='fixture-free', mode='FREE', free_models=['fixture-free']))
        router.reserve_budget = lambda amount: store.reserve_inference_budget('shared', amount)
        router.record_budget_usage = lambda usage: store.record_token_usage('shared', usage)
        messages = [{"role": "user", "content": "synthetic request"}]
        with pytest.raises(ProviderError, match="bounded output limit"):
            router.complete(messages)
        assert store.request_budget('shared')['used'] == 0
        assert store.token_budget('shared')['reserved'] == 0
        router.complete(messages, parameters={"max_tokens": 64})
        assert calls == ['provider-called']
        assert store.request_budget('shared')['used'] == 1
        reserved = store.token_budget('shared')['reserved']
        assert reserved > 64
        assert store.reserve_token_budget('shared', 500 - reserved)
        with pytest.raises(ProviderError, match="request or estimated token allowance"):
            router.complete(messages, parameters={"max_tokens": 64})
        assert calls == ['provider-called']
        assert store.request_budget('shared')['used'] == 1
        assert store.token_budget('shared')['reserved'] == 500
        assert store.token_budget('shared')['reported'] == 5
    finally:
        store.db.close()


def test_shared_inference_admission_keeps_uncertain_provider_failure_charged(monkeypatch, tmp_path):
    calls = []

    class FailingClient:
        def __init__(self, _settings):
            pass

        def complete(self, *_args):
            calls.append('provider-called')
            raise ProviderError('synthetic provider failure')

    monkeypatch.setattr("omnix.routing.ModelClient", FailingClient)
    store = Store(tmp_path / 'uncertain-admission.sqlite')
    try:
        store.create_request_budget('shared', 2)
        store.create_token_budget('shared', 500)
        router = Router(Settings(provider='omniroute', model='fixture-free', mode='FREE', free_models=['fixture-free']))
        router.reserve_budget = lambda amount: store.reserve_inference_budget('shared', amount)
        router.record_budget_usage = lambda usage: store.record_token_usage('shared', usage)
        with pytest.raises(ProviderError, match='synthetic provider failure'):
            router.complete([{"role": "user", "content": "synthetic request"}], parameters={"max_tokens": 64})
        assert calls == ['provider-called']
        assert store.request_budget('shared')['used'] == 1
        assert store.token_budget('shared')['reserved'] > 64
        assert store.token_budget('shared')['unreported'] == 1
    finally:
        store.db.close()


def test_provider_reported_overage_blocks_next_attempt(monkeypatch, tmp_path):
    calls = []

    class OverReportingClient:
        def __init__(self, _settings):
            pass

        def complete(self, *_args):
            calls.append("provider")
            return {"choices": [{"message": {"content": "fixture"}}],
                    "usage": {"prompt_tokens": 600, "completion_tokens": 20}}

    monkeypatch.setattr("omnix.routing.ModelClient", OverReportingClient)
    store = Store(tmp_path / "overage.sqlite")
    try:
        store.create_request_budget("shared", 3)
        store.create_token_budget("shared", 500)
        router = Router(Settings(provider="omniroute", model="fixture-free", mode="FREE", free_models=["fixture-free"]))
        router.reserve_budget = lambda amount: store.reserve_inference_budget("shared", amount)
        router.record_budget_reconciled = lambda usage, estimate: store.record_token_usage("shared", usage, estimate)
        messages = [{"role": "user", "content": "fixture"}]
        router.complete(messages, parameters={"max_tokens": 64})
        budget = store.token_budget("shared")
        assert budget["reserved"] == 620 and budget["reported"] == 620
        with pytest.raises(ProviderError, match="allowance"):
            router.complete(messages, parameters={"max_tokens": 64})
        assert calls == ["provider"] and store.request_budget("shared")["used"] == 1
    finally:
        store.db.close()


def test_revoked_route_guard_blocks_before_credentials_or_provider(monkeypatch):
    router = Router(Settings(provider="openai", mode="SMART", allow_paid=True))
    router.route_guard = lambda _route: False
    monkeypatch.setattr("omnix.routing.get_secret", lambda *_: pytest.fail("credential accessed after revocation"))
    monkeypatch.setattr("omnix.routing.ModelClient", lambda *_: pytest.fail("provider called after revocation"))
    with pytest.raises(ProviderError, match="policy changed"):
        router.complete([{"role": "user", "content": "fixture"}])


@pytest.mark.parametrize("provider", ["openai", "anthropic", "nvidia"])
def test_free_mode_rejects_paid_requested_provider(provider):
    router = Router(Settings(provider=provider, mode="FREE"))
    try:
        router.complete([{"role": "user", "content": "hello"}])
    except ProviderError as exc:
        assert "paid inference requires allow_paid=true" in str(exc)
    else:
        raise AssertionError("FREE mode accepted a paid-only route")


def test_strict_free_blocks_nvidia_even_if_paid_authorisation_is_enabled(monkeypatch):
    monkeypatch.setattr("omnix.routing.get_secret", lambda _name: True)
    monkeypatch.setattr("omnix.routing.ModelClient", lambda *_args: pytest.fail("Strict Free reached NVIDIA inference"))
    router = Router(Settings(provider="nvidia", model="nvidia/nemotron-3-ultra-550b-a55b", mode="FREE", allow_paid=True))
    with pytest.raises(ProviderError, match="Strict Free mode blocks this provider"):
        router.complete([{"role": "user", "content": "synthetic"}])


def test_nvidia_route_never_falls_back_to_another_provider():
    router = Router(Settings(provider="nvidia", model="nvidia/nemotron-3-ultra-550b-a55b", mode="SMART", allow_paid=True))
    assert router._routes() == [Route("nvidia", "nvidia/nemotron-3-ultra-550b-a55b")]


@pytest.mark.parametrize("mode", ["SMART", "PERFORMANCE"])
def test_nvidia_hosted_inference_stays_closed_even_with_paid_settings(monkeypatch, mode):
    monkeypatch.setattr("omnix.routing.get_secret", lambda *_: pytest.fail("disabled route read credentials"))
    monkeypatch.setattr("omnix.routing.ModelClient", lambda *_: pytest.fail("disabled route reached provider"))
    monkeypatch.setattr("omnix.routing.execute_provider", lambda *_args, **_kwargs: pytest.fail("disabled route reached provider worker"))
    router = Router(Settings(provider="nvidia", model="nvidia/nemotron-3-ultra-550b-a55b",
                             mode=mode, allow_paid=True, max_cost_usd=100.0))
    with pytest.raises(ProviderError, match="hosted inference is disabled"):
        router.complete([{"role": "user", "content": "synthetic"}])
    with pytest.raises(ProviderError, match="hosted inference is disabled"):
        router.complete([{"role": "user", "content": "synthetic"}], cancel_event=threading.Event())


def test_chatgpt_plan_requires_task_scoped_financial_authorisation_and_has_no_fallback(monkeypatch):
    attempts = []
    class FakeClient:
        def __init__(self, settings, **_kwargs):
            attempts.append(settings.provider)
        def complete(self, *_args):
            return {"choices": [{"message": {"content": "fixture"}}], "usage": {}}

    monkeypatch.setattr("omnix.routing.ModelClient", FakeClient)
    monkeypatch.setattr("omnix.routing.get_secret", lambda *_args: pytest.fail("OAuth token must remain in its manager"))
    blocked = Router(Settings(provider="chatgpt", model="fixture", mode="SMART", allow_paid=False))
    with pytest.raises(ProviderError, match="financial authorisation"):
        blocked.complete([{"role": "user", "content": "synthetic"}])
    assert attempts == []

    # Global paid-provider permission must never authorise background ChatGPT
    # plan use on its own; only the request-scoped confirmation crosses this gate.
    background = Router(Settings(provider="chatgpt", model="fixture", mode="SMART", allow_paid=True))
    with pytest.raises(ProviderError, match="financial authorisation"):
        background.complete([{"role": "user", "content": "synthetic"}])
    assert attempts == []

    allowed = Router(Settings(provider="chatgpt", model="fixture", mode="SMART", allow_paid=False), plan_usage_authorized=True)
    _, route = allowed.complete([{"role": "user", "content": "synthetic"}])
    assert route == Route("chatgpt", "fixture")
    assert attempts == ["chatgpt"]
    assert allowed._routes() == [Route("chatgpt", "fixture")]


def test_reasoning_effort_never_falls_back_to_another_provider(monkeypatch):
    attempted = []

    class FakeClient:
        def __init__(self, settings):
            attempted.append(settings.provider)

        def complete(self, *_args):
            raise ProviderError("synthetic OpenAI failure")

    monkeypatch.setattr("omnix.routing.get_secret", lambda _name: True)
    monkeypatch.setattr("omnix.routing.ModelClient", FakeClient)
    router = Router(Settings(provider="openai", model="gpt-5.2", mode="SMART", allow_paid=True))
    router.routes = [Route("openai", "gpt-5.2"), Route("groq", "gpt-5.2")]
    with pytest.raises(ProviderError, match="synthetic OpenAI failure"):
        router.complete([{"role": "user", "content": "synthetic"}], parameters={"reasoning_effort": "high"})
    assert attempted == ["openai"]


@pytest.mark.parametrize("mode", ["FREE", "SMART"])
@pytest.mark.parametrize("model", ["vendor/free-model:free", "openrouter/free"])
def test_openrouter_zero_price_models_work_without_paid_authorisation(monkeypatch, mode, model):
    class FakeClient:
        def __init__(self, settings):
            assert settings.provider == "openrouter"
            assert settings.model == model
            assert settings.allow_paid is False

        def complete(self, *_args):
            return {"choices": [{"message": {"content": "free fixture"}}], "usage": {}}

    monkeypatch.setattr("omnix.routing.get_secret", lambda name: name == "OPENROUTER_API_KEY")
    monkeypatch.setattr("omnix.routing.ModelClient", FakeClient)
    router = Router(Settings(provider="openrouter", model=model, mode=mode, allow_paid=False))
    result, route = router.complete([{"role": "user", "content": "fixture"}])
    assert route == Route("openrouter", model)
    assert result["choices"][0]["message"]["content"] == "free fixture"


@pytest.mark.parametrize("mode", ["FREE", "SMART"])
def test_openrouter_paid_models_stay_blocked_without_paid_authorisation(monkeypatch, mode):
    monkeypatch.setattr("omnix.routing.get_secret", lambda name: name == "OPENROUTER_API_KEY")
    monkeypatch.setattr("omnix.routing.ModelClient", lambda *_args: pytest.fail("paid route reached provider"))
    router = Router(Settings(provider="openrouter", model="vendor/paid-model", mode=mode, allow_paid=False))
    with pytest.raises(ProviderError, match="paid inference requires allow_paid=true"):
        router.complete([{"role": "user", "content": "fixture"}])


def test_free_mode_blocks_paid_openrouter_models_even_if_paid_authorisation_exists(monkeypatch):
    monkeypatch.setattr("omnix.routing.get_secret", lambda name: name == "OPENROUTER_API_KEY")
    monkeypatch.setattr("omnix.routing.ModelClient", lambda *_args: pytest.fail("FREE mode reached paid model"))
    router = Router(Settings(provider="openrouter", model="vendor/paid-model", mode="FREE", allow_paid=True))
    with pytest.raises(ProviderError, match="not explicitly marked :free"):
        router.complete([{"role": "user", "content": "fixture"}])


def test_anthropic_route_uses_stream_when_callback_requested(monkeypatch):
    class FakeClient:
        def __init__(self, settings):
            pass

        def stream(self, _messages, _tools, _parameters, on_delta, _cancel):
            on_delta("live")
            return {"choices": [{"message": {"content": "live"}}], "usage": {}}

    monkeypatch.setattr("omnix.routing.get_secret", lambda _: True)
    monkeypatch.setattr("omnix.routing.ModelClient", FakeClient)
    router = Router(Settings(provider="anthropic", mode="SMART", allow_paid=True))
    received = []
    result, route = router.complete([], on_delta=received.append)
    assert route.provider == "anthropic"
    assert received == ["live"]
    assert result["choices"][0]["message"]["content"] == "live"


def test_custom_endpoint_is_not_reused_for_fallback_provider(monkeypatch):
    endpoints = []
    class FakeClient:
        def __init__(self, settings):
            self.settings = settings
            endpoints.append((settings.provider, settings.base_url))

        def complete(self, *_args):
            if self.settings.provider == "omniroute":
                raise ProviderError("unavailable")
            return {"choices": [{"message": {"content": "ok"}}], "usage": {}}

    monkeypatch.setattr("omnix.routing.get_secret", lambda _: True)
    monkeypatch.setattr("omnix.routing.ModelClient", FakeClient)
    router = Router(Settings(provider="omniroute", base_url="http://127.0.0.1:20128/v1", mode="SMART", allow_paid=True, free_models=["local"]))
    router.routes = [Route("omniroute", "local"), Route("groq", "fallback")]
    router.complete([])
    assert endpoints == [("omniroute", "http://127.0.0.1:20128/v1"), ("groq", "")]


def test_partial_stream_failure_is_not_retried_on_another_route(monkeypatch):
    attempted = []

    class FakeClient:
        def __init__(self, settings):
            attempted.append(settings.model)
            self.provider = SimpleNamespace(kind="openai")

        def stream(self, _messages, _tools, _parameters, on_delta, _cancel):
            on_delta("partial")
            raise ProviderError("lost connection")

    monkeypatch.setattr("omnix.routing.ModelClient", FakeClient)
    settings = Settings(provider="omniroute", mode="FREE", model="one-free", free_models=["one-free", "two-free"])
    router = Router(settings)
    router.routes = [Route("omniroute", "one-free"), Route("omniroute", "two-free")]
    received = []
    with pytest.raises(ProviderError, match="interrupted after partial output"):
        router.complete([], on_delta=received.append)
    assert received == ["partial"]
    assert attempted == ["one-free"]


def test_provider_cleanup_failure_is_not_retried(monkeypatch):
    from omnix.provider_process import ProviderCleanupError
    attempted = []
    def fail(settings, *_args, **_kwargs):
        attempted.append(settings.model)
        raise ProviderCleanupError("Provider worker cleanup could not be verified")
    monkeypatch.setattr("omnix.routing.execute_provider", fail)
    settings = Settings(provider="omniroute", mode="FREE", model="one-free", free_models=["one-free", "two-free"])
    router = Router(settings)
    router.routes = [Route("omniroute", "one-free"), Route("omniroute", "two-free")]
    with pytest.raises(ProviderCleanupError):
        router.complete([], cancel_event=threading.Event())
    assert attempted == ["one-free"]


def test_cancelled_provider_failure_does_not_fall_back(monkeypatch):
    cancelled = threading.Event()
    attempted = []
    def fail(settings, *_args, **_kwargs):
        attempted.append(settings.model)
        cancelled.set()
        raise ProviderError("interrupted")
    monkeypatch.setattr("omnix.routing.execute_provider", fail)
    settings = Settings(provider="omniroute", mode="FREE", model="one-free", free_models=["one-free", "two-free"])
    router = Router(settings)
    router.routes = [Route("omniroute", "one-free"), Route("omniroute", "two-free")]
    with pytest.raises(RuntimeError, match="Task cancelled"):
        router.complete([], cancel_event=cancelled)
    assert attempted == ["one-free"]


def test_free_omniroute_prefers_verified_tool_model_and_excludes_failed_model():
    settings = Settings(provider="omniroute", mode="FREE", model="auto/best-free", free_models=["auto/best-free", "ddgw/gpt-5.4-mini", "auto/coding:free"])
    health = {
        "auto/best-free": {"tested": 1, "available": 1, "tool_verified": 1, "tool_probe_verified": 1, "successes": 1, "p95_latency_ms": 100},
        "ddgw/gpt-5.4-mini": {"tested": 1, "available": 0, "tool_verified": 0},
        "auto/coding:free": {"tested": 0, "available": 0, "tool_verified": 0},
    }
    router = Router(settings, model_health_provider=lambda: health)
    assert [route.model for route in router.routes[:2]] == ["auto/best-free", "auto/coding:free"]
    assert "ddgw/gpt-5.4-mini" not in [route.model for route in router.routes]


def test_free_omniroute_excludes_tool_unverified_route_for_tool_task():
    settings = Settings(provider="omniroute", mode="FREE", model="auto/best-free", free_models=["auto/best-free"])
    health = {"auto/best-free": {"tested": 1, "available": 1, "tool_verified": 0}}
    router = Router(settings, model_health_provider=lambda: health)
    try:
        router.complete([], [], requires_tools=True)
    except ProviderError as exc:
        assert "tool calling is not verified" in str(exc)
    else:
        raise AssertionError("tool-unverified FREE route was selected for a tool task")


def test_free_omniroute_prefers_measured_tools_without_cross_provider_guessing(monkeypatch):
    from omnix.model_probe_scope import gateway_probe_scope
    settings = Settings(provider="omniroute", mode="FREE", model="requested-free",
                        free_models=["requested-free", "verified-free"])
    health = {"requested-free": {"tested": 0},
              "verified-free": {"tested": 1, "available": 1, "tool_verified": 1, "tool_probe_verified": 1,
                                "tool_probe_scope": gateway_probe_scope(settings)}}
    calls = []
    class FixtureClient:
        def __init__(self, selected):
            calls.append((selected.provider, selected.model))
        def complete(self, *_args):
            return {"choices": [{"message": {"content": "fixture"}}], "usage": {}}
    monkeypatch.setattr("omnix.routing.ModelClient", FixtureClient)
    router = Router(settings, model_health_provider=lambda: health)
    _, selected = router.complete([{"role": "user", "content": "fixture"}], requires_tools=True)
    assert selected == Route("omniroute", "verified-free")
    assert calls == [("omniroute", "verified-free")]


def test_failed_only_free_gateway_model_has_no_guessed_external_fallback(monkeypatch):
    settings = Settings(provider="omniroute", mode="FREE", model="only-free", free_models=["only-free"])
    router = Router(settings, model_health_provider=lambda: {"only-free": {"tested": 1, "available": 0}})
    monkeypatch.setattr("omnix.routing.get_secret", lambda *_: pytest.fail("credential accessed"))
    monkeypatch.setattr("omnix.routing.ModelClient", lambda *_: pytest.fail("provider accessed"))
    assert router.routes == []
    with pytest.raises(ProviderError, match="No eligible model route"):
        router.complete([{"role": "user", "content": "fixture"}])


def test_local_nemotron_tool_task_is_rejected_before_budget_or_provider(monkeypatch):
    router = Router(Settings(provider="nemotron-local", model="nvidia/nemotron-3-ultra-550b-a55b", mode="SMART"))
    router.reserve_attempt = lambda: pytest.fail("budget reserved")
    monkeypatch.setattr("omnix.routing.ModelClient", lambda *_: pytest.fail("provider accessed"))
    monkeypatch.setattr("omnix.routing.execute_provider", lambda *_args, **_kwargs: pytest.fail("worker accessed"))
    with pytest.raises(ProviderError, match="tool calling is not verified"):
        router.complete([{"role": "user", "content": "fixture"}], tools=[{"type": "function"}], requires_tools=True)
