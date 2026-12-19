from pathlib import Path
import os

import pytest

from scripts import cleanup_lpac_cpython_experiment as cleanup

ID = "a" * 32


def root_at(temp: Path) -> Path:
    return temp / ("omnix-cpython-experiment-" + ID)


def test_cleanup_removes_only_owned_tree(tmp_path):
    root = root_at(tmp_path)
    outside = tmp_path / "owner.txt"
    outside.write_text("preserve")
    cleanup.create_experiment(root, tmp_path, ID)
    (root / "nested").mkdir()
    (root / "nested" / "build.txt").write_text("synthetic")
    cleanup.remove_experiment(root, tmp_path, ID)
    assert not root.exists() and outside.read_text() == "preserve"


def test_cleanup_rejects_existing_wrong_identity_and_marker(tmp_path):
    root = root_at(tmp_path)
    cleanup.create_experiment(root, tmp_path, ID)
    with pytest.raises(FileExistsError):
        cleanup.create_experiment(root, tmp_path, ID)
    for wrong_root, wrong_id in ((tmp_path, ID), (root, "b" * 32), (root, "../" + ID)):
        with pytest.raises(ValueError):
            cleanup.remove_experiment(wrong_root, tmp_path, wrong_id)
    (root / cleanup._MARKER).write_text("wrong")
    with pytest.raises(ValueError, match="marker"):
        cleanup.remove_experiment(root, tmp_path, ID)
    assert root.exists()


def test_cleanup_rejects_hardlinks_before_deleting_anything(tmp_path):
    root = root_at(tmp_path)
    cleanup.create_experiment(root, tmp_path, ID)
    outside = tmp_path / "owner.txt"
    outside.write_text("preserve")
    (root / "ordinary.txt").write_text("keep on failure")
    try:
        os.link(outside, root / "linked.txt")
    except OSError:
        pytest.skip("hardlinks unavailable")
    with pytest.raises(ValueError, match="redirected"):
        cleanup.remove_experiment(root, tmp_path, ID)
    assert outside.read_text() == "preserve" and (root / "ordinary.txt").exists()


def test_cleanup_rejects_symlinks_and_bounded_trees(tmp_path, monkeypatch):
    root = root_at(tmp_path)
    cleanup.create_experiment(root, tmp_path, ID)
    outside = tmp_path / "owner"
    outside.mkdir()
    try:
        (root / "redirect").symlink_to(outside, target_is_directory=True)
    except OSError:
        pass  # Windows may require symlink privileges.
    else:
        with pytest.raises(ValueError, match="redirected"):
            cleanup.remove_experiment(root, tmp_path, ID)
        (root / "redirect").unlink()
    (root / "ordinary").write_text("preserve on failure")
    monkeypatch.setattr(cleanup, "_MAX_ENTRIES", 1)
    with pytest.raises(ValueError, match="bounds"):
        cleanup.remove_experiment(root, tmp_path, ID)
    assert (root / "ordinary").exists() and outside.exists()


def test_hosted_script_uses_finally_and_explicit_identity():
    script = (Path(__file__).resolve().parents[1] / "scripts/run_lpac_cpython_experiment.ps1").read_text()
    assert "finally {" in script and "--action remove --root $work --id $workId" in script
    assert "if ($created)" in script and "Disposable experiment cleanup was unverified." in script
