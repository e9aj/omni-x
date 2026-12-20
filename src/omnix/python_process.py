"""Build a direct Python child command without Windows venv redirector PIDs."""
from __future__ import annotations

import os
import sys
from collections.abc import Mapping, Sequence


def python_command(arguments: Sequence[str], environment: Mapping[str, str] | None = None) -> tuple[list[str], dict[str, str]]:
    """Preserve the virtual environment while launching its native interpreter.

    CPython's Windows multiprocessing uses this same pattern. The venv
    redirector creates another process, which breaks owned PID and job limits.
    Frozen application workers must use their packaged executable directly.
    """
    env = dict(os.environ if environment is None else environment)
    executable = sys.executable
    if os.name == "nt" and not getattr(sys, "frozen", False) and sys.prefix != sys.base_prefix:
        base = getattr(sys, "_base_executable", None)
        if not base or not os.path.isabs(base):
            raise OSError("Native virtual environment interpreter is unavailable")
        if os.path.normcase(os.path.abspath(base)) != os.path.normcase(os.path.abspath(executable)):
            env = {key: value for key, value in env.items() if key.upper() != "__PYVENV_LAUNCHER__"}
            env["__PYVENV_LAUNCHER__"] = executable
            executable = base
    return [executable, *arguments], env
