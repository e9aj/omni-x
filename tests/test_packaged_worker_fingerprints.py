from pathlib import Path

import pytest

from scripts.verify_packaged_isolated_worker import bundle_fingerprints, compare_bundles


def _bundle(root: Path) -> Path:
    root.mkdir()
    (root / "_internal").mkdir()
    (root / "omnix-isolated-worker.exe").write_bytes(b"synthetic executable")
    (root / "_internal" / "python.dll").write_bytes(b"synthetic runtime")
    return root


def test_installed_bundle_requires_exact_names_sizes_and_hashes(tmp_path):
    staged = _bundle(tmp_path / "staged")
    installed = _bundle(tmp_path / "installed")
    compare_bundles(installed, staged)
    runtime = installed / "_internal" / "python.dll"
    runtime.write_bytes(b"synthetic runtimE")
    with pytest.raises(ValueError, match="differs"):
        compare_bundles(installed, staged)
    runtime.write_bytes(b"synthetic runtime")
    (installed / "unexpected.txt").write_bytes(b"extra")
    with pytest.raises(ValueError, match="differs"):
        compare_bundles(installed, staged)
    (installed / "unexpected.txt").unlink()
    runtime.unlink()
    with pytest.raises(ValueError, match="differs"):
        compare_bundles(installed, staged)


def test_redirected_bundle_entry_is_rejected(tmp_path):
    bundle = _bundle(tmp_path / "bundle")
    link = bundle / "redirect"
    try:
        link.symlink_to(bundle / "_internal", target_is_directory=True)
    except OSError:
        pytest.skip("Creating a synthetic symbolic link is unavailable")
    with pytest.raises(ValueError, match="redirected"):
        bundle_fingerprints(bundle)
