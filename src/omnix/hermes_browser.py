"""Opt-in bridge to Hermes' real browser_exec implementation.

Hermes browser automation lives in ``tools/browser_use_cli.py`` and depends on
Hermes' browser-harness/CDP lifecycle.  OMNI-X does not recreate that engine:
when the installer-managed Hermes source is present (or
``OMNIX_HERMES_SOURCE`` explicitly points at one), this adapter invokes the
official implementation in a subprocess with the same source checkout on
``PYTHONPATH``. The call remains behind OMNI-X's normal approval gate.
"""

from __future__ import annotations

import os
import subprocess
import sys
import threading
from collections import deque
from pathlib import Path

from .hermes_runtime import hermes_python, installed_hermes_source
from . import restricted_execution
from .process_control import terminate_process_tree, wait_owned_process


class HermesBrowserAdapter:
    def __init__(self, source: Path | None = None, approver=None, cancel_event=None):
        self.source = Path(source).expanduser().resolve() if source else installed_hermes_source()
        self.approver = approver or (lambda _: False)
        self.cancel_event = cancel_event or threading.Event()
        self._active: set[subprocess.Popen] = set()

    @property
    def available(self) -> bool:
        return bool(os.name != "nt" and restricted_execution.restricted_execution_verified()
                    and self.source and (self.source / "tools" / "browser_use_cli.py").exists())

    def execute(self, code: str, timeout_s: int = 120) -> str:
        if not self.available:
            if not self.source or not (self.source / "tools" / "browser_use_cli.py").exists():
                return "Browser unavailable: configure OMNIX_HERMES_SOURCE to an inspected Hermes checkout."
            return "Browser unavailable: verified sandbox isolation is required."
        if not self.approver("browser automation: execute approved Hermes browser task"):
            return "Browser denied: explicit approval required"
        if self.cancel_event.is_set():
            raise RuntimeError("Task cancelled")
        if not isinstance(code, str) or not code.strip():
            return "Browser error: code is required"
        if len(code.encode("utf-8")) > 100_000:
            return "Browser error: code exceeds the size limit"
        env = os.environ.copy()
        env["PYTHONPATH"] = os.pathsep.join(filter(None, [str(self.source), env.get("PYTHONPATH", "")]))
        env["PYTHONIOENCODING"] = "utf-8"
        python = hermes_python() or Path(sys.executable)
        env.setdefault("HERMES_HOME", str(self.source.parent))
        launcher = (
            "from tools.browser_use_cli import browser_exec; "
            "import sys; "
            "print(browser_exec(sys.stdin.read(), timeout_s=int(sys.argv[1])))"
        )
        try:
            process = subprocess.Popen([str(python), "-c", launcher, str(max(1, min(int(timeout_s), 600)))], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace", env=env, creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0), start_new_session=(os.name != "nt"))
            self._active.add(process)
            writer_failed = threading.Event()
            def write_code():
                try:
                    process.stdin.write(code)
                    process.stdin.close()
                except (OSError, ValueError):
                    writer_failed.set()
            writer = threading.Thread(target=write_code, daemon=True)
            writer.start()
            # Drain both pipes while the child runs. Waiting first can deadlock
            # when a verbose browser fills an OS pipe; retain only a bounded tail.
            outputs = [deque(maxlen=21), deque(maxlen=21)]
            def drain(pipe, output):
                while chunk := pipe.read(1024):
                    output.append(chunk)
            readers = [threading.Thread(target=drain, args=(pipe, output), daemon=True)
                       for pipe, output in zip((process.stdout, process.stderr), outputs)]
            for reader in readers:
                reader.start()
            termination, stopped = wait_owned_process(process, self.cancel_event, max(5, min(int(timeout_s) + 15, 615)))
            writer.join(timeout=10)
            for reader in readers:
                reader.join(timeout=10)
            if writer.is_alive() or any(reader.is_alive() for reader in readers):
                raise subprocess.SubprocessError("browser output could not be collected")
            if stopped and termination == "termination timed out":
                return "Browser error: termination could not be verified"
            if stopped and self.cancel_event.is_set():
                return "Browser cancelled; browser stop requested"
            if stopped:
                return "Browser error: timeout; browser stop requested"
            if writer_failed.is_set():
                return "Browser error: code could not be delivered"
            output = ("".join(outputs[0]) + "".join(outputs[1])).strip()
            return output[-20_000:] or "Browser completed without output"
        except (OSError, subprocess.SubprocessError) as exc:
            return f"Browser error: {exc}"
        finally:
            if 'process' in locals(): self._active.discard(process)

    def shutdown(self) -> str:
        """Use Hermes' lifecycle cleanup to close managed browser sessions."""
        if not self.available:
            return "Browser unavailable: verified sandbox isolation is required."
        if not self.approver("browser shutdown: close managed browser sessions"):
            return "Browser shutdown denied: explicit approval required"
        if self.cancel_event.is_set():
            raise RuntimeError("Task cancelled")
        python = hermes_python() or Path(sys.executable)
        env = os.environ.copy()
        env["PYTHONPATH"] = os.pathsep.join(filter(None, [str(self.source), env.get("PYTHONPATH", "")]))
        env.setdefault("HERMES_HOME", str(self.source.parent))
        code = "from tools.browser_session_lifecycle import cleanup_all_browsers; cleanup_all_browsers(); print('Browser sessions shut down')"
        try:
            result = subprocess.run([str(python), "-c", code], capture_output=True, text=True, timeout=30, env=env)
        except (OSError, subprocess.SubprocessError) as exc:
            return f"Browser shutdown error: {exc}"
        return (result.stdout + result.stderr).strip()[-20_000:] or "Browser sessions shut down"
