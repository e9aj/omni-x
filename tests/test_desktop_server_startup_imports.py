"""Fresh-process check for optional feature imports on desktop startup."""
import os
from pathlib import Path
import subprocess
import sys


def test_desktop_import_does_not_load_optional_feature_services():
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1] / "src"))
    code = """
import sys
import omnix.desktop_server
optional = {'omnix.council', 'omnix.discovery', 'omnix.voice', 'omnix.workflow',
            'omnix.semantic_index', 'omnix.connection_catalog'}
assert not optional.intersection(sys.modules), sorted(optional.intersection(sys.modules))
"""
    result = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stderr
