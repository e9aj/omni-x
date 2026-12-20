"""Cancellable, bounded subprocess boundary for a single provider request."""
from __future__ import annotations

import json
import os
import queue
import signal
import subprocess
import sys
import threading
import time
from dataclasses import asdict, fields
from typing import Any

from .config import Settings
from .process_isolation import OwnedProcessJob
from .python_process import python_command
from .providers import PROVIDERS, ProviderError
from .secrets import get_secret

_MAX_MESSAGE = 16_000_000
_ENV_KEYS = {
    "PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "COMSPEC", "TEMP", "TMP",
    "HOME", "USERPROFILE", "HOMEDRIVE", "HOMEPATH", "APPDATA", "LOCALAPPDATA",
    "XDG_DATA_HOME", "XDG_CONFIG_HOME", "PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV",
    "SSL_CERT_FILE", "SSL_CERT_DIR",
    "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "ALL_PROXY",
}
_DEVELOPMENT_PYTHON_ENV_KEYS = {"PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV"}


class ProviderCleanupError(ProviderError):
    """A worker could not be conclusively terminated; do not retry elsewhere."""


def _worker_environment(settings: Settings) -> dict[str, str]:
    frozen = bool(getattr(sys, "frozen", False))
    return {key: value for key, value in os.environ.items()
            if (key.upper() in _ENV_KEYS
                and (not frozen or key.upper() not in _DEVELOPMENT_PYTHON_ENV_KEYS))
            or (settings.provider == "chatgpt" and key.upper() == "OMNIX_DATA_DIR")
            or (settings.provider == "chatgpt" and os.name != "nt" and key.upper() == "OMNIX_MASTER_KEY")
            or (frozen and key.startswith("_PYI_"))}


