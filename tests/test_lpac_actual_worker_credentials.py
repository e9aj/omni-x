import ctypes
from types import SimpleNamespace

import pytest

from scripts import check_lpac_actual_worker_credentials as diagnostic


def test_hosted_gate_precedes_native_access(monkeypatch, tmp_path):
    monkeypatch.delenv("OMNIX_LPAC_SURGICAL_DIAGNOSTIC", raising=False)
    with pytest.raises(RuntimeError, match="hosted synthetic"):
        diagnostic.check_actual_worker_credentials(tmp_path)


@pytest.mark.parametrize("worker_can_decrypt", [False, True])
@pytest.mark.parametrize("thread_state", ["host", "existing", "unavailable"])
def test_synthetic_dpapi_requires_host_controls_and_restores_identity(monkeypatch, worker_can_decrypt, thread_state):
    state = {"impersonating": False, "calls": [], "buffers": []}

    class Function:
        def __init__(self, call): self.call = call
        def __call__(self, *args): return self.call(*args)

    def fill(pointer):
        data = (ctypes.c_ubyte * 1)(42)
        state["buffers"].append(data)
        pointer._obj.size = 1
        pointer._obj.data = ctypes.cast(data, ctypes.POINTER(ctypes.c_ubyte))
        return 1

    def unprotect(*args):
        state["calls"].append("worker" if state["impersonating"] else "host")
        return fill(args[-1]) if not state["impersonating"] or worker_can_decrypt else 0

    def open_token(_process, _access, pointer): pointer._obj.value = 123; return 1
    def duplicate(_token, _level, pointer): pointer._obj.value = 456; return 1
    def open_thread(_thread, _access, _as_self, pointer):
        if thread_state == "existing":
            pointer._obj.value = 789
            return 1
        return 0

    def impersonate(_token): state["impersonating"] = True; return 1
    def revert(): state["impersonating"] = False; return 1

    libraries = {
        "crypt32": SimpleNamespace(CryptProtectData=Function(lambda *a: fill(a[-1])), CryptUnprotectData=Function(unprotect)),
        "advapi32": SimpleNamespace(OpenProcessToken=Function(open_token), DuplicateToken=Function(duplicate),
                                    OpenThreadToken=Function(open_thread),
                                    ImpersonateLoggedOnUser=Function(impersonate), RevertToSelf=Function(revert)),
        "kernel32": SimpleNamespace(GetCurrentThread=Function(lambda: 1),
                                    LocalFree=Function(lambda _: None), CloseHandle=Function(lambda _: 1)),
    }
    monkeypatch.setattr(ctypes, "WinDLL", lambda name, **_: libraries[name], raising=False)
    monkeypatch.setattr(ctypes, "get_last_error", lambda: 1008 if thread_state == "host" else 5, raising=False)
    if thread_state != "host":
        with pytest.raises(RuntimeError, match="host thread"):
            diagnostic._synthetic_dpapi_denial(123)
        assert state["calls"] == []
        assert state["impersonating"] is False
        return
    assert diagnostic._synthetic_dpapi_denial(123) is (not worker_can_decrypt)
    assert state["calls"] == ["host", "worker", "host"]
    assert state["impersonating"] is False
