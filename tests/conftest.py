"""Isolate default OMNI-X state before collection and for every test.

Tests may still deliberately construct paths or launch processes: this fixture
is not an OS sandbox. Explicit fixtures must use pytest temporary paths.
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

import pytest


@pytest.fixture
def simulated_restricted_execution(monkeypatch):
    """Exercise legacy process lifecycle code with a simulated proof in unit tests only."""
    monkeypatch.setattr("omnix.restricted_execution.restricted_execution_verified", lambda: True)


def _credential_variable(name: str) -> bool:
    upper = name.upper()
    return (upper.endswith(("_API_KEY", "_TOKEN", "_SECRET", "_PASSWORD", "_PRIVATE_KEY", "_COOKIE"))
            or upper in {"OMNIX_MASTER_KEY", "OMNIX_HERMES_SOURCE", "HERMES_HOME"})


# Runs when conftest is loaded, before test modules are imported. Subprocesses
# inherit these values unless a test deliberately supplies its own environment.
_collection_directory = tempfile.TemporaryDirectory(prefix="omnix-pytest-collection-")
_collection_root = Path(_collection_directory.name)
# Preserve only basic process/toolchain settings and the explicit hosted-test
# switch. Avoid copying arbitrary integration credentials into child processes.
_safe_environment = {"PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "COMSPEC", "TEMP", "TMP", "TMPDIR", "LANG", "LC_ALL", "CI", "GITHUB_ACTIONS", "OMNIX_RUN_PROVIDER_PROCESS_TESTS"}
for _key in list(os.environ):
    if _key.upper() not in _safe_environment or _credential_variable(_key):
        os.environ.pop(_key, None)
# Child processes must import this checkout, even when an editable install
# points at a different worktree. Never retain an inherited import path.
os.environ["PYTHONPATH"] = str(Path(__file__).resolve().parents[1] / "src")
os.environ["OMNIX_DATA_DIR"] = str(_collection_root / "data")
os.environ["OMNIX_VAULT_DIR"] = str(_collection_root / "vault")
os.environ["OMNIX_SKILLS_DIR"] = str(_collection_root / "skills")
os.environ["HOME"] = str(_collection_root)
os.environ["USERPROFILE"] = str(_collection_root)
os.environ["APPDATA"] = str(_collection_root / "appdata")
os.environ["LOCALAPPDATA"] = str(_collection_root / "localappdata")
os.environ["XDG_CONFIG_HOME"] = str(_collection_root / "config")
os.environ["XDG_DATA_HOME"] = str(_collection_root / "xdg-data")


@pytest.fixture(autouse=True)
def isolated_omnix_defaults(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    """Give each test fresh defaults, a disposable workspace and no keys."""
    for key in list(os.environ):
        if _credential_variable(key):
            monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path / "omnix-data"))
    monkeypatch.setenv("OMNIX_VAULT_DIR", str(tmp_path / "omnix-vault"))
    monkeypatch.setenv("OMNIX_SKILLS_DIR", str(tmp_path / "omnix-skills"))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "localappdata"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg-data"))
    monkeypatch.chdir(tmp_path)
