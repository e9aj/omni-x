import ctypes as c
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts import check_lpac_credential_manager as diagnostic


NONCE = "1" * 32


@pytest.mark.parametrize("nonce", ["", "a" * 31, "A" * 32, "../" + "1" * 29, None])
def test_only_exact_random_marker_names_are_accepted(nonce):
    with pytest.raises(ValueError):
        diagnostic.marker_target(nonce)


def test_marker_is_unique_and_contains_no_secret():
    assert diagnostic.marker_target(NONCE).endswith(NONCE)
    assert diagnostic.marker_bytes(NONCE) != diagnostic.marker_bytes("2" * 32)


def test_hosted_gate_rejects_non_hosted_execution(monkeypatch, tmp_path):
    monkeypatch.setattr(diagnostic.os, "name", "posix")
    with pytest.raises(RuntimeError):
        diagnostic.hosted_bundle(tmp_path)


class FakeStore:
    def __init__(self, *, reads=("owned", "owned"), cleanup_error=False):
        self.reads = iter(reads)
        self.events = []
        self.cleanup_error = cleanup_error

    def create(self, nonce):
        self.events.append(("create", nonce))

    def read(self, nonce, *, verify_marker=False):
        assert verify_marker
        self.events.append(("read", nonce))
        return next(self.reads)

    def remove(self, nonce):
        self.events.append(("remove", nonce))
        if self.cleanup_error:
            raise RuntimeError("cleanup failed")


@pytest.mark.parametrize(("reads", "child_code", "expected"), [
    (("owned", "owned"), 0, True),
    (("owned", "different"), 0, False),
    (("owned", "owned"), 1, False),
    (("different",), 0, False),
])
def test_host_control_and_cleanup_are_required(monkeypatch, tmp_path, reads, child_code, expected):
    store = FakeStore(reads=reads)
    monkeypatch.setattr(diagnostic, "hosted_bundle", lambda bundle: bundle)
    monkeypatch.setattr(diagnostic, "CredentialStore", lambda: store)
    monkeypatch.setattr(diagnostic.uuid, "uuid4", lambda: SimpleNamespace(hex=NONCE))
    calls = []

    def run(args, **kwargs):
        calls.append((args, kwargs))
        assert kwargs["stdout"] == diagnostic.subprocess.DEVNULL
        assert kwargs["stderr"] == diagnostic.subprocess.DEVNULL
        assert kwargs["timeout"] == 120
        assert kwargs["env"]["OMNIX_LPAC_IMMUTABLE_DIAGNOSTIC"] == "1"
        return SimpleNamespace(returncode=child_code)

    monkeypatch.setattr(diagnostic.subprocess, "run", run)
    if reads == ("different",):
        with pytest.raises(RuntimeError, match="host control"):
            diagnostic.check_credential_manager_candidate(tmp_path)
        assert not calls
    else:
        assert diagnostic.check_credential_manager_candidate(tmp_path) is expected
        assert len(calls) == 1
    assert store.events[0] == ("create", NONCE)
    assert store.events[-1] == ("remove", NONCE)


def test_timeout_and_cleanup_failure_are_not_success(monkeypatch, tmp_path):
    store = FakeStore(reads=("owned",), cleanup_error=True)
    monkeypatch.setattr(diagnostic, "hosted_bundle", lambda bundle: bundle)
    monkeypatch.setattr(diagnostic, "CredentialStore", lambda: store)
    monkeypatch.setattr(diagnostic.uuid, "uuid4", lambda: SimpleNamespace(hex=NONCE))

    def timeout(*_args, **_kwargs):
        raise diagnostic.subprocess.TimeoutExpired("synthetic", 120)

    monkeypatch.setattr(diagnostic.subprocess, "run", timeout)
    with pytest.raises(RuntimeError, match="cleanup failed"):
        diagnostic.check_credential_manager_candidate(tmp_path)
    assert store.events[-1] == ("remove", NONCE)


def test_existing_or_unavailable_target_is_never_written():
    store = diagnostic.CredentialStore.__new__(diagnostic.CredentialStore)
    store.read = lambda _nonce: "visible"
    with pytest.raises(RuntimeError, match="target unavailable"):
        store.create(NONCE)


def test_changed_marker_is_never_deleted():
    store = diagnostic.CredentialStore.__new__(diagnostic.CredentialStore)
    store.read = lambda _nonce, **_kwargs: "different"
    with pytest.raises(RuntimeError, match="ownership unavailable"):
        store.remove(NONCE)


def test_read_frees_native_allocation_and_checks_exact_marker():
    class Credential(c.Structure):
        _fields_ = [("Type", c.c_uint32), ("TargetName", c.c_wchar_p), ("Persist", c.c_uint32),
                    ("CredentialBlobSize", c.c_uint32), ("CredentialBlob", c.POINTER(c.c_ubyte))]

    marker = diagnostic.marker_bytes(NONCE)
    blob = (c.c_ubyte * len(marker)).from_buffer_copy(marker)
    value = Credential(1, diagnostic.marker_target(NONCE), 1, len(marker), blob)
    freed = []

    def read(_target, _kind, _flags, output):
        c.cast(output, c.POINTER(c.POINTER(Credential)))[0] = c.pointer(value)
        return True

    store = diagnostic.CredentialStore.__new__(diagnostic.CredentialStore)
    store.credential = Credential
    store.adv = SimpleNamespace(CredReadW=read, CredFree=lambda ptr: freed.append(True))
    assert store.read(NONCE, verify_marker=True) == "owned"
    value.TargetName = diagnostic.marker_target("2" * 32)
    assert store.read(NONCE, verify_marker=True) == "different"
    value.TargetName = diagnostic.marker_target(NONCE)
    value.Persist = 2
    assert store.read(NONCE, verify_marker=True) == "different"
    assert store.read(NONCE) == "visible"
    assert len(freed) == 4


@pytest.mark.parametrize(("code", "expected"), [(1168, "not_found"), (5, "denied"), (1312, "unavailable")])
def test_read_error_classification_is_closed(monkeypatch, code, expected):
    store = diagnostic.CredentialStore.__new__(diagnostic.CredentialStore)
    store.credential = c.c_byte
    store.adv = SimpleNamespace(CredReadW=lambda *_args: False)
    monkeypatch.setattr(c, "get_last_error", lambda: code, raising=False)
    assert store.read(NONCE) == expected
