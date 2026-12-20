import pytest

from omnix.config import Settings
from omnix.discovery import Discovery
from omnix.model_probe import ModelProbe
from omnix.providers import ProviderError
from omnix.routing import Router
from omnix.store import Store


def test_unverified_and_failed_tool_probes_block_gateway_before_dispatch(monkeypatch, tmp_path):
    store = Store(tmp_path / "probe.sqlite")
    settings = Settings(provider="omniroute", model="free", mode="FREE", free_models=["free"])
    model = {"id": "free", "capabilities": {"tool_calling": True}}
    monkeypatch.setattr("omnix.model_probe.discover_omniroute", lambda _: Discovery("fixture", True, False, [model], [model]))
    replies = iter([
        {"tool_calls": [{"function": {"name": "list_directory", "arguments": '{"path":"."}'}}]},
        {"content": "unexpected"},
        {"content": "OMNIX_PROBE_OK"},
        {"tool_calls": [{"function": {"name": "list_directory", "arguments": '{"path":"."}'}}]},
    ])

    class Client:
        def __init__(self, _settings):
            pass

        def complete(self, *_args):
            return {"choices": [{"message": next(replies)}]}

    monkeypatch.setattr("omnix.model_probe.ModelClient", Client)
    monkeypatch.setattr("omnix.routing.ModelClient", lambda *_: pytest.fail("provider accessed"))
    monkeypatch.setattr("omnix.routing.get_secret", lambda *_: pytest.fail("credential accessed"))
    probe = ModelProbe(settings, store)
    probe.discover()
    try:
        def blocked():
            router = Router(settings, model_health_lookup=store.model_health)
            with pytest.raises(ProviderError, match="tool calling is not verified"):
                router.complete([], requires_tools=True)

        blocked()
        assert probe.probe(model, tool=True)["tool_verified"]
        assert store.model_health("free")["free"]["tool_verified"] == 1
        assert store.model_health("free")["free"]["tool_probe_verified"] == 1
        assert not probe.probe(model, tool=True)["tool_verified"]
        assert store.model_health("free")["free"]["tool_verified"] == 0
        assert store.model_health("free")["free"]["tool_probe_verified"] == 0
        store.record_model_tool_result("free", True)
        assert store.model_health("free")["free"]["tool_verified"] == 0
        probe.probe(model)
        blocked()
        assert probe.probe(model, tool=True)["tool_verified"]
        assert store.model_health("free")["free"]["tool_verified"] == 1
    finally:
        store.db.close()


def test_legacy_probe_flag_is_preserved_but_cannot_authorise_and_is_backed_up(tmp_path):
    import sqlite3

    path = tmp_path / "legacy.sqlite"
    store = Store(path)
    store.record_model_probe({"model": "free", "available": True, "tool_verified": True})
    store.db.execute("ALTER TABLE model_health DROP COLUMN tool_probe_verified")
    store.db.commit()
    store.db.close()
    reopened = Store(path)
    try:
        row = reopened.model_health("free")["free"]
        assert row["tool_verified"] == 1 and row["tool_probe_verified"] == 0
        from omnix.model_tool_routes import tool_probe_state
        from omnix.routing import Route
        assert tool_probe_state(Route("omniroute", "free"), {"free": row}) == "probe_rejected"
        backups = list(tmp_path.glob("legacy.sqlite.pre-request-budget-*.bak"))
        assert len(backups) == 1
        with sqlite3.connect(backups[0]) as backup:
            assert backup.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            assert "tool_probe_verified" not in {col[1] for col in backup.execute("PRAGMA table_info(model_health)")}
    finally:
        reopened.db.close()


def test_general_chat_remains_text_only_until_tool_probe_succeeds(monkeypatch, tmp_path):
    from omnix.runtime import AgentRuntime

    store = Store(tmp_path / "chat.sqlite")
    settings = Settings(provider="omniroute", model="free", mode="FREE", free_models=["free"])
    sent = []
    monkeypatch.setattr("omnix.routing.verified_zero_price_route", lambda *_: True)
    def provider(_settings, _messages, tools, *_args, **_kwargs):
        sent.append(tools)
        return {"choices": [{"message": {"content": "Text response"}}], "usage": {}}
    monkeypatch.setattr("omnix.routing.execute_provider", provider)
    try:
        runtime = AgentRuntime(settings, store, tmp_path)
        answer, _ = runtime.run("Synthetic question")
        assert answer == "Text response" and sent == [[]]
        from omnix.model_probe_scope import gateway_probe_scope
        store.record_model_probe({"model": "free", "available": True, "tool_verified": True,
                                  "gateway_scope": gateway_probe_scope(settings), "free": True,
                                  "tool_probe_scope": gateway_probe_scope(settings)})
        assert AgentRuntime(settings, store, tmp_path).tools.schemas()
    finally:
        store.db.close()
