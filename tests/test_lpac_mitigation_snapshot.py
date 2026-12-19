"""Synthetic Windows API checks for the read-only actual-worker policy snapshot."""
from __future__ import annotations

import ctypes
from ctypes import wintypes
from pathlib import Path
from types import SimpleNamespace

import pytest

from omnix.windows_lpac_worker import LpacUnavailable, _read_image_mitigations
from scripts import check_packaged_lpac_mitigations as diagnostic


def test_fixed_process_policy_flags_are_read_not_set():
    class Kernel:
        calls: list[int] = []

        def GetProcessMitigationPolicy(self, process, policy, output, size):
            assert process == 73 and size == ctypes.sizeof(wintypes.DWORD)
            self.calls.append(policy)
            ctypes.cast(output, ctypes.POINTER(wintypes.DWORD)).contents.value = {
                2: 0x9, 8: 0x11, 10: 0x6,
            }[policy]
            return True

    kernel = Kernel()
    result = _read_image_mitigations(kernel, 73)
    assert kernel.calls == [2, 8, 10]
    assert result == {
        "prohibit_dynamic_code": True, "dynamic_code_audit": True,
        "microsoft_signed_only": True, "store_signed_only": False,
        "signature_mitigation_opt_in": False, "signature_audit": True,
        "no_remote_images": False, "no_low_mandatory_label_images": True,
        "prefer_system32_images": True, "image_load_audit": False,
    }
    assert all(type(value) is bool for value in result.values())


def test_failed_policy_query_fails_closed_before_a_snapshot():
    class Kernel:
        def GetProcessMitigationPolicy(self, _process, policy, _output, _size):
            return policy != 8

    with pytest.raises(LpacUnavailable, match=r"signature mitigation policy is unavailable \(Windows error \d+\)"):
        _read_image_mitigations(Kernel(), 73)


def test_packaged_diagnostic_reports_only_fixed_failed_query(monkeypatch, tmp_path: Path):
    bundle = tmp_path / "private-synthetic-bundle"
    (bundle / "_internal").mkdir(parents=True)
    (bundle / "_internal" / "python313.dll").write_bytes(b"synthetic")
    (bundle / "omnix-backend.exe").write_bytes(b"synthetic")

    class FailedWorker:
        def __init__(self, *_args, **_kwargs):
            raise LpacUnavailable("suspended worker image_load mitigation policy is unavailable (Windows error 87)")

    monkeypatch.setattr(diagnostic, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(diagnostic, "LpacWorker", FailedWorker)
    with pytest.raises(RuntimeError, match=r"image_load mitigation policy.*Windows error 87") as error:
        diagnostic.check_packaged_mitigations(bundle)
    assert str(bundle) not in str(error.value)


def test_packaged_diagnostic_classifies_only_known_launch_and_cleanup_messages():
    assert diagnostic._safe_launch_reason("Windows LPAC worker could not be created") == "process_create"
    assert diagnostic._safe_launch_reason("LPAC bundle contains a redirected or unsupported entry") == "bundle_entry"
    assert diagnostic._safe_launch_reason("LPAC bundle file resolved outside its selected path") == "bundle_integrity"
    assert diagnostic._safe_launch_reason("staged worker file could not be removed; disposable AppContainer profile could not be removed") == "cleanup:profile_remove,staged_file_remove"
    assert diagnostic._safe_launch_reason("LPAC bundle entry could not be safely staged: C:\\private\\token") is None


def test_packaged_diagnostic_uses_actual_worker_without_ipc_or_private_output(monkeypatch, tmp_path: Path):
    bundle = tmp_path / "private-synthetic-bundle"
    (bundle / "_internal").mkdir(parents=True)
    (bundle / "_internal" / "python313.dll").write_bytes(b"synthetic")
    (bundle / "omnix-backend.exe").write_bytes(b"synthetic")
    seen = []

    class Worker:
        def __init__(self, image, arguments, **options):
            seen.append((image, arguments, options))
            self.image_mitigations = {"microsoft_signed_only": False}

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            pass

    monkeypatch.setattr(diagnostic, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(diagnostic, "LpacWorker", Worker)
    result = diagnostic.check_packaged_mitigations(bundle)
    assert result == {"microsoft_signed_only": False}
    assert seen == [(bundle / "omnix-backend.exe", ("--provider-worker",),
                     {"stage_bundle": True, "capture_image_mitigations": True})]
    assert str(bundle) not in str(result)

    class Broken(Worker):
        def __init__(self, *_args, **_options):
            raise RuntimeError(str(bundle / "private-path"))

    monkeypatch.setattr(diagnostic, "LpacWorker", Broken)
    with pytest.raises(RuntimeError, match="packaged LPAC mitigation snapshot failed") as error:
        diagnostic.check_packaged_mitigations(bundle)
    assert str(bundle) not in str(error.value)
