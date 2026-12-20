"""Local-only broker contract tests. No provider, credential or network use."""
import json
import threading
import time

import pytest

from omnix.config import Settings
from omnix import lpac_provider_broker as broker


def make_broker(monkeypatch, admit=lambda _: True, stream=True):
    monkeypatch.setattr(broker, "_BROKERED_LPAC_PROVIDER_ENABLED", True)
    settings = Settings(provider="omniroute", model="synthetic")
    messages = [{"role": "user", "content": "synthetic request"}]
    lease = broker.LpacProviderBroker(settings, messages, None, {"max_tokens": 10}, stream, None, admit)
    return lease, settings, messages


def frame(lease, **extra):
    return json.dumps({"type": "provider_request", "request_id": lease.request_id(), **extra}).encode() + b"\n"


def dispatch(lease, data, **kwargs):
    return lease.dispatch(data, kwargs.pop("send_frame", lambda _: None),
                          cancel_event=kwargs.pop("cancel_event", threading.Event()),
                          deadline=kwargs.pop("deadline", time.monotonic() + 5), **kwargs)


def test_default_gate_refuses_before_any_transport():
    with pytest.raises(broker.ProviderBrokerError, match="disabled"):
        broker.LpacProviderBroker(Settings(), [{"role": "user", "content": "test"}], None, None, False, None, lambda _: True)


def test_exact_parent_snapshot_single_use_and_trusted_result(monkeypatch):
    admissions = []
    lease, settings, messages = make_broker(monkeypatch, lambda data: admissions.append(data) is None)
    settings.model = "changed after binding"
    messages[0]["content"] = "changed after binding"
    frames, calls, deltas = [], [], []
    def transport(config, turns, tools, parameters, on_delta, cancel, **kwargs):
        calls.append((config, turns, tools, parameters, cancel, kwargs))
        assert config.model == "synthetic" and turns[0]["content"] == "synthetic request"
        assert parameters == {"max_tokens": 10} and kwargs["deadline"] > time.monotonic()
        on_delta("hello")
        return {"choices": [{"message": {"content": "hello"}}]}
    result = dispatch(lease, frame(lease), send_frame=frames.append, on_delta=deltas.append, trusted_transport=transport)
    assert result["choices"][0]["message"]["content"] == "hello"
    assert [json.loads(item)["type"] for item in frames] == ["delta", "result"]
    assert deltas == ["hello"] and len(calls) == len(admissions) == 1
    with pytest.raises(broker.ProviderBrokerError, match="unavailable"):
        dispatch(lease, frame(lease), trusted_transport=transport)
    assert len(calls) == 1


@pytest.mark.parametrize("bad", [b'{}\n', b'{"type":"provider_request","type":"provider_request"}\n',
                                b'x' * 513 + b'\n', b'{}\n{}\n'])
def test_invalid_frame_revokes_without_transport(monkeypatch, bad):
    lease, _, _ = make_broker(monkeypatch)
    calls = []
    with pytest.raises(broker.ProviderBrokerError):
        dispatch(lease, bad, trusted_transport=lambda *a, **k: calls.append(1))
    with pytest.raises(broker.ProviderBrokerError):
        dispatch(lease, frame(lease), trusted_transport=lambda *a, **k: calls.append(1))
    assert not calls


@pytest.mark.parametrize("extra", [{"model": "other"}, {"url": "https://invalid.example"}, {"credential": "synthetic"}])
def test_child_cannot_override_request(monkeypatch, extra):
    lease, _, _ = make_broker(monkeypatch)
    with pytest.raises(broker.ProviderBrokerError):
        dispatch(lease, frame(lease, **extra), trusted_transport=lambda *a, **k: pytest.fail("transport called"))


def test_wrong_worker_id_and_policy_cancellation_fail_closed(monkeypatch):
    first, _, _ = make_broker(monkeypatch)
    second, _, _ = make_broker(monkeypatch)
    with pytest.raises(broker.ProviderBrokerError):
        dispatch(first, frame(second), trusted_transport=lambda *a, **k: pytest.fail("transport called"))
    denied, _, _ = make_broker(monkeypatch, lambda _: False)
    with pytest.raises(broker.ProviderBrokerError, match="not authorised"):
        dispatch(denied, frame(denied), trusted_transport=lambda *a, **k: pytest.fail("transport called"))
    cancelled, _, _ = make_broker(monkeypatch)
    event = threading.Event(); event.set()
    with pytest.raises(broker.ProviderBrokerError, match="cancelled or expired"):
        dispatch(cancelled, frame(cancelled), cancel_event=event)
    expired, _, _ = make_broker(monkeypatch)
    with pytest.raises(broker.ProviderBrokerError, match="cancelled or expired"):
        dispatch(expired, frame(expired), deadline=time.monotonic() - 1)


