from __future__ import annotations

import json
import inspect
import os
import subprocess
import re
import shutil
import tempfile
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any, Callable

from .hermes_browser import HermesBrowserAdapter
from .native_browser import inspect_html, inspect_html_outline, inspect_html_forms
from .public_page import fetch_public_html
from .process_control import terminate_process_tree, wait_owned_process
from .process_isolation import OwnedProcessJob
from .search_index import SearchTextCache


class PermissionDenied(RuntimeError):
    pass


def _command_environment(profile_dir: str | None = None) -> dict[str, str]:
    """Pass a minimal non-secret environment to approved shell commands."""
    blocked_fragments = ("API_KEY", "TOKEN", "SECRET", "PASSWORD", "PRIVATE_KEY", "MASTER_KEY", "COOKIE")
    environment = {
        key: value for key, value in os.environ.items()
        if not any(fragment in key.upper() for fragment in blocked_fragments)
        and key.upper() not in {"OMNIX_IPC_TOKEN", "OPENAI_API_KEY", "ANTHROPIC_API_KEY"}
    }
    if profile_dir:
        profile = os.path.abspath(profile_dir)
        # Keep libraries that consult conventional profile variables inside a
        # disposable directory. This complements, but does not replace, an OS
        # sandbox or restricted token.
        environment.update({
            "HOME": profile,
            "USERPROFILE": profile,
            "APPDATA": os.path.join(profile, "AppData", "Roaming"),
            "LOCALAPPDATA": os.path.join(profile, "AppData", "Local"),
            "XDG_CONFIG_HOME": os.path.join(profile, "config"),
            "XDG_DATA_HOME": os.path.join(profile, "data"),
            "XDG_CACHE_HOME": os.path.join(profile, "cache"),
        })
    return environment


def _contains_network_command(command: str) -> bool:
    """Deny common direct network utilities from the shell capability."""
    return bool(re.search(
        r"(?i)(^|[\s;&|])(curl|wget|Invoke-WebRequest|Invoke-RestMethod|Start-BitsTransfer|bitsadmin|certutil\s+-urlcache|ssh|scp|sftp|ftp|telnet|nc|netcat)(?:\.exe)?(?:[\s;&|]|$)",
        command,
    ))


def _contains_secret_reference(command: str) -> bool:
    """Reject common secret references before they reach process arguments."""
    patterns = (
        r"(?i)(?:api[_-]?key|access[_-]?token|refresh[_-]?token|password|secret|private[_-]?key)\s*=",
        r"(?i)(?:%|\$\{?)(?:[A-Z0-9_]*(?:API[_-]?KEY|TOKEN|PASSWORD|SECRET|PRIVATE[_-]?KEY))[\}]?",
    )
    return any(re.search(pattern, command) for pattern in patterns)


def call_with_optional_deadline(callback, *args, deadline=None):
    """Pass a deadline only to callbacks that explicitly accept it."""
    try:
        inspect.signature(callback).bind(*args, deadline=deadline)
    except (TypeError, ValueError):
        return callback(*args)
    return callback(*args, deadline=deadline)


class _TaskStopSignal:
    def __init__(self, registry):
        self.registry = registry

    def is_set(self) -> bool:
        return (self.registry.cancel_event.is_set() or
                (self.registry.deadline is not None and time.monotonic() >= self.registry.deadline))


