import json
from pathlib import Path
import subprocess
import sys


def test_desktop_import_defers_optional_brain_and_public_page_services():
    source = Path(__file__).resolve().parents[1] / "src"
    code = (
        "import json,sys; sys.path.insert(0,sys.argv[1]); import omnix.desktop_server; "
        "print(json.dumps([name for name in ('omnix.brain','omnix.public_page','omnix.pinned_http') "
        "if name in sys.modules]))"
    )
    result = subprocess.run([sys.executable, "-I", "-B", "-c", code, str(source)],
                            capture_output=True, text=True, check=True, timeout=30)
    assert json.loads(result.stdout) == []
