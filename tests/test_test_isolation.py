"""Regression coverage for safe default test state and child inheritance."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from omnix.config import data_dir, workspace_dir
from omnix.store import Store


def test_default_state_and_workspace_are_test_local(tmp_path: Path) -> None:
    assert Path.cwd() == tmp_path
    assert data_dir() == tmp_path / "omnix-data"
    assert Path(os.environ["OMNIX_VAULT_DIR"]) == tmp_path / "omnix-vault"
    assert Path(os.environ["OMNIX_SKILLS_DIR"]) == tmp_path / "omnix-skills"
    assert Path(os.environ["USERPROFILE"]) == tmp_path
    assert Path.home() == tmp_path
    assert Path(os.environ["APPDATA"]) == tmp_path / "appdata"
    store = Store()
    try:
        assert store.path.parent == data_dir()
        assert workspace_dir() == (data_dir() / "workspace").resolve()
        assert workspace_dir() != Path.cwd().resolve()
    finally:
        store.db.close()


def test_child_inherits_isolated_defaults_without_provider_keys(tmp_path: Path) -> None:
    assert not any(key.upper().endswith("_API_KEY") for key in os.environ)
    code = (
        "import os; from pathlib import Path; from omnix.config import data_dir; "
        "assert str(data_dir()) == os.environ['OMNIX_DATA_DIR']; "
        "assert str(Path.home()) == os.environ['USERPROFILE']; "
        "assert not any(k.upper().endswith('_API_KEY') for k in os.environ)"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=tmp_path,
        timeout=10,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr


def test_runtime_defaults_are_scoped_to_the_test_directory(tmp_path: Path) -> None:
    expected = {
        "OMNIX_DATA_DIR": "omnix-data",
        "OMNIX_VAULT_DIR": "omnix-vault",
        "OMNIX_SKILLS_DIR": "omnix-skills",
        "HOME": ".",
        "USERPROFILE": ".",
    }
    for variable, suffix in expected.items():
        assert Path(os.environ[variable]).resolve() == (tmp_path / suffix).resolve()


def test_host_credentials_are_removed_before_tests_run() -> None:
    credential_suffixes = (
        "_API_KEY",
        "_TOKEN",
        "_SECRET",
        "_PASSWORD",
        "_PRIVATE_KEY",
        "_COOKIE",
    )
    forbidden = [
        name
        for name in os.environ
        if name.upper().endswith(credential_suffixes)
        or name.upper() in {"OMNIX_MASTER_KEY", "OMNIX_HERMES_SOURCE", "HERMES_HOME"}
    ]
    assert forbidden == []