def _stop_worker(process: subprocess.Popen) -> bool:
    """Terminate only the still-owned worker and its process tree."""
    if process.poll() is not None:
        return True
    tree_stopped = False
    try:
        if os.name == "nt":
            system_root = os.environ.get("SystemRoot")
            if not system_root:
                raise OSError("Windows system directory unavailable")
            taskkill = os.path.join(system_root, "System32", "taskkill.exe")
            result = subprocess.run([taskkill, "/PID", str(process.pid), "/T", "/F"],
                                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                    timeout=5, check=False, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            tree_stopped = result.returncode == 0
        else:
            os.killpg(process.pid, signal.SIGKILL)
            tree_stopped = True
    except (OSError, subprocess.SubprocessError):
        pass
    if not tree_stopped and process.poll() is not None:
        # It may have exited normally while the scoped termination was starting.
        tree_stopped = True
    if process.poll() is None:
        try:
            process.kill()
        except OSError:
            pass
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        return False
    return tree_stopped


def execute_provider(settings: Settings, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None,
                     parameters: dict[str, Any] | None, on_delta, cancel_event, *, deadline: float | None = None,
                     plan_account_id: str | None = None, plan_usage_authorized: bool = False) -> dict[str, Any]:
    """Run network I/O in an owned child so cancellation can stop blocked reads."""
    if cancel_event is not None and cancel_event.is_set():
        raise RuntimeError("Task cancelled")
    if deadline is not None and time.monotonic() >= deadline:
        raise RuntimeError("Task timeout exceeded")
    try:
        provider = PROVIDERS.get(settings.provider)
        if provider is None:
            raise ProviderError("Provider route is invalid")
        if provider.kind == "chatgpt" and (settings.mode == "FREE" or plan_usage_authorized is not True):
            raise ProviderError("ChatGPT plan inference requires request-level financial authorisation and is blocked in Strict Free mode")
        try:
            credential = (None if provider.kind == "chatgpt" or provider.name == "nemotron-local" else
                          get_secret(provider.key_name) or os.environ.get(provider.key_name))
        except (OSError, RuntimeError, ValueError) as exc:
            raise ProviderError("Provider credential is unavailable") from exc
        core_fields = {field.name for field in fields(Settings)}
        core_settings = {key: value for key, value in asdict(settings).items() if key in core_fields}
        if plan_account_id is not None and (settings.provider != "chatgpt"
                or not isinstance(plan_account_id, str) or not plan_account_id.startswith("oaiapp_")
                or not 8 <= len(plan_account_id) <= 256
                or any(not (char.isascii() and (char.isalnum() or char in "_-")) for char in plan_account_id)):
            raise ProviderError("ChatGPT account selection is invalid")
        parent_created = None
        if os.name == "nt":
            from .process_identity import current_windows_creation_time
            parent_created = current_windows_creation_time()
        payload = json.dumps({"parent_pid": os.getpid(), "parent_created": parent_created,
                              "settings": core_settings, "messages": messages, "tools": tools,
                              "parameters": parameters, "stream": on_delta is not None,
                              "plan_account_id": plan_account_id,
                              "plan_usage_authorized": plan_usage_authorized is True,
                              "credential": credential}, ensure_ascii=True).encode() + b"\n"
        timeout = max(1.0, float(settings.agent_execution_timeout_seconds))
    except (OSError, TypeError, ValueError) as exc:
        raise ProviderError("Provider request is invalid") from exc
    if len(payload) > _MAX_MESSAGE:
        raise ProviderError("Provider request exceeded size limit")
    try:
        environment = _worker_environment(settings)
        if getattr(sys, "frozen", False):
            command = [sys.executable, "--provider-worker"]
        else:
            command, environment = python_command(["-m", "omnix.provider_worker"], environment)
        process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                   env=environment,
                                   creationflags=(getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
                                                  | (0x00000004 if os.name == "nt" else 0)),  # CREATE_SUSPENDED
                                   start_new_session=(os.name != "nt"))
    except OSError as exc:
        raise ProviderError("Provider worker could not start") from exc
    job = None
    if os.name == "nt":
        try:
            job = OwnedProcessJob(process, max_processes=1, require_native_handle=True)
            job.resume()
        except Exception as exc:
            if job is not None:
                try:
                    job.close()
                except Exception:
                    pass  # Still attempt owned-process termination below.
            if not _stop_worker(process):
                raise ProviderCleanupError("Provider worker cleanup could not be verified") from exc
            raise ProviderError("Provider worker process containment unavailable") from exc
    stopped = threading.Event()
    writer_failed = threading.Event()
    events: queue.Queue[dict | None] = queue.Queue(maxsize=8)

    def put_event(event: dict | None) -> None:
        while not stopped.is_set():
            try:
                events.put(event, timeout=0.1)
                return
            except queue.Full:
                continue

    def write_request() -> None:
        try:
            assert process.stdin is not None
            process.stdin.write(payload)
            process.stdin.close()
        except (OSError, ValueError):
            writer_failed.set()

    def read_events() -> None:
        try:
            assert process.stdout is not None
            while not stopped.is_set():
                line = process.stdout.readline(_MAX_MESSAGE + 1)
                if not line:
                    break
                if len(line) > _MAX_MESSAGE or not line.endswith(b"\n"):
                    put_event({"type": "error", "error": "Provider worker response exceeded size limit"})
                    return
                try:
                    event = json.loads(line)
                    if not isinstance(event, dict):
                        raise ValueError("invalid event")
                except (ValueError, TypeError):
                    put_event({"type": "error", "error": "Provider worker returned invalid data"})
                    return
                put_event(event)
        except (OSError, ValueError):
            pass
        finally:
            put_event(None)

    writer = threading.Thread(target=write_request, daemon=True)
    reader = threading.Thread(target=read_events, daemon=True)
    writer_started = reader_started = False
    try:
        writer.start()
        writer_started = True
        reader.start()
        reader_started = True
        worker_deadline = time.monotonic() + timeout
        while True:
            if cancel_event is not None and cancel_event.is_set():
                raise RuntimeError("Task cancelled")
            if writer_failed.is_set():
                raise ProviderError("Provider worker could not receive the request")
            now = time.monotonic()
            if deadline is not None and now >= deadline:
                raise RuntimeError("Task timeout exceeded")
            if now >= worker_deadline:
                raise ProviderError("Provider worker timed out")
            try:
                event = events.get(timeout=0.1)
            except queue.Empty:
                continue
            if event is None:
                raise ProviderError("Provider worker ended before completing")
            if event.get("type") == "delta":
                text = event.get("text")
                if not isinstance(text, str):
                    raise ProviderError("Provider worker returned invalid data")
                if on_delta:
                    on_delta(text)
            elif event.get("type") == "result" and isinstance(event.get("result"), dict):
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    pass
                return event["result"]
            elif event.get("type") == "error":
                message = event.get("error")
                raise ProviderError(message[:500] if isinstance(message, str) else "Provider worker failed")
            else:
                raise ProviderError("Provider worker returned invalid data")
    finally:
        stopped.set()
        job_closed = True
        if job is not None:
            try:
                job.close()
            except Exception:
                job_closed = False
        cleanup_ok = _stop_worker(process) and job_closed
        if writer_started:
            writer.join(timeout=2)
        if reader_started:
            reader.join(timeout=2)
        if (writer_started and writer.is_alive()) or (reader_started and reader.is_alive()):
            cleanup_ok = False
        for pipe, thread in ((process.stdin, writer), (process.stdout, reader)):
            if pipe and not pipe.closed and not thread.is_alive():
                try:
                    pipe.close()
                except OSError:
                    pass
        if not cleanup_ok:
            raise ProviderCleanupError("Provider worker cleanup could not be verified")