class ToolRegistry:
    def __init__(self, workspace: Path | None = None, approver: Callable[[str], bool] | None = None, cancel_event=None, delegate_handler: Callable[..., str] | None = None):
        self.workspace = (workspace or Path.cwd()).resolve()
        self.approver = approver or (lambda _: False)
        self.cancel_event = cancel_event or threading.Event()
        self.deadline: float | None = None
        self._stop_signal = _TaskStopSignal(self)
        self.delegate_handler = delegate_handler
        self.policy_guard: Callable[[], bool] | None = None
        self._active: set[subprocess.Popen] = set()
        self._active_lock = threading.Lock()
        self._search_text_cache = SearchTextCache()
        self.tools: dict[str, Callable[..., str]] = {"read_file": self.read_file, "list_directory": self.list_directory, "search_text": self.search_text, "write_file": self.write_file, "run_command": self.run_command}
        self.tools["inspect_local_html"] = self.inspect_local_html
        self.tools["inspect_local_html_outline"] = self.inspect_local_html_outline
        self.tools["inspect_local_html_forms"] = self.inspect_local_html_forms
        self.tools["fetch_public_html"] = self.fetch_public_html
        if os.name == "nt":
            self.tools.pop("run_command", None)
        self.browser = HermesBrowserAdapter(approver=self._approve_active, cancel_event=self._stop_signal)
        if self.browser.available:
            self.tools["browser_exec"] = self.browser_exec
            self.tools["browser_shutdown"] = self.browser_shutdown
        if self.delegate_handler:
            self.tools["delegate_task"] = self.delegate_task

    def schemas(self) -> list[dict[str, Any]]:
        return [{"type": "function", "function": {"name": name, "description": getattr(fn, "description", "OMNI-X tool"), "parameters": getattr(fn, "parameters", {"type": "object", "properties": {}})}} for name, fn in self.tools.items()]

    def call(self, name: str, arguments: dict[str, Any]) -> str:
        if name not in self.tools:
            return f"Tool error: unknown tool {name}"
        try:
            if self.policy_guard is not None and not self.policy_guard():
                raise PermissionDenied("tool policy no longer permits this action")
            self._validate(name, arguments)
            return self.tools[name](**arguments)
        except (OSError, ValueError, TypeError, PermissionDenied, subprocess.SubprocessError) as exc:
            return f"Tool error: {exc}"

    def _validate(self, name: str, arguments: dict[str, Any]) -> None:
        if not isinstance(arguments, dict):
            raise ValueError("tool arguments must be a JSON object")
        schema = getattr(self.tools[name], "parameters", {})
        properties = schema.get("properties", {})
        missing = [key for key in schema.get("required", []) if key not in arguments]
        unknown = [key for key in arguments if key not in properties]
        if missing or unknown:
            raise ValueError(f"invalid arguments for {name}: missing={missing}, unknown={unknown}")
        for key, value in arguments.items():
            expected = properties.get(key, {}).get("type")
            if expected == "string" and not isinstance(value, str):
                raise ValueError(f"argument {key} must be a string")
            if expected == "integer" and (not isinstance(value, int) or isinstance(value, bool)):
                raise ValueError(f"argument {key} must be an integer")

    def normalize_arguments(self, name: str, arguments: Any) -> dict[str, Any]:
        if isinstance(arguments, dict):
            return arguments
        if isinstance(arguments, list):
            properties = list(getattr(self.tools[name], "parameters", {}).get("properties", {}))
            if len(arguments) > len(properties):
                raise ValueError(f"too many positional arguments for {name}")
            return dict(zip(properties, arguments))
        raise ValueError("tool arguments must be an object or supported positional list")

    def _inside(self, raw: str) -> Path:
        path = (self.workspace / raw).resolve() if not Path(raw).is_absolute() else Path(raw).resolve()
        if path != self.workspace and self.workspace not in path.parents:
            raise PermissionDenied("path is outside the configured workspace")
        return path

    def set_deadline(self, deadline: float) -> None:
        self.deadline = deadline

    def _check_active(self) -> None:
        if self.cancel_event.is_set():
            raise RuntimeError("Task cancelled")
        if self.deadline is not None and time.monotonic() >= self.deadline:
            raise RuntimeError("Task timeout exceeded")

    def _approve_active(self, action: str) -> bool:
        self._check_active()
        if self.policy_guard is not None and not self.policy_guard():
            return False
        approved = call_with_optional_deadline(self.approver, action, deadline=self.deadline)
        self._check_active()
        if self.policy_guard is not None and not self.policy_guard():
            return False
        return approved

    def read_file(self, path: str) -> str:
        return self._inside(path).read_text(encoding="utf-8")[:100_000]

    def inspect_local_html(self, path: str) -> str:
        """Extract local HTML text without executing code or making requests."""
        self._check_active()
        return inspect_html(self._inside(path), self.workspace)

    def inspect_local_html_outline(self, path: str) -> str:
        """Extract heading and link labels from local HTML without opening links."""
        self._check_active()
        return inspect_html_outline(self._inside(path), self.workspace)

    def inspect_local_html_forms(self, path: str) -> str:
        """Describe local form controls without reading values or submitting."""
        self._check_active()
        return inspect_html_forms(self._inside(path), self.workspace)

    def fetch_public_html(self, url: str) -> str:
        """Fetch one approved public HTTPS page as untrusted text."""
        self._check_active()
        result = fetch_public_html(url, self._approve_active)
        self._check_active()
        return result

    def list_directory(self, path: str = ".") -> str:
        return json.dumps(sorted(p.name for p in self._inside(path).iterdir()))

    def search_text(self, pattern: str, path: str = ".") -> str:
        root = self._inside(path)
        matches = []
        needle = pattern.lower()
        for file in root.rglob("*"):
            self._check_active()
            # A file entry can be a symlink to content outside the workspace.
            # Do not follow links while collecting search results.
            resolved = file.resolve()
            if (not file.is_symlink() and self.workspace in resolved.parents
                    and file.is_file() and file.stat().st_size < 2_000_000):
                try:
                    # Re-read the exact current bytes on every search. The
                    # cache only reuses results for the same bytes and query.
                    with file.open("rb") as source:
                        raw = source.read(2_000_000)
                        if source.read(1):
                            continue
                    for number, line in self._search_text_cache.matches(raw, needle):
                        matches.append(f"{file.relative_to(self.workspace)}:{number}:{line}")
                        if len(matches) >= 200:
                            return "\n".join(matches)
                except UnicodeDecodeError:
                    continue
        return "\n".join(matches) or "No matches."

    def write_file(self, path: str, content: str) -> str:
        target = self._inside(path)
        if not self._approve_active(f"write {target}"):
            raise PermissionDenied("write requires explicit approval")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return f"Wrote {target.relative_to(self.workspace)}"

    def run_command(self, command: str) -> str:
        if os.name == "nt":
            raise PermissionDenied("command execution is unavailable until Windows sandbox isolation is verified")
        dangerous = re.compile(r"(^|[;&|])(\s*)(rm\s+-rf|del\s+/s|format\s+|shutdown\s|git\s+reset\s+--hard|remove-item\s+-recurse)", re.IGNORECASE)
        if len(command) > 8_000:
            raise PermissionDenied("command is too long")
        if _contains_secret_reference(command):
            raise PermissionDenied("secret references are not allowed in commands")
        if _contains_network_command(command):
            raise PermissionDenied("network commands are unavailable in the shell capability")
        if dangerous.search(command):
            raise PermissionDenied("dangerous command rejected")
        if not self._approve_active(f"run command: {command}"):
            raise PermissionDenied("command execution requires explicit approval")
        flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        # The command is a deliberately explicit, approval-gated tool.  The
        # dangerous-command denylist, workspace cwd, owned-process tracking and
        # cancellation controls are applied before shell execution.
        profile_dir = tempfile.mkdtemp(prefix="omnix-command-profile-")
        try:
            process = subprocess.Popen(command, cwd=self.workspace, shell=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors="replace", env=_command_environment(profile_dir), close_fds=True, creationflags=flags, start_new_session=(os.name != "nt"))  # nosec B602
            job = OwnedProcessJob(process)
            with self._active_lock: self._active.add(process)
        except Exception:
            shutil.rmtree(profile_dir, ignore_errors=True)
            raise
        try:
            # Drain both pipes while the process runs. Waiting for exit before
            # reading can deadlock when a child fills the OS pipe buffer.
            output = [deque(maxlen=21), deque(maxlen=21)]
            def drain(pipe, tail):
                while chunk := pipe.read(1024):
                    tail.append(chunk)
            readers = [threading.Thread(target=drain, args=(pipe, tail), daemon=True)
                       for pipe, tail in zip((process.stdout, process.stderr), output)]
            for reader in readers:
                reader.start()
            termination, stopped = wait_owned_process(process, self._stop_signal, 120)
            for reader in readers:
                reader.join(timeout=10)
            if any(reader.is_alive() for reader in readers):
                raise subprocess.SubprocessError("command output could not be collected")
            if stopped and termination == "termination timed out":
                raise subprocess.SubprocessError("command termination could not be verified")
            if stopped and self.cancel_event.is_set():
                raise RuntimeError("Task cancelled")
            if stopped and self.deadline is not None and time.monotonic() >= self.deadline:
                raise RuntimeError("Task timeout exceeded")
            if stopped:
                raise subprocess.TimeoutExpired(command, 120)
            return ("".join(output[0]) + "".join(output[1]))[-20_000:]
        finally:
            job.close()
            with self._active_lock: self._active.discard(process)
            shutil.rmtree(profile_dir, ignore_errors=True)

    def cancel_active_processes(self) -> None:
        with self._active_lock:
            processes = list(self._active)
        for process in processes:
            terminate_process_tree(process)

    def browser_exec(self, code: str, timeout_s: int = 120) -> str:
        try:
            result = self.browser.execute(code, timeout_s)
        except RuntimeError:
            self._check_active()
            raise
        if result == "Browser error: termination could not be verified":
            raise subprocess.SubprocessError("browser termination could not be verified")
        self._check_active()
        return result

    def browser_shutdown(self) -> str:
        return self.browser.shutdown()

    def delegate_task(self, prompt: str, role: str = "specialist") -> str:
        if not self.delegate_handler:
            raise PermissionDenied("delegation is unavailable in this runtime")
        if not prompt.strip():
            raise ValueError("delegation prompt is required")
        return self.delegate_handler(prompt=prompt, role=role)


