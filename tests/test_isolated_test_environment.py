from pathlib import Path
import subprocess

from omnix.python_process import python_command


def test_collection_environment_removes_only_its_own_temporary_root(tmp_path):
    conftest = Path(__file__).resolve().with_name("conftest.py")
    code = "import runpy,sys; state=runpy.run_path(sys.argv[1]); print(state['_collection_root'])"
    command, env = python_command(["-c", code, str(conftest)])
    result = subprocess.run(command, cwd=tmp_path, env=env, capture_output=True, text=True, timeout=15, check=True)
    root = Path(result.stdout.strip())
    assert root.name.startswith("omnix-pytest-collection-")
    assert not root.exists()
