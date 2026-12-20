from ctypes import c_void_p

import pytest

from omnix import windows_lpac_credentials as credentials
from omnix import windows_lpac_network_policy as network
from omnix import windows_lpac_token_probe as tokens
from omnix import windows_lpac_worker as worker


@pytest.mark.parametrize("result", [False, None, RuntimeError("synthetic failure"), True])
def test_product_worker_cannot_resume_without_synthetic_credential_denial(monkeypatch, tmp_path, result):
    events = []

    class ReachedJob(Exception):
        pass

    class Kernel:
        def InitializeProcThreadAttributeList(self, _storage, _count, _flags, size):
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
            pytest.fail("Unverified worker resumed")

        def CreateJobObjectW(self, *_args):
            events.append("job")
            raise ReachedJob()

    def check(_handle):
        events.append("credentials")
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(worker, "_verified_lpac_token", lambda *_args: None)
    monkeypatch.setattr(worker, "_system_directories", lambda *_args: (tmp_path, tmp_path / "System32"))
    monkeypatch.setattr(tokens, "probe_worker_token", lambda *_args: tokens.REQUIRED_TOKEN_BOUNDARIES)
    monkeypatch.setattr(network, "verify_no_loopback_exemption", lambda *_args: None)
    monkeypatch.setattr(credentials, "synthetic_dpapi_denial", check)
    instance = worker.LpacWorker.__new__(worker.LpacWorker)
    instance._kernel = Kernel()
    instance._advapi = object()
    instance._sid = c_void_p(1)
    instance._process = worker._ProcessInformation()
    instance._capture_token_boundaries = True
    instance._product_runtime = True
    instance._runtime_stage_root = None
    instance._folder = tmp_path
    if result is True:
        with pytest.raises(ReachedJob):
            instance._launch("synthetic.exe", (), None)
        assert events == ["suspended", "credentials", "job", "attributes_closed"]
    else:
        with pytest.raises(worker.ImmutableRuntimeError) as error:
            instance._launch("synthetic.exe", (), None)
        assert error.value.category == "credential_boundary"
        assert events == ["suspended", "credentials", "attributes_closed"]
