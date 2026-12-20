"""Synthetic validation of the hosted-only narrow worker probe."""
from types import SimpleNamespace

import pytest

import omnix_isolated_entry
from scripts import run_lpac_minimal_worker_probe as probe


def test_entry_rejects_all_other_routes():
    for arguments in ([], ["--provider-worker"], ["--desktop"], ["--guardian-secret-worker", "extra"]):
        assert omnix_isolated_entry.main(arguments) == 2


def test_archive_requires_both_workers_and_no_network_provider_or_multiprocessing_hook(tmp_path):
    class Reader:
        toc = {"PYZ.pyz": (0, 1, 1, 0, "z")}
        modules = dict.fromkeys(probe._REQUIRED)
        def __init__(self, _path): pass
        def open_embedded_archive(self, _name): return SimpleNamespace(toc=self.modules)

    probe.verify_archive(tmp_path / "fixture.exe", Reader)
    Reader.modules = Reader.modules | {"omnix.providers": None}
    with pytest.raises(ValueError, match="module graph"):
        probe.verify_archive(tmp_path / "fixture.exe", Reader)
    Reader.modules = {}
    with pytest.raises(ValueError, match="module graph"):
        probe.verify_archive(tmp_path / "fixture.exe", Reader)
    Reader.toc = Reader.toc | {"pyi_rth_multiprocessing": (0, 1, 1, 0, "s")}
    with pytest.raises(ValueError, match="multiprocessing"):
        probe.verify_archive(tmp_path / "fixture.exe", Reader)


def test_broker_request_requires_a_real_handle(monkeypatch):
    monkeypatch.setattr(probe.os, "getpid", lambda: 123)
    with pytest.raises(ValueError):
        probe._broker_request(0, 456, False)
    valid = probe.json.loads(probe._broker_request(7, 456, False))
    forged = probe.json.loads(probe._broker_request(7, 456, True))
    assert valid["parent_pid"] == 123 and valid["parent_watch_handle"] == 7
    assert forged["parent_created"] == valid["parent_created"] + 1


def test_hosted_probe_is_off_by_default(monkeypatch, capsys):
    monkeypatch.delenv("OMNIX_LPAC_MINIMAL_WORKER", raising=False)
    assert probe.main() == 1
    assert "hosted opt-in required" in capsys.readouterr().out


def test_response_and_exit_diagnostics_are_fixed_categories():
    assert probe.response_category(b"", {}) == "empty"
    assert probe.response_category(b"x" * 4097, {}) == "oversize"
    assert probe.response_category(b"private invalid text", {}) == "invalid_json"
    assert probe.response_category(b'{"private":"value"}', {}) == "other_json"
    assert probe.response_category(b"{}", {}) == "expected"
    assert probe.response_category(b'{"ok":false,"ok":true}', {"ok": True}) == "invalid_json"
    assert probe.response_category(b'{"nested":{"a":1,"a":2}}', {"nested": {"a": 2}}) == "invalid_json"
    assert probe.response_category(b'{"version":true}', {"version": 1}) == "other_json"
    assert probe.response_category(b'{"version":1.0}', {"version": 1}) == "other_json"
    assert probe.response_category(b'{"version":NaN}', {"version": 1}) == "invalid_json"
    assert probe.exit_category(-1073741515) == "dependency_missing"
    assert probe.exit_category(1) == "application_error"
    assert probe.exit_category(1234567) == "other_exit"
