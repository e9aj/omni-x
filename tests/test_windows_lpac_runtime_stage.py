import os
from pathlib import Path

import pytest

from omnix.windows_lpac_runtime_stage import immutable_access_valid, runtime_dacl


def test_verified_product_launch_uses_protected_staging(monkeypatch, tmp_path):
    import os
    from types import SimpleNamespace
    import omnix.windows_lpac_worker as worker
    import omnix.windows_lpac_runtime_stage as stage
    import omnix.worker_bundle_attestation as attestation

    bundle = tmp_path / "isolated-worker"
    bundle.mkdir()
    executable = bundle / "omnix-isolated-worker.exe"
    executable.write_bytes(b"synthetic")
    profile = tmp_path / "Packages" / "fixture" / "AC"
    protected = tmp_path / "protected"
    calls = []
    monkeypatch.setattr(worker, "os", SimpleNamespace(name="nt", environ=os.environ))
    monkeypatch.setattr(worker, "PRODUCT_LPAC_RUNTIME_VERIFIED", True)
    monkeypatch.setattr(attestation, "PRODUCT_WORKER_SIGNING_KEY_SHA256", "a" * 64)
    def verify(source, evidence, pin):
        assert source == bundle
        assert evidence == tmp_path / "isolated-worker-attestation"
        assert pin == "a" * 64
        calls.append(("verify", source))
        return {}
    monkeypatch.setattr(attestation, "prepare_worker_staging", verify)
    monkeypatch.setattr(worker, "_native", lambda: (None, None, None, None))
    monkeypatch.setattr(worker.LpacWorker, "_create_profile", lambda self: setattr(self, "_folder", profile))
    monkeypatch.setattr(stage, "create_runtime_directory", lambda base, *_args: calls.append(("protect", base)) or protected)
    monkeypatch.setattr(worker.LpacWorker, "_stage_file", lambda self, source, target: calls.append(("file", target)))
    monkeypatch.setattr(worker.LpacWorker, "_stage_onedir", lambda self, source: calls.append(("bundle", source)))
    monkeypatch.setattr(worker.LpacWorker, "_launch", lambda self, path, *_args: calls.append(("launch", path)))
    instance = worker.LpacWorker(executable, stage_bundle=True, product_runtime=True)
    assert instance._capture_token_boundaries is True
    assert instance._runtime_stage_root == protected and instance._stage_root == protected
    assert calls == [("verify", bundle), ("protect", profile.parents[2]), ("file", protected / executable.name),
                     ("bundle", bundle / "_internal"), ("launch", str(protected / executable.name))]


def test_product_runtime_without_independent_pin_never_creates_profile(monkeypatch, tmp_path):
    import os
    from types import SimpleNamespace
    import omnix.windows_lpac_worker as worker
    import omnix.worker_bundle_attestation as attestation

    executable = tmp_path / "omnix-isolated-worker.exe"
    executable.write_bytes(b"synthetic")
    monkeypatch.setattr(worker, "os", SimpleNamespace(name="nt", environ=os.environ))
    monkeypatch.setattr(worker, "PRODUCT_LPAC_RUNTIME_VERIFIED", True)
    monkeypatch.setattr(attestation, "PRODUCT_WORKER_SIGNING_KEY_SHA256", None)
    monkeypatch.setattr(worker.LpacWorker, "_create_profile", lambda *_: pytest.fail("profile created"))
    monkeypatch.setattr(worker, "_native", lambda *_: pytest.fail("native API called"))
    with pytest.raises(worker.LpacUnavailable, match="signing identity"):
        worker.LpacWorker(executable, stage_bundle=True, product_runtime=True)


def test_runtime_dacl_is_protected_and_package_specific():
    user, package = "S-1-5-21-123-456-789-1001", "S-1-15-2-123-456"
    dacl = runtime_dacl(user, package)
    assert dacl.startswith("D:P")
    assert f"(A;OICI;FA;;;{user})" in dacl
    assert "(A;OICI;FA;;;SY)" in dacl
    assert "(A;OICI;RC;;;OW)" in dacl
    assert f"(A;OICI;0x1200a9;;;{package})" in dacl
    assert "S-1-15-2-1)" not in dacl
    for bad in ("S-1-15-2-1)(A;;FA;;;WD)", "S-1-1-0", "", "S-1-5-18"):
        with pytest.raises(ValueError):
            runtime_dacl(user, bad)
    with pytest.raises(ValueError):
        runtime_dacl("S-1-5-18)(A;;FA;;;WD)", package)


