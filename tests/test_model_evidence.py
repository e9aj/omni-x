from omnix.model_evidence import model_probe_evidence


def test_probe_view_omits_sensitive_and_unrecognised_fields():
    row = {"tested": 1, "available": 1, "tool_verified": 1, "tool_probe_verified": 1, "successes": 4,
           "timeouts": 1, "auth_failures": 0, "rate_limits": 2, "provider_errors": 0,
           "p95_latency_ms": 123.5, "updated": 1000, "last_error": "private diagnostic",
           "latency_samples": "private samples", "upstream": "private upstream"}
    assert model_probe_evidence(row) == {"available": True, "tool_verified": True,
                                         "successes": 4, "failures": 3,
                                         "p95_latency_ms": 123.5, "updated": 1000}


def test_missing_and_invalid_probe_data_are_not_presented_as_measured():
    assert model_probe_evidence(None) is None
    assert model_probe_evidence({"tested": 0}) is None
    result = model_probe_evidence({"tested": 1, "p95_latency_ms": float("nan"), "successes": -1})
    assert result["successes"] is None
    assert result["failures"] is None
    assert result["p95_latency_ms"] is None


def test_desktop_model_list_returns_only_safe_saved_probe_fields(monkeypatch, tmp_path):
    import json
    import threading
    import urllib.request
    from omnix.config import Settings, save_settings
    from omnix.desktop_server import DesktopServer, Handler
    from omnix.discovery import Discovery
    from omnix.store import Store

    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "synthetic-test-token")
    from omnix.model_probe_scope import gateway_probe_scope
    settings = Settings(provider="omniroute", mode="FREE", model="fixture-free")
    save_settings(settings)
    store = Store()
    store.record_model_probe({"model": "fixture-free", "available": True, "tool_verified": True,
                              "gateway_scope": gateway_probe_scope(settings), "free": True,
                              "tool_probe_scope": gateway_probe_scope(settings),
                              "successes": 1, "latency_ms": 42, "last_error": "private diagnostic"})
    store.db.close()
    model = {"id": "fixture-free", "free": True}
    monkeypatch.setattr("omnix.discovery.discover_omniroute", lambda _: Discovery(
        "http://127.0.0.1:20128/v1", True, False, [model], [model]))
    monkeypatch.setattr("omnix.providers.ModelClient.complete", lambda *_: (_ for _ in ()).throw(AssertionError("unexpected inference")))
    server = DesktopServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        request = urllib.request.Request(f"http://127.0.0.1:{server.server_port}/v1/models",
                                         headers={"Authorization": "Bearer synthetic-test-token", "Origin": "tauri://localhost"})
        with urllib.request.urlopen(request, timeout=5) as response:
            payload = json.loads(response.read())
        evidence = payload["models"][0]["local_probe"]
        assert evidence["available"] and evidence["tool_verified"]
        assert evidence["successes"] == 1 and evidence["p95_latency_ms"] == 42
        assert "private diagnostic" not in json.dumps(payload)
    finally:
        server.shutdown()
        thread.join(timeout=2)
        server.server_close()
