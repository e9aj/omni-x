from dataclasses import replace
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading

import pytest

from omnix.config import Settings
from omnix.goal_model_outline import _criteria, generate_outline, preview_outline
from omnix.routing import Route
from omnix.store import Store


@pytest.fixture
def settings():
    return Settings(provider="omniroute", model="free-model", mode="FREE", allow_paid=False,
                    free_models=["free-model"])


@pytest.mark.parametrize("change", [{"mode": "SMART"}, {"allow_paid": True}, {"provider": "nvidia"},
                                    {"free_models": []}, {"base_url": "https://user:secret@example.test"}])
def test_preview_requires_strict_free_bound_gateway(settings, change):
    with pytest.raises(ValueError):
        preview_outline(replace(settings, **change), "Review the local report")


@pytest.mark.parametrize("content", ['{"criteria":["same","same"]}', '{"criteria":[],"criteria":[]}',
                                     '```json\n{}\n```', '{"criteria":["one\\ntwo","three"]}',
                                     '{"criteria":["password=abc","review"]}'])
def test_rejects_invalid_model_output(content):
    with pytest.raises(ValueError):
        _criteria({"choices": [{"message": {"content": content}}]})


def test_confirmed_outline_is_one_shot_tool_free_and_audited(settings, tmp_path, monkeypatch):
    store = Store(tmp_path / "outline.sqlite")
    calls = []
    class Router:
        def __init__(self, selected):
            assert selected.mode == "FREE" and selected.allow_paid is False
            assert selected.retry_limit == 0 and selected.tool_policy == "deny"
        def complete(self, messages, **kwargs):
            calls.append(messages)
            assert self.routes == [Route("omniroute", "free-model")]
            assert kwargs["parameters"] == {"max_tokens": 512}
            return {"model": "free-model", "choices": [{"message": {"content": json.dumps({"criteria": ["Inspect inputs", "Verify findings"]})}}],
                    "usage": {"prompt_tokens": 20, "completion_tokens": 12}}, self.routes[0]
    monkeypatch.setattr("omnix.goal_model_outline.Router", Router)
    try:
        review = preview_outline(settings, "Review the local report")
        assert not calls
        result = generate_outline(settings, store, review["objective"], review["review_token"], True)
        assert result["acceptance_criteria"] == ["Inspect inputs", "Verify findings"]
        assert result["usage"] == {"input_tokens": 20, "output_tokens": 12}
        with pytest.raises(ValueError, match="expired or changed"):
            generate_outline(settings, store, review["objective"], review["review_token"], True)
        assert len(calls) == 1
        assert store.db.execute("SELECT count(*) FROM usage").fetchone()[0] == 1
        details = " ".join(row[0] for row in store.db.execute("SELECT detail FROM events"))
        assert "Review the local report" not in details
        assert store.db.execute("SELECT count(*) FROM goals").fetchone()[0] == 0
    finally:
        store.db.close()


def test_changed_objective_or_gateway_consumes_review_without_request(settings, tmp_path, monkeypatch):
    store = Store(tmp_path / "outline.sqlite")
    monkeypatch.setattr("omnix.goal_model_outline.Router", lambda *_: pytest.fail("provider accessed"))
    try:
        review = preview_outline(settings, "Review the local report")
        with pytest.raises(ValueError, match="expired or changed"):
            generate_outline(replace(settings, base_url="http://127.0.0.1:9999/v1"), store,
                             review["objective"], review["review_token"], True)
        with pytest.raises(ValueError, match="expired or changed"):
            generate_outline(settings, store, "Review another report", review["review_token"], True)
    finally:
        store.db.close()


def test_unreported_usage_and_tool_response_never_become_a_draft(settings, tmp_path, monkeypatch):
    store = Store(tmp_path / "outline.sqlite")
    class Router:
        def __init__(self, selected):
            pass
        def complete(self, messages, **kwargs):
            return {"model": "free-model", "choices": [{"message": {"content": '{"criteria":["Inspect","Verify"]}',
                                             "tool_calls": [{"id": "unexpected"}]}}]}, Route("omniroute", "free-model")
    monkeypatch.setattr("omnix.goal_model_outline.Router", Router)
    try:
        review = preview_outline(settings, "Review the local report")
        with pytest.raises(ValueError, match="bounded outline request failed"):
            generate_outline(settings, store, review["objective"], review["review_token"], True)
        kinds = {row[0] for row in store.db.execute("SELECT kind FROM events")}
        assert {"provider_usage_unavailable", "goal_outline_failed"} <= kinds
        assert "goal_outline_drafted" not in kinds
        assert store.db.execute("SELECT count(*) FROM goals").fetchone()[0] == 0
    finally:
        store.db.close()


