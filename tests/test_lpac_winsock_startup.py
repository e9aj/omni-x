"""Synthetic controls for the hosted-only Winsock initialisation comparison."""
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts import check_packaged_lpac_immutable as check


@pytest.mark.parametrize(("code", "label"), [
    (0, "success"), (10013, "access_denied"), (10091, "network_not_ready"),
    (10106, "provider_initialisation_failed"), (19999, "cleanup_failed"), (12345, "other_failure"),
])
def test_startup_categories_never_return_unknown_codes(code, label):
    assert check.winsock_category(code) == label


def test_startup_control_is_hosted_only(monkeypatch):
    monkeypatch.setattr(check, "os", SimpleNamespace(name="nt", environ={}))
    with pytest.raises(check.ImmutableRuntimeError):
        check.check_winsock_startup(Path("unused"))


def test_startup_requires_host_positive_controls_and_uses_fixed_arguments(monkeypatch, capsys):
    environment = {"GITHUB_ACTIONS": "true", "RUNNER_ENVIRONMENT": "github-hosted",
                   "OMNIX_LPAC_NO_DLL_MANIFEST": "1", "OMNIX_LPAC_IMMUTABLE_DIAGNOSTIC": "1"}
    monkeypatch.setattr(check, "os", SimpleNamespace(name="nt", environ=environment))
    calls = []

    def host(args, **_kwargs):
        calls.append(tuple(args[1:]))
        return SimpleNamespace(returncode=0, stdout=b"", stderr=b"")

    class Worker:
        def __init__(self, _executable, args, **kwargs):
            assert kwargs == {"stage_bundle": True, "immutable_runtime": True}
            calls.append(args)

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def wait(self, deadline):
            assert deadline == 15_000
            return 10106

    monkeypatch.setattr(check.subprocess, "run", host)
    monkeypatch.setattr(check, "LpacWorker", Worker)
    check.check_winsock_startup(Path("synthetic.exe"))
    assert calls == [("runtime-winsock-startup", "v11")] * 2 + [("runtime-winsock-startup", "v22")] * 2
    output = capsys.readouterr().out
    assert output.count("lpac=provider_initialisation_failed") == 2
    monkeypatch.setattr(check.subprocess, "run", lambda *_a, **_kw: SimpleNamespace(returncode=1, stdout=b"", stderr=b""))
    with pytest.raises(check.ImmutableRuntimeError, match="host_control"):
        check.check_winsock_startup(Path("synthetic.exe"))


def test_native_startup_only_never_opens_a_socket():
    root = Path(__file__).resolve().parents[1]
    source = (root / "scripts/windows_isolation_fixture.rs").read_text(encoding="utf-8")
    function = source.split("fn winsock_startup_only(", 1)[1].split("fn local_loopback(", 1)[0]
    assert "WSAStartup(" in function and "WSACleanup()" in function
    assert "socket(" not in function and "connect(" not in function
    assert '"runtime-winsock-startup" if args[2] == "v11"' in source
    assert '"runtime-winsock-startup" if args[2] == "v22"' in source
