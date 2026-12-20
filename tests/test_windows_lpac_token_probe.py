import pytest
from ctypes import c_void_p
from types import SimpleNamespace
from unittest.mock import Mock

from omnix.windows_lpac_token_probe import _RIGHTS, _verify_fixed_rights, probe_worker_token
from omnix.windows_lpac_worker import LpacWorker, _GenericMapping


def test_fixed_rights_require_host_positive_and_worker_denial():
    calls = []

    def allows(token, right):
        calls.append((token, right))
        return token == "host"

    assert _verify_fixed_rights(allows, "host", "worker") == (
        "file_read", "file_write", "process_create_thread", "process_vm_write")
    assert calls == [(token, right) for _, right in _RIGHTS for token in ("host", "worker")]
    assert [right for _, right in _RIGHTS] == [0x1, 0x2, 0x2, 0x20]
    for allows in (lambda *_: False, lambda *_: True):
        with pytest.raises(RuntimeError, match="unverified"):
            _verify_fixed_rights(allows, "host", "worker")


def test_capture_cannot_run_without_hosted_immutable_gate(tmp_path, monkeypatch):
    from omnix import windows_lpac_worker as worker

    monkeypatch.delenv("OMNIX_LPAC_IMMUTABLE_DIAGNOSTIC", raising=False)
    image = tmp_path / "unused.exe"
    image.touch()
    # Exercise the Windows gate on every test platform without opening a process.
    monkeypatch.setattr(worker, "os", SimpleNamespace(name="nt", environ={}))
    monkeypatch.setattr(worker, "_native", lambda: pytest.fail("Native launch must remain gated"))
    with pytest.raises(ValueError, match="hosted immutable diagnostic"):
        LpacWorker("unused.exe", capture_token_boundaries=True)
    with pytest.raises(ValueError, match="hosted diagnostic gate"):
        LpacWorker(image, stage_bundle=True, immutable_runtime=True, capture_token_boundaries=True)
    with pytest.raises(ValueError, match="hosted immutable diagnostic"):
        LpacWorker("unused.exe", capture_token_boundaries=1)


@pytest.mark.parametrize("result", [(), ("file_read",), None, "invalid", RuntimeError("private error"),
                                    ("file_read", "file_write", "process_create_thread", "process_vm_write")])
def test_suspended_worker_never_resumes_without_complete_token_evidence(monkeypatch, tmp_path, result):
    from omnix import windows_lpac_token_probe as token
    from omnix import windows_lpac_network_policy as network
    from omnix import windows_lpac_worker as worker

    events = []

    class Kernel:
        def InitializeProcThreadAttributeList(self, storage, _count, _flags, size):
            size._obj.value = 128
            return True

        def UpdateProcThreadAttribute(self, *_args):
            return True

        def CreateProcessW(self, *_args):
            events.append("suspended")
            return True

        def DeleteProcThreadAttributeList(self, *_args):
            events.append("attributes_closed")

        def ResumeThread(self, *_args):
            pytest.fail("Unverified worker was resumed")


    def probe(*_args):
        events.append("token_checked")
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(worker.LpacWorker, "_contain_suspended_process", lambda _self: events.append("job"))
    monkeypatch.setattr(worker, "_verified_lpac_token", lambda *_args: None)
    monkeypatch.setattr(worker, "_system_directories", lambda *_args: (tmp_path, tmp_path / "System32"))
    monkeypatch.setattr(token, "probe_worker_token", probe)
    def reject_network(*_args):
        events.append("network_checked")
        raise RuntimeError("synthetic policy unavailable")

    monkeypatch.setattr(network, "verify_no_loopback_exemption", reject_network)
    instance = LpacWorker.__new__(LpacWorker)
    instance._kernel = Kernel()
    instance._advapi = object()
    instance._sid = c_void_p(1)
    instance._process = worker._ProcessInformation()
    instance._capture_token_boundaries = True
    instance._runtime_stage_root = None
    instance._folder = tmp_path
    with pytest.raises(worker.ImmutableRuntimeError) as error:
        instance._launch("synthetic.exe", (), None)
    complete = result == token.REQUIRED_TOKEN_BOUNDARIES
    assert error.value.category == ("network_boundary" if complete else "token_boundary")
    assert events == (["suspended", "job", "token_checked"] + (["network_checked"] if complete else [])
                      + ["attributes_closed"])


@pytest.mark.parametrize("failure", [None, "host_denied", "worker_allowed", "access_error"])
def test_native_token_probe_controls_and_handle_cleanup_without_windows_calls(monkeypatch, failure):
    from omnix import windows_lpac_runtime_stage

    monkeypatch.setattr(windows_lpac_runtime_stage, "_host_user_sid", lambda *_: "S-1-5-21-123")
    closed, freed, descriptors, rights = [], [], [], []
    kernel = SimpleNamespace(GetCurrentProcess=Mock(return_value=1),
                             CloseHandle=lambda handle: closed.append(handle.value),
                             LocalFree=lambda handle: freed.append(handle.value))

    def descriptor(sddl, _revision, output, _length):
        descriptors.append(sddl)
        output._obj.value = 20
        return True

    def open_token(process, _access, output):
        output._obj.value = (process.value if isinstance(process, c_void_p) else process) + 10
        return True

    def duplicate(token, _level, output):
        output._obj.value = token.value + 100
        return True

    def access(_descriptor, token, right, _mapping, _privileges, _size, granted, status):
        rights.append((token.value, right))
        if failure == "access_error":
            return False
        allowed = (token.value == 111 and failure != "host_denied" or
                   token.value == 112 and failure == "worker_allowed")
        status._obj.value = int(allowed)
        granted._obj.value = right if allowed else 0
        return True

    advapi = SimpleNamespace(ConvertStringSecurityDescriptorToSecurityDescriptorW=descriptor,
                             OpenProcessToken=open_token, DuplicateToken=duplicate, AccessCheck=access)
    if failure:
        with pytest.raises(RuntimeError):
            probe_worker_token(c_void_p(2), kernel, advapi, _GenericMapping)
    else:
        assert probe_worker_token(c_void_p(2), kernel, advapi, _GenericMapping) == tuple(name for name, _ in _RIGHTS)
        assert rights == [(token, right) for _, right in _RIGHTS for token in (111, 112)]
    assert descriptors == ["O:SYG:SYD:P(A;;0x23;;;S-1-5-21-123)"]
    assert closed == [112, 12, 111, 11]
    assert freed == [20]
