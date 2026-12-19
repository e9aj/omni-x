"""Launch pytest with isolated defaults before third-party plugins can load.

This protects normal test invocations, not against code deliberately opening an
absolute path or accessing the network. Run only trusted tests on a trusted OS.
"""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import tempfile


def main() -> int:
    safe = {"PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "COMSPEC", "TEMP", "TMP", "TMPDIR", "LANG", "LC_ALL", "CI", "GITHUB_ACTIONS", "OMNIX_RUN_PROVIDER_PROCESS_TESTS"}
    env = {key: value for key, value in os.environ.items() if key.upper() in safe}
    env["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
    # Use this checkout even when an editable installation points elsewhere.
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1] / "src")
    with tempfile.TemporaryDirectory(prefix="omnix-pytest-launch-") as temporary:
        root = Path(temporary)
        for name, directory in {
            "HOME": root, "USERPROFILE": root, "APPDATA": root / "appdata",
            "LOCALAPPDATA": root / "localappdata", "XDG_CONFIG_HOME": root / "config",
            "XDG_DATA_HOME": root / "xdg-data", "OMNIX_DATA_DIR": root / "data",
            "OMNIX_VAULT_DIR": root / "vault", "OMNIX_SKILLS_DIR": root / "skills",
        }.items():
            env[name] = str(directory)
        return subprocess.call([sys.executable, "-m", "pytest", *sys.argv[1:]], env=env)


if __name__ == "__main__":
    raise SystemExit(main())
