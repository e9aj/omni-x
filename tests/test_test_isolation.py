"""Regression coverage for safe default test state and child inheritance."""
import os
from pathlib import Path
import subprocess
import sys

from omnix.config import data_dir
from omnix.store import Store


def test_default_state_and_workspace_are_test_local(tmp_path):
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
    finally:
        store.db.close()


def test_child_inherits_isolated_defaults_without_provider_keys(tmp_path):
    assert not any(key.upper().endswith("_API_KEY") for key in os.environ)
    code = "import os; from pathlib import Path; from omnix.config import data_dir; assert str(data_dir()) == os.environ['OMNIX_DATA_DIR']; assert str(Path.home()) == os.environ['USERPROFILE']; assert not any(k.upper().endswith('_API_KEY') for k in os.environ)"
    result = subprocess.run([sys.executable, "-c", code], cwd=tmp_path, timeout=10, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
