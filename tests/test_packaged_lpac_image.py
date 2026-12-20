import json
from pathlib import Path

import pytest

from omnix import packaged_lpac_image as image

ROOT = Path(__file__).resolve().parents[1]


def _bundle(tmp_path: Path) -> tuple[Path, Path]:
    backend = tmp_path / "omnix-backend.exe"
    backend.touch()
    directory = tmp_path / "isolated-worker"
    directory.mkdir()
    worker = directory / "omnix-isolated-worker.exe"
    worker.touch()
    (directory / "_internal").mkdir()
    return backend, worker


def test_selects_only_separate_exact_bundle(tmp_path):
    backend, worker = _bundle(tmp_path)
    assert image._select_packaged_image(backend) == worker
    worker.unlink()
    with pytest.raises(image.LpacUnavailable, match="unavailable"):
        image._select_packaged_image(backend)
    assert backend.exists()  # No fallback to the full desktop backend.


def test_rejects_wrong_backend_and_unfrozen_execution(tmp_path, monkeypatch):
    backend, _ = _bundle(tmp_path)
    with pytest.raises(image.LpacUnavailable):
        image._select_packaged_image(backend.with_name("other.exe"))
    with pytest.raises(image.LpacUnavailable):
        image._select_packaged_image(Path("omnix-backend.exe"))
    monkeypatch.setattr(image.sys, "frozen", False, raising=False)
    with pytest.raises(image.LpacUnavailable):
        image.packaged_lpac_image()


def test_rejects_redirected_worker(tmp_path):
    backend, worker = _bundle(tmp_path)
    other = tmp_path / "other.exe"
    worker.rename(other)
    try:
        worker.symlink_to(other)
    except OSError:
        pytest.skip("Creating a synthetic symbolic link is unavailable")
    with pytest.raises(image.LpacUnavailable):
        image._select_packaged_image(backend)


def test_packaging_and_selection_share_the_fixed_resource_path():
    config = json.loads((ROOT / "desktop/src-tauri/tauri.conf.json").read_text(encoding="utf-8"))
    assert config["bundle"]["resources"]["binaries/isolated-worker/"] == "isolated-worker/"
    workflow = (ROOT / ".github/workflows/desktop.yml").read_text(encoding="utf-8")
    from scripts.verify_packaged_isolated_worker import NETWORK_EXCLUDES
    command = next(line for line in workflow.splitlines() if "--name omnix-isolated-worker --paths src" in line)
    assert all(f"--exclude-module {module}" in command for module in NETWORK_EXCLUDES)
    assert command.endswith("src/omnix_isolated_entry.py")
    assert "check_packaged_isolated_worker_host.py $workerDestination" in workflow
    assert "verify_packaged_isolated_worker.py (Join-Path $installDir 'isolated-worker')" in workflow


def test_rejects_each_forbidden_archive_module(tmp_path):
    from scripts.verify_packaged_isolated_worker import _FORBIDDEN, _REQUIRED, verify_archive
    from types import SimpleNamespace

    class Reader:
        toc = {"PYZ.pyz": (0, 1, 1, 0, "z")}
        modules = dict.fromkeys(_REQUIRED)
        def __init__(self, _path): pass
        def open_embedded_archive(self, _name): return SimpleNamespace(toc=self.modules)

    for module in _FORBIDDEN:
        Reader.modules = dict.fromkeys(_REQUIRED | {module})
        with pytest.raises(ValueError, match="module graph"):
            verify_archive(tmp_path / "fixture.exe", Reader)