ToolRegistry.read_file.parameters = {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}
ToolRegistry.inspect_local_html.parameters = {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}
ToolRegistry.inspect_local_html_outline.description = "Inspect local HTML heading and link labels without network access, script execution, or returning link destinations."
ToolRegistry.inspect_local_html_outline.parameters = {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}
ToolRegistry.inspect_local_html_forms.description = "Describe local HTML form control types without values, endpoints, network access or submission."
ToolRegistry.inspect_local_html_forms.parameters = {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}
ToolRegistry.fetch_public_html.description = "Request approval to fetch one public HTTPS HTML page as untrusted text. No credentials, redirects, scripts or page interactions."
ToolRegistry.fetch_public_html.parameters = {"type": "object", "properties": {"url": {"type": "string"}}, "required": ["url"]}
ToolRegistry.list_directory.parameters = {"type": "object", "properties": {"path": {"type": "string"}}}
ToolRegistry.search_text.parameters = {"type": "object", "properties": {"pattern": {"type": "string"}, "path": {"type": "string"}}, "required": ["pattern"]}
ToolRegistry.write_file.parameters = {"type": "object", "properties": {"path": {"type": "string"}, "content": {"type": "string"}}, "required": ["path", "content"]}
ToolRegistry.run_command.parameters = {"type": "object", "properties": {"command": {"type": "string"}}, "required": ["command"]}
ToolRegistry.browser_exec.parameters = {"type": "object", "properties": {"code": {"type": "string"}, "timeout_s": {"type": "integer"}}, "required": ["code"]}
ToolRegistry.browser_shutdown.parameters = {"type": "object", "properties": {}}
ToolRegistry.delegate_task.parameters = {"type": "object", "properties": {"prompt": {"type": "string"}, "role": {"type": "string"}}, "required": ["prompt"]}
