import json
import threading

import pytest

from omnix import chatgpt_plan as plan


def _event(event_type, **values):
    return b"data: " + json.dumps({"type": event_type, **values}).encode() + b"\n\n"


def _install_transport(monkeypatch, chunks, *, status=200, raw=b""):
    calls = []

    class FakePinnedHTTP:
        def __init__(self, endpoint, hosts, timeout):
            calls.append((endpoint, hosts, timeout))

        def request(self, method, **kwargs):
            calls.append((method, kwargs))
            return status, raw

        def stream(self, method, body, headers, *, on_chunk, cancel_event, max_bytes):
            payload = json.loads(body)
            calls.append((method, payload, headers, max_bytes))
            for chunk in chunks:
                on_chunk(chunk)
            return status, raw

    monkeypatch.setattr(plan, "PinnedHTTP", FakePinnedHTTP)
    monkeypatch.setattr(plan, "_token", lambda: ("synthetic-access", "oaiapp_synthetic"))
    monkeypatch.setattr(plan, "list_models", lambda: [{"id": "fixture-model"}])
    return calls


def test_model_catalog_filters_account_visible_models(monkeypatch):
    class FakePinnedHTTP:
        def __init__(self, *_args, **_kwargs):
            pass

        def request(self, method, *, headers, max_bytes):
            assert method == "GET" and headers["Authorization"] == "Bearer synthetic"
            assert max_bytes == plan.MAX_CATALOG
            return 200, json.dumps({"models": [
                {"slug": "visible", "display_name": "Visible model", "visibility": "list"},
                {"slug": "hidden", "display_name": "Hidden model", "visibility": "private"},
                {"slug": "bad", "display_name": None, "visibility": "list"},
            ]}).encode()

    monkeypatch.setattr(plan, "PinnedHTTP", FakePinnedHTTP)
    monkeypatch.setattr(plan, "_token", lambda: ("synthetic", "oaiapp_synthetic"))
    rows = plan.list_models()
    assert [row["id"] for row in rows] == ["visible"]
    assert rows[0]["billing_source"] == "chatgpt-plan"
    assert rows[0]["free"] is False


def test_responses_api_streaming_is_account_scoped_and_no_storage(monkeypatch):
    calls = _install_transport(monkeypatch, [
        _event("response.output_text.delta", delta="Hello"),
        _event("response.completed", response={"usage": {"input_tokens": 7, "output_tokens": 3}}),
    ])
    deltas = []
    result = plan.stream("fixture-model", [{"role": "user", "content": "synthetic"}],
                         on_delta=deltas.append)
    assert deltas == ["Hello"]
    assert result["choices"][0]["message"]["content"] == "Hello"
    assert result["usage"] == {"prompt_tokens": 7, "completion_tokens": 3}
    _method, payload, headers, _limit = calls[-1]
    assert payload["store"] is False and payload["stream"] is True
    assert headers["Authorization"] == "Bearer synthetic-access"
    assert "synthetic-access" not in json.dumps(result)


def test_chatgpt_request_uses_one_pinned_account_for_model_check_and_token(monkeypatch):
    _install_transport(monkeypatch, [_event("response.completed", response={"usage": {}})])
    seen = []

    def models(account_id):
        seen.append(("models", account_id))
        return [{"id": "fixture-model"}]

    def token(account_id):
        seen.append(("token", account_id))
        return "synthetic-access", account_id

    monkeypatch.setattr(plan, "list_models", models)
    monkeypatch.setattr(plan, "_token", token)
    plan.stream("fixture-model", [{"role": "user", "content": "synthetic"}], account_id="oaiapp_fixture")
    assert seen == [("models", "oaiapp_fixture"), ("token", "oaiapp_fixture")]


def test_responses_stream_maps_function_call_and_tool_output(monkeypatch):
    calls = _install_transport(monkeypatch, [
        _event("response.output_item.added", output_index=0,
               item={"type": "function_call", "call_id": "call-1", "name": "lookup"}),
        _event("response.function_call_arguments.delta", output_index=0, delta="{\"q\":1}"),
        _event("response.output_item.done", output_index=0,
               item={"type": "function_call", "call_id": "call-1", "name": "lookup", "arguments": "{\"q\":1}"}),
        _event("response.completed", response={"usage": {}}),
    ])
    result = plan.stream("fixture-model", [{"role": "user", "content": "go"}],
                         tools=[{"type": "function", "function": {"name": "lookup", "parameters": {"type": "object"}}}])
    call = result["choices"][0]["message"]["tool_calls"][0]
    assert call["id"] == "call-1" and call["function"]["name"] == "lookup"
    _method, payload, _headers, _limit = calls[-1]
    assert payload["tools"][0]["name"] == "lookup"
    # Prior tool outputs are translated using the public Responses API shape.
    assert plan._responses_input([{"role": "tool", "tool_call_id": "call-1", "content": "done"}]) == [
        {"type": "function_call_output", "call_id": "call-1", "output": "done"}
    ]


def test_stream_requires_completed_event_and_rejects_hidden_model(monkeypatch):
    _install_transport(monkeypatch, [_event("response.output_text.delta", delta="partial")])
    with pytest.raises(plan.ChatGPTPlanError, match="before response.completed"):
        plan.stream("fixture-model", [{"role": "user", "content": "go"}])
    monkeypatch.setattr(plan, "list_models", lambda: [{"id": "another-model"}])
    with pytest.raises(plan.ChatGPTPlanError, match="not available"):
        plan.stream("fixture-model", [{"role": "user", "content": "go"}])


def test_stream_cancellation_and_subscription_errors_do_not_fallback(monkeypatch):
    cancel = threading.Event()

    class CancelTransport:
        def __init__(self, *_args, **_kwargs):
            pass

        def stream(self, _method, _body, _headers, *, on_chunk, cancel_event, max_bytes):
            on_chunk(_event("response.output_text.delta", delta="partial"))
            cancel_event.set()
            raise plan.PinnedTransportError("cancelled")

    monkeypatch.setattr(plan, "PinnedHTTP", CancelTransport)
    monkeypatch.setattr(plan, "_token", lambda: ("synthetic", "oaiapp_synthetic"))
    monkeypatch.setattr(plan, "list_models", lambda: [{"id": "fixture-model"}])
    with pytest.raises(RuntimeError, match="Task cancelled"):
        plan.stream("fixture-model", [{"role": "user", "content": "go"}], cancel_event=cancel)

    assert "limit was reached" in plan._safe_error({"error": {"code": "subscription_sharing_usage_limit_exceeded"}})
    assert "No API billing fallback" in plan._safe_error({"error": {"code": "unknown"}}, 429)


@pytest.mark.parametrize(("status", "expected"), [
    (401, "did not accept this account grant"),
    (403, "account, route, model or policy may not permit it"),
    (429, "app-specific usage limit"),
    (503, "temporarily unavailable"),
])
def test_admission_errors_explain_status_without_echoing_remote_detail(status, expected):
    message = plan._safe_error({"detail": "synthetic private request content", "error": {"code": "safe_code"}}, status)
    assert expected in message
    assert "Provider code: safe_code" in message
    assert "No API billing fallback was attempted" in message
    assert "synthetic private request content" not in message


def test_temporary_account_lookup_failure_does_not_clear_credentials():
    message = plan._safe_error({"error": {"code": "subscription_sharing_user_unavailable"}}, 503)
    assert "account or workspace" in message
    assert "Retry later" in message
    assert "no other billing route was tried" in message
