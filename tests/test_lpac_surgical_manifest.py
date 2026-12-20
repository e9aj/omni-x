import shutil

import pytest

from scripts import check_lpac_surgical_manifest as diagnostic
from scripts import check_lpac_packaged_backend_candidate as backend


@pytest.mark.parametrize(("result", "expected"), [(True, True), (None, True), (False, False), (0, False)])
def test_independent_control_preserves_failure(result, expected):
    assert diagnostic.run_control("synthetic", lambda: result) is expected


def test_independent_control_redacts_exceptions(capsys):
    def fail():
        raise RuntimeError("private synthetic diagnostic")

    assert diagnostic.run_control("synthetic", fail) is False
    output = capsys.readouterr().out
    assert "failed" in output and "private" not in output


def test_surgical_copy_preserves_original_and_other_files(tmp_path, monkeypatch):
    source = tmp_path / "source"
    internal = source / "_internal"
    internal.mkdir(parents=True)
    (source / "omnix-isolated-worker.exe").write_bytes(b"synthetic executable")
    (internal / "python313.dll").write_bytes(b"original")
    (internal / "other.dll").write_bytes(b"unchanged")
    root = tmp_path / "diagnostic"
    root.mkdir()
    monkeypatch.setattr(diagnostic, "without_manifest_resource", lambda data: data + b"-removed")
    monkeypatch.setattr(diagnostic, "copy_bundle", lambda src, dst, **kwargs: shutil.copytree(src, dst))
    monkeypatch.setattr(diagnostic, "verify_archive", lambda executable: None)
    copy = diagnostic.prepare_copy(source, root)
    assert (internal / "python313.dll").read_bytes() == b"original"
    assert (copy / "_internal" / "python313.dll").read_bytes() == b"original-removed"
    assert (copy / "_internal" / "other.dll").read_bytes() == b"unchanged"
    assert (copy / "omnix-isolated-worker.exe").read_bytes() == b"synthetic executable"


def test_unchanged_manifest_is_rejected_before_copy(tmp_path, monkeypatch):
    internal = tmp_path / "source" / "_internal"
    internal.mkdir(parents=True)
    (internal / "python313.dll").write_bytes(b"original")
    monkeypatch.setattr(diagnostic, "without_manifest_resource", lambda data: data)
    with pytest.raises(ValueError):
        diagnostic.prepare_copy(internal.parent, tmp_path)
    assert not (tmp_path / "isolated-worker").exists()


def test_ctypes_comparison_changes_only_two_verified_images(tmp_path, monkeypatch):
    source = tmp_path / "source"
    internal = source / "_internal"
    internal.mkdir(parents=True)
    for name in ("python313.dll", "_ctypes.pyd", "other.dll"):
        (internal / name).write_bytes(name.encode())
    (source / "omnix-isolated-worker.exe").write_bytes(b"synthetic executable")
    root = tmp_path / "diagnostic"
    root.mkdir()
    monkeypatch.setattr(diagnostic, "without_manifest_resource", lambda data: data + b"-removed")
    monkeypatch.setattr(diagnostic, "copy_bundle", lambda src, dst, **kwargs: shutil.copytree(src, dst))
    monkeypatch.setattr(diagnostic, "verify_archive", lambda executable: None)
    copy = diagnostic.prepare_ctypes_copy(source, root) / "_internal"
    for name in ("python313.dll", "_ctypes.pyd"):
        assert (internal / name).read_bytes() == name.encode()
        assert (copy / name).read_bytes() == name.encode() + b"-removed"
    assert (copy / "other.dll").read_bytes() == (internal / "other.dll").read_bytes()


def test_socket_comparison_changes_only_three_verified_images(tmp_path, monkeypatch):
    source = tmp_path / "source"
    internal = source / "_internal"
    internal.mkdir(parents=True)
    names = ("python313.dll", "_ctypes.pyd", "_socket.pyd", "other.dll")
    for name in names:
        (internal / name).write_bytes(name.encode())
    (source / "omnix-backend.exe").write_bytes(b"synthetic executable")
    root = tmp_path / "diagnostic"
    root.mkdir()
    monkeypatch.setattr(diagnostic, "without_manifest_resource", lambda data: data + b"-removed")
    monkeypatch.setattr(diagnostic, "copy_bundle", lambda src, dst, **kwargs: shutil.copytree(src, dst))
    copy = diagnostic.prepare_socket_copy(source, root) / "_internal"
    for name in names:
        assert (internal / name).read_bytes() == name.encode()
        assert (copy / name).read_bytes() == name.encode() + (b"-removed" if name != "other.dll" else b"")


def test_full_backend_checks_both_real_worker_paths_and_fails_closed(tmp_path, monkeypatch):
    candidate = tmp_path / "candidate"
    calls = []
    monkeypatch.setattr(diagnostic, "prepare_ctypes_copy", lambda source, root, **kwargs: candidate)

    def provider(bundle, case, **kwargs):
        calls.append(("provider", bundle, case, kwargs))
        raise RuntimeError("synthetic failure")

    def guardian(bundle, **kwargs):
        calls.append(("guardian", bundle, kwargs))

    monkeypatch.setattr(backend, "_check_packaged_case", provider)
    monkeypatch.setattr(backend, "check_guardian_worker", guardian)
    assert not diagnostic.check_full_backend(tmp_path / "source", tmp_path)
    assert calls == [("provider", candidate, "parent-valid", {"immutable_runtime": True}),
                     ("guardian", candidate, {"immutable_runtime": True})]


@pytest.mark.parametrize("label", ["no-settings", "minimal"])
def test_manifest_variant_changes_only_selected_runtime(tmp_path, monkeypatch, label):
    source = tmp_path / "source"
    internal = source / "_internal"
    internal.mkdir(parents=True)
    (internal / "python313.dll").write_bytes(b"original")
    (internal / "other.dll").write_bytes(b"unchanged")
    (source / "omnix-backend.exe").write_bytes(b"executable")
    root = tmp_path / "diagnostic"
    root.mkdir()
    monkeypatch.setattr(diagnostic, "manifest_differential_images", lambda data: {
        "no-settings": b"settings", "minimal": b"minimal!"})
    monkeypatch.setattr(diagnostic, "copy_bundle", lambda src, dst, **kwargs: shutil.copytree(src, dst))
    verified = []
    monkeypatch.setattr(diagnostic, "verify_copy_identity", lambda *args: verified.append(args))
    candidate = diagnostic.prepare_manifest_variant(source, root, label, "omnix-backend.exe")
    assert (internal / "python313.dll").read_bytes() == b"original"
    assert (candidate / "_internal" / "python313.dll").read_bytes() == {
        "no-settings": b"settings", "minimal": b"minimal!"}[label]
    assert (candidate / "_internal" / "other.dll").read_bytes() == b"unchanged"
    assert (candidate / "omnix-backend.exe").read_bytes() == b"executable"
    assert verified == [(source, candidate, (("python313.dll", candidate / "_internal" / "python313.dll"),))]


@pytest.mark.parametrize(("label", "executable"), [("unknown", "omnix-backend.exe"), ("minimal", "other.exe")])
def test_variant_rejects_unknown_selections_before_access(tmp_path, label, executable):
    with pytest.raises(ValueError, match="unsupported"):
        diagnostic.prepare_manifest_variant(tmp_path / "missing", tmp_path, label, executable)
