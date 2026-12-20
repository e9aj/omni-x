from ctypes import c_void_p

import pytest

from omnix import windows_lpac_credentials as credentials
from omnix import windows_lpac_network_policy as network
from omnix import windows_lpac_token_probe as tokens
from omnix import windows_lpac_worker as worker


@pytest.mark.parametrize(("assign", "member"), [(True, True), (False, True), (True, False)])
def test_suspended_job_containment_checks_assignment_and_membership(monkeypatch, assign, member):
    events = []

    class Kernel:
        def CreateJobObjectW(self, *_args):
            events.append("create")
            return 123

        def SetInformationJobObject(self, _job, _kind, limits, _size):
            events.append("limits")
            assert limits._obj.BasicLimitInformation.ActiveProcessLimit == 1
            assert limits._obj.BasicLimitInformation.LimitFlags == (
                worker._KILL_ON_JOB_CLOSE | worker._ACTIVE_PROCESS_LIMIT)
            return True

        def AssignProcessToJobObject(self, *_args):
            events.append("assign")
            return assign

        def IsProcessInJob(self, _process, _job, value):
            events.append("membership")
            value._obj.value = member
            return True

    monkeypatch.setattr(worker, "_verify_job_limits", lambda *_args: events.append("readback"))
    instance = worker.LpacWorker.__new__(worker.LpacWorker)
    instance._kernel = Kernel()
    instance._process = worker._ProcessInformation()
    if assign and member:
        instance._contain_suspended_process()
    else:
        with pytest.raises(worker.LpacUnavailable):
            instance._contain_suspended_process()
    assert events == ["create", "limits", "assign"] + (["readback", "membership"] if assign else [])


@pytest.mark.parametrize("result", [False, None, RuntimeError("synthetic failure"), True])
def test_product_worker_cannot_resume_without_synthetic_credential_denial(monkeypatch, tmp_path, result):
    events = []

    class ReachedResume(Exception):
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
            events.append("resume")
            if result is not True:
                pytest.fail("Unverified worker resumed")
            raise ReachedResume()

    def check(_handle):
        events.append("credentials")
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(worker.LpacWorker, "_contain_suspended_process", lambda _self: events.append("job"))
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
    instance._parent_watch = False
    instance._capture_image_mitigations = False
    instance._diagnostic_attach = None
    instance._runtime_stage_root = None
    instance._folder = tmp_path
    if result is True:
        with pytest.raises(ReachedResume):
            instance._launch("synthetic.exe", (), None)
        assert events == ["suspended", "job", "credentials", "resume", "attributes_closed"]
    else:
        with pytest.raises(worker.ImmutableRuntimeError) as error:
            instance._launch("synthetic.exe", (), None)
        assert error.value.category == "credential_boundary"
        assert events == ["suspended", "job", "credentials", "attributes_closed"]