def test_immutable_access_rejects_every_mutation_right():
    assert immutable_access_valid(0x21, require_read_execute=True)
    assert not immutable_access_valid(0x01, require_read_execute=True)
    assert immutable_access_valid(0, require_read_execute=False)
    for right in (0x2, 0x4, 0x10, 0x40, 0x100, 0x10000, 0x40000, 0x80000):
        assert not immutable_access_valid(0x21 | right, require_read_execute=True)
        assert not immutable_access_valid(right, require_read_execute=False)


def test_access_check_rejects_staged_write_and_parent_delete_child(monkeypatch):
    from types import SimpleNamespace
    from omnix import windows_lpac_runtime_stage as stage
    from omnix.windows_lpac_worker import _GenericMapping

    closed, checked = [], []
    def get_security(path, _kind, _flags, _owner, _group, _dacl, _sacl, descriptor):
        checked.append(path)
        descriptor._obj.value = 3
        return 0
    def token(_process, _rights, result):
        result._obj.value = 1
        return True
    def duplicate(_token, _level, result):
        result._obj.value = 2
        return True
    parent = Path.cwd()
    ancestors = [parent, *parent.parents]
    rights = iter([0] * len(ancestors) + [0x21 | 0x2])
    def access(_sd, _token, _desired, _mapping, _privileges, _size, granted, allowed):
        granted._obj.value = next(rights)
        allowed._obj.value = True
        return True
    monkeypatch.setattr(stage, "_bind", lambda *_: get_security)
    kernel = SimpleNamespace(LocalFree=lambda _: None, CloseHandle=lambda handle: closed.append(handle.value))
    advapi = SimpleNamespace(OpenProcessToken=token, DuplicateToken=duplicate, AccessCheck=access)
    with pytest.raises(PermissionError):
        stage.verify_runtime_access(10, [Path("runtime")], parent, kernel, advapi, _GenericMapping)
    assert checked == [str(path) for path in ancestors] + ["runtime"] and closed == [2, 1]

    rights = iter([0x40])
    with pytest.raises(PermissionError):
        stage.verify_runtime_access(10, [Path("runtime")], parent, kernel, advapi, _GenericMapping)


def test_failure_categories_never_include_exception_text():
    from omnix.windows_lpac_worker import ImmutableRuntimeError
    from scripts.check_packaged_lpac_immutable import failure_category
    for category in ImmutableRuntimeError.CATEGORIES:
        assert failure_category(ImmutableRuntimeError(category)) == category
    assert failure_category(OSError("private path and error")) == "worker_boot"
    with pytest.raises(ValueError):
        ImmutableRuntimeError("private path and error")


@pytest.mark.skipif(os.name != "nt", reason="Windows security descriptors required")
def test_create_and_inherit_protected_directory_on_windows(tmp_path: Path):
    import ctypes
    from ctypes import byref, c_void_p, POINTER, wintypes
    from omnix.windows_lpac_runtime_stage import create_runtime_directory
    from omnix.windows_lpac_worker import _native

    kernel, advapi, _, _ = _native()
    convert = advapi.ConvertStringSidToSidW
    convert.argtypes = [wintypes.LPCWSTR, POINTER(c_void_p)]
    convert.restype = wintypes.BOOL
    sid = c_void_p()
    assert convert("S-1-15-2-123456789-987654321-135792468", byref(sid))
    root = None
    try:
        root = create_runtime_directory(tmp_path.resolve(), kernel, advapi, sid)
        child = root / "synthetic.txt"
        child.write_bytes(b"synthetic")
        get = advapi.GetNamedSecurityInfoW
        get.argtypes = [wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD, c_void_p,
                        c_void_p, c_void_p, c_void_p, POINTER(c_void_p)]
        get.restype = wintypes.DWORD
        stringify = advapi.ConvertSecurityDescriptorToStringSecurityDescriptorW
        stringify.argtypes = [c_void_p, wintypes.DWORD, wintypes.DWORD, POINTER(c_void_p), c_void_p]
        stringify.restype = wintypes.BOOL
        for path in (root, child):
            descriptor, text = c_void_p(), c_void_p()
            assert get(str(path), 1, 7, None, None, None, None, byref(descriptor)) == 0
            try:
                assert stringify(descriptor, 1, 7, byref(text), None)
                sddl = ctypes.wstring_at(text)
                assert "S-1-15-2-123456789-987654321-135792468" in sddl
                if path == root:
                    assert "D:P" in sddl
            finally:
                if text:
                    kernel.LocalFree(text)
                kernel.LocalFree(descriptor)
    finally:
        kernel.LocalFree(sid)
        if root is not None:
            (root / "synthetic.txt").unlink(missing_ok=True)
            root.rmdir()