def test_admission_cannot_mutate_bound_payload_and_failure_is_redacted(monkeypatch):
    def admit(value):
        value["settings"]["model"] = "mutated"
        return True
    lease, _, _ = make_broker(monkeypatch, admit, stream=False)
    def transport(settings, *_args, **_kwargs):
        assert settings.model == "synthetic"
        raise RuntimeError("synthetic private error")
    frames = []
    with pytest.raises(broker.ProviderBrokerError, match="not retried") as error:
        dispatch(lease, frame(lease), send_frame=frames.append, trusted_transport=transport)
    assert "private" not in str(error.value) and frames == []


def test_stream_limit_aborts_and_revocation_prevents_dispatch(monkeypatch):
    monkeypatch.setattr(broker, "_MAX_DELTAS", 3)
    lease, _, _ = make_broker(monkeypatch)
    def transport(_settings, _messages, _tools, _parameters, on_delta, *_args, **_kwargs):
        on_delta("four")
        pytest.fail("oversized delta accepted")
    with pytest.raises(broker.ProviderBrokerError, match="not retried"):
        dispatch(lease, frame(lease), trusted_transport=transport)
    other, _, _ = make_broker(monkeypatch)
    other.revoke()
    with pytest.raises(broker.ProviderBrokerError, match="unavailable"):
        dispatch(other, frame(other), trusted_transport=lambda *a, **k: pytest.fail("transport called"))


def test_default_dispatch_uses_existing_owned_transport(monkeypatch):
    from omnix import provider_process
    lease, _, _ = make_broker(monkeypatch, stream=False)
    calls, frames = [], []
    def owned(settings, messages, tools, parameters, on_delta, cancel, *, deadline, plan_account_id):
        calls.append((settings.provider, messages, on_delta, cancel, deadline, plan_account_id))
        return {"choices": []}
    monkeypatch.setattr(provider_process, "execute_provider", owned)
    assert dispatch(lease, frame(lease), send_frame=frames.append) == {"choices": []}
    assert len(calls) == 1 and calls[0][0] == "omniroute" and calls[0][2] is None
    assert json.loads(frames[0])["type"] == "result"


def test_gate_closure_after_binding_prevents_dispatch(monkeypatch):
    lease, _, _ = make_broker(monkeypatch)
    monkeypatch.setattr(broker, "_BROKERED_LPAC_PROVIDER_ENABLED", False)
    with pytest.raises(broker.ProviderBrokerError, match="unavailable"):
        dispatch(lease, frame(lease), trusted_transport=lambda *a, **k: pytest.fail("transport called"))


def test_cancellation_during_stream_aborts_without_final_frame(monkeypatch):
    lease, _, _ = make_broker(monkeypatch)
    event, frames = threading.Event(), []
    def transport(_settings, _messages, _tools, _parameters, on_delta, cancel, **_kwargs):
        on_delta("first")
        event.set()
        on_delta("second")
        pytest.fail("cancelled stream continued")
    with pytest.raises(RuntimeError, match="Task cancelled"):
        dispatch(lease, frame(lease), cancel_event=event, send_frame=frames.append, trusted_transport=transport)
    assert [json.loads(item)["type"] for item in frames] == ["delta"]


def test_revocation_during_admission_does_not_wait_or_dispatch(monkeypatch):
    entered, release, revoked = threading.Event(), threading.Event(), threading.Event()
    errors, calls = [], []

    def admit(_payload):
        entered.set()
        assert release.wait(3)
        return True

    lease, _, _ = make_broker(monkeypatch, admit)

    def run():
        try:
            dispatch(lease, frame(lease), trusted_transport=lambda *a, **k: calls.append(1))
        except Exception as error:
            errors.append(error)

    def revoke():
        lease.revoke()
        revoked.set()

    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    assert entered.wait(3)
    revoker = threading.Thread(target=revoke, daemon=True)
    revoker.start()
    try:
        assert revoked.wait(2), "revocation blocked behind admission"
    finally:
        release.set()
        worker.join(3)
        revoker.join(3)
    assert not worker.is_alive() and not calls
    assert len(errors) == 1 and str(errors[0]) == "Task cancelled"


def test_revocation_reaches_owned_transport_and_suppresses_late_result(monkeypatch):
    lease, _, _ = make_broker(monkeypatch)
    frames = []

    def transport(_settings, _messages, _tools, _parameters, on_delta, cancel, **_kwargs):
        assert not cancel.is_set()
        lease.revoke()
        assert cancel.is_set()
        return {"choices": []}

    with pytest.raises(RuntimeError, match="Task cancelled"):
        dispatch(lease, frame(lease), send_frame=frames.append, trusted_transport=transport)
    assert frames == []


def test_gate_closing_during_admission_prevents_transport(monkeypatch):
    def admit(_payload):
        monkeypatch.setattr(broker, "_BROKERED_LPAC_PROVIDER_ENABLED", False)
        return True

    lease, _, _ = make_broker(monkeypatch, admit)
    with pytest.raises(RuntimeError, match="Task cancelled"):
        dispatch(lease, frame(lease), trusted_transport=lambda *a, **k: pytest.fail("transport called"))
