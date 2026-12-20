import ctypes
from types import SimpleNamespace

import pytest

from scripts import check_lpac_actual_worker_credentials as diagnostic


def test_hosted_gate_precedes_native_access(monkeypatch, tmp_path):
    monkeypatch.delenv("OMNIX_LPAC_SURGICAL_DIAGNOSTIC", raising=False)
    with pytest.raises(RuntimeError, match="hosted synthetic"):
        diagnostic.check_actual_worker_credentials(tmp_path)


@pytest.mark.parametrize("worker_can_decrypt", [False, True])
def test_synthetic_dpapi_requires_host_controls_and_restores_identity(monkeypatch, worker_can_decrypt):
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
    def impersonate(_token): state["impersonating"] = True; return 1
    def revert(): state["impersonating"] = False; return 1

    libraries = {
        "crypt32": SimpleNamespace(CryptProtectData=Function(lambda *a: fill(a[-1])), CryptUnprotectData=Function(unprotect)),
        "advapi32": SimpleNamespace(OpenProcessToken=Function(open_token), DuplicateToken=Function(duplicate),
                                    ImpersonateLoggedOnUser=Function(impersonate), RevertToSelf=Function(revert)),
        "kernel32": SimpleNamespace(LocalFree=Function(lambda _: None), CloseHandle=Function(lambda _: 1)),
    }
    monkeypatch.setattr(ctypes, "WinDLL", lambda name, **_: libraries[name], raising=False)
    assert diagnostic._synthetic_dpapi_denial(123) is (not worker_can_decrypt)
    assert state["calls"] == ["host", "worker", "host"]
    assert state["impersonating"] is False
