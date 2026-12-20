from dataclasses import replace
import json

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
            return {"choices": [{"message": {"content": json.dumps({"criteria": ["Inspect inputs", "Verify findings"]})}}],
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
            return {"choices": [{"message": {"content": '{"criteria":["Inspect","Verify"]}',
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