def test_changed_response_model_preserves_usage_but_rejects_draft(settings, tmp_path, monkeypatch):
    store = Store(tmp_path / "outline.sqlite")
    class Router:
        def __init__(self, selected):
            pass
        def complete(self, messages, **kwargs):
            return {"choices": [{"message": {"content": '{"criteria":["Inspect","Verify"]}'}}],
                    "usage": {"prompt_tokens": 7, "completion_tokens": 3}}, Route("omniroute", "different-model")
    monkeypatch.setattr("omnix.goal_model_outline.Router", Router)
    try:
        review = preview_outline(settings, "Review the local report")
        with pytest.raises(ValueError, match="bounded outline request failed"):
            generate_outline(settings, store, review["objective"], review["review_token"], True)
        assert tuple(store.db.execute("SELECT model,input_tokens,output_tokens FROM usage").fetchone()) == ("unverified-model", 7, 3)
    finally:
        store.db.close()


def test_missing_response_identity_cannot_be_inferred_from_requested_route(settings, tmp_path, monkeypatch):
    store = Store(tmp_path / "outline.sqlite")
    class Router:
        def __init__(self, selected):
            pass
        def complete(self, messages, **kwargs):
            return {"choices": [{"message": {"content": '{"criteria":["Inspect","Verify"]}'}}]}, Route("omniroute", "free-model")
    monkeypatch.setattr("omnix.goal_model_outline.Router", Router)
    try:
        review = preview_outline(settings, "Review the local report")
        with pytest.raises(ValueError, match="bounded outline request failed"):
            generate_outline(settings, store, review["objective"], review["review_token"], True)
    finally:
        store.db.close()


def test_provider_failure_marks_usage_unknown_and_cannot_be_replayed(settings, tmp_path, monkeypatch):
    from omnix.providers import ProviderError
    store = Store(tmp_path / "outline.sqlite")
    calls = []
    class Router:
        def __init__(self, selected):
            pass
        def complete(self, messages, **kwargs):
            calls.append(1)
            raise ProviderError("Synthetic timeout")
    monkeypatch.setattr("omnix.goal_model_outline.Router", Router)
    try:
        review = preview_outline(settings, "Review the local report")
        with pytest.raises(ValueError, match="bounded outline request failed"):
            generate_outline(settings, store, review["objective"], review["review_token"], True)
        with pytest.raises(ValueError, match="expired or changed"):
            generate_outline(settings, store, review["objective"], review["review_token"], True)
        assert calls == [1]
        kinds = {row[0] for row in store.db.execute("SELECT kind FROM events")}
        assert {"provider_usage_unavailable", "goal_outline_failed"} <= kinds
    finally:
        store.db.close()


@contextmanager
def local_gateway(free):
    requests = []
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass
        def reply(self, payload):
            data = json.dumps(payload).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        def do_GET(self):
            requests.append(("GET", self.path, None))
            self.reply({"data": [{"id": "free-model", "pricing": {"prompt": "0", "completion": "0" if free else "1"}}]})
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append(("POST", self.path, body))
            self.reply({"model": "free-model", "choices": [{"message": {
                "content": '{"criteria":["Inspect inputs","Verify findings"]}'}}],
                "usage": {"prompt_tokens": 14, "completion_tokens": 9}})
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}/v1", requests
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


@pytest.mark.parametrize("free", [True, False])
def test_real_router_checks_local_catalogue_before_one_tool_free_request(settings, tmp_path, monkeypatch, free):
    monkeypatch.setattr("omnix.discovery.get_secret", lambda *_: None)
    monkeypatch.setattr("omnix.providers.get_secret", lambda *_: None)
    monkeypatch.setattr("omnix.provider_process.get_secret", lambda *_: None)
    monkeypatch.delenv("OMNIROUTE_API_KEY", raising=False)
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "localappdata"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    store = Store(tmp_path / "outline.sqlite")
    try:
        with local_gateway(free) as (url, requests):
            selected = replace(settings, base_url=url)
            review = preview_outline(selected, "Review the local report")
            assert not requests
            if free:
                draft = generate_outline(selected, store, review["objective"], review["review_token"], True)
                assert draft["usage"] == {"input_tokens": 14, "output_tokens": 9}
                posts = [row for row in requests if row[0] == "POST"]
                assert len(posts) == 1 and posts[0][1] == "/v1/chat/completions"
                body = posts[0][2]
                assert body["model"] == "free-model" and body["max_tokens"] == 512
                assert "tools" not in body and "tool_choice" not in body
                assert requests[0][0] == "GET"
            else:
                with pytest.raises(ValueError, match="bounded outline request failed"):
                    generate_outline(selected, store, review["objective"], review["review_token"], True)
                assert requests and all(row[0] == "GET" for row in requests)
    finally:
        store.db.close()
