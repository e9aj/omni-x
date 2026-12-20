"""Synthetic read-only network policy checks. No Windows API is called."""
import ctypes
from ctypes import POINTER, c_void_p, wintypes
from types import SimpleNamespace

import pytest

from omnix import windows_lpac_network_policy as policy


@pytest.mark.parametrize(("sids", "status", "count", "heap", "valid", "free_ok", "fails"), [
    ([11, 12], 0, 2, 1, True, True, False),
    ([11, 99], 0, 2, 1, True, True, True),
    ([11], 5, 1, 1, True, True, True),
    ([11], 0, 5000, 1, True, True, True),
    ([11], 0, 1, 0, True, True, True),
    ([11], 0, 1, 1, False, True, True),
    ([11, 12], 0, 2, 1, True, False, True),
    ([], 0, 0, 1, True, True, False),
])
def test_exact_sid_check_and_heap_cleanup(monkeypatch, sids, status, count, heap, valid, free_ok, fails):
    entries = (policy._SidAndAttributes * len(sids))(
        *(policy._SidAndAttributes(sid, 0) for sid in sids))
    freed, queries = [], []

    def query(count_out, entries_out):
        queries.append(True)
        ctypes.cast(count_out, POINTER(wintypes.DWORD))[0] = count
        if sids:
            ctypes.cast(entries_out, POINTER(POINTER(policy._SidAndAttributes)))[0] = ctypes.cast(
                entries, POINTER(policy._SidAndAttributes))
        return status

    def free(actual_heap, flags, pointer):
        assert actual_heap == 1 and flags == 0
        freed.append(pointer.value)
        return free_ok

    kernel = SimpleNamespace(GetProcessHeap=lambda: heap, HeapFree=free)
    advapi = SimpleNamespace(IsValidSid=lambda sid: bool(sid) and valid,
                             EqualSid=lambda left, right: left.value == right)
    monkeypatch.setattr(policy, "_load_firewall_config", lambda: (object(), query))
    if fails:
        with pytest.raises(RuntimeError, match="worker"):
            policy.verify_no_loopback_exemption(c_void_p(99), kernel, advapi)
    else:
        assert policy.verify_no_loopback_exemption(c_void_p(99), kernel, advapi) is None
    assert bool(queries) == bool(heap and valid)
    if heap and valid and sids:
        if count <= policy._MAX_EXEMPT_SIDS:
            assert freed[:-1] == sids
        else:
            assert len(freed) == 1  # Never dereference an unbounded array.
        assert freed[-1] == ctypes.addressof(entries)
    else:
        assert not freed


def test_null_array_and_invalid_expected_sid_fail_closed(monkeypatch):
    def query(count_out, _entries_out):
        ctypes.cast(count_out, POINTER(wintypes.DWORD))[0] = 1
        return 0

    monkeypatch.setattr(policy, "_load_firewall_config", lambda: (object(), query))
    kernel = SimpleNamespace(GetProcessHeap=lambda: 1, HeapFree=lambda *_: pytest.fail("unexpected free"))
    advapi = SimpleNamespace(IsValidSid=lambda sid: bool(sid))
    with pytest.raises(RuntimeError):
        policy.verify_no_loopback_exemption(c_void_p(99), kernel, advapi)
    with pytest.raises(RuntimeError):
        policy.verify_no_loopback_exemption(None, kernel, advapi)


def test_firewall_library_is_loaded_from_system32_only(monkeypatch):
    query = SimpleNamespace()
    library = SimpleNamespace(NetworkIsolationGetAppContainerConfig=query)
    calls = []

    def load(name, **kwargs):
        calls.append((name, kwargs))
        return library

    monkeypatch.setattr(ctypes, "WinDLL", load, raising=False)
    loaded, function = policy._load_firewall_config()
    assert loaded is library and function is query
    assert calls == [("FirewallAPI.dll", {"winmode": 0x800, "use_last_error": True})]
    assert function.restype is wintypes.DWORD


def test_cleanup_attempts_every_allocation_after_failure(monkeypatch):
    entries = (policy._SidAndAttributes * 2)(policy._SidAndAttributes(11, 0), policy._SidAndAttributes(12, 0))

    def query(count, result):
        ctypes.cast(count, POINTER(wintypes.DWORD))[0] = 2
        ctypes.cast(result, POINTER(POINTER(policy._SidAndAttributes)))[0] = ctypes.cast(
            entries, POINTER(policy._SidAndAttributes))
        return 0

    freed = []

    def free(_heap, _flags, ptr):
        freed.append(ptr.value)
        if ptr.value == 11:
            raise OSError("synthetic")
        return True

    monkeypatch.setattr(policy, "_load_firewall_config", lambda: (object(), query))
    kernel = SimpleNamespace(GetProcessHeap=lambda: 1, HeapFree=free)
    advapi = SimpleNamespace(IsValidSid=lambda _: True, EqualSid=lambda *_: False)
    with pytest.raises(RuntimeError, match="cleanup"):
        policy.verify_no_loopback_exemption(c_void_p(99), kernel, advapi)
    assert freed == [11, 12, ctypes.addressof(entries)]
