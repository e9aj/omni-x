"""Isolated provider I/O; the parent retains routing, tools and persistence."""
from __future__ import annotations

import json
import os
import sys
import threading
import time

from .config import Settings
from .providers import ModelClient, ProviderError


def _watch_parent(parent_pid: int, parent_created: int | None, parent_watch_handle: int | None = None) -> None:
    """Exit this worker if its owning runtime process disappears."""
    if type(parent_pid) is not int or parent_pid <= 0 or os.getppid() != parent_pid:
        raise ProviderError("Provider worker parent is unavailable")
    if parent_watch_handle is not None:
        if os.name != "nt":
            raise ProviderError("Provider worker parent is unavailable")
        from .process_identity import verified_windows_parent_watch
        try:
            wait, close = verified_windows_parent_watch(parent_watch_handle, parent_pid, parent_created)
        except (OSError, ValueError, TypeError):
            raise ProviderError("Provider worker parent is unavailable") from None
        def watch_handle() -> None:
            try:
                wait()
            finally:
                close()
                os._exit(1)
        try:
            threading.Thread(target=watch_handle, name="omnix-parent-watch", daemon=True).start()
        except Exception:
            close()
            raise ProviderError("Provider worker parent is unavailable") from None
        return
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        from .process_identity import windows_creation_time
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel.WaitForSingleObject.restype = wintypes.DWORD
        handle = kernel.OpenProcess(0x00101000, False, parent_pid)  # SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            raise ProviderError("Provider worker parent is unavailable")
        try:
            if not isinstance(parent_created, int) or windows_creation_time(handle) != parent_created:
                raise ProviderError("Provider worker parent is unavailable")
        except (OSError, ProviderError):
            kernel.CloseHandle.argtypes = [wintypes.HANDLE]
            kernel.CloseHandle(handle)
            raise ProviderError("Provider worker parent is unavailable") from None
        def watch() -> None:
            kernel.WaitForSingleObject(handle, 0xFFFFFFFF)
            os._exit(1)
    else:
        def watch() -> None:
            while os.getppid() == parent_pid:
                time.sleep(0.2)
            os._exit(1)
    threading.Thread(target=watch, name="omnix-parent-watch", daemon=True).start()


def worker_main() -> int:
    """Read one request from stdin and emit bounded JSON lines on stdout."""
    def emit(value: dict) -> None:
        sys.stdout.write(json.dumps(value, ensure_ascii=True, separators=(",", ":")) + "\n")
        sys.stdout.flush()

    try:
        raw = sys.stdin.buffer.readline(16_000_001)
        if not raw.endswith(b"\n") or len(raw) > 16_000_000:
            raise ProviderError("Provider request exceeded size limit")
        request = json.loads(raw)
        if "parent_watch_handle" in request:
            if request["parent_watch_handle"] is None:
                raise ProviderError("Provider worker parent is unavailable")
            _watch_parent(request["parent_pid"], request.get("parent_created"), request["parent_watch_handle"])
        else:
            _watch_parent(request["parent_pid"], request.get("parent_created"))
        settings = Settings(**request["settings"])
        plan_account_id = request.get("plan_account_id")
        if plan_account_id is not None and (settings.provider != "chatgpt"
                or not isinstance(plan_account_id, str) or not plan_account_id.startswith("oaiapp_")
                or not 8 <= len(plan_account_id) <= 256
                or any(not (char.isascii() and (char.isalnum() or char in "_-")) for char in plan_account_id)):
            raise ProviderError("ChatGPT account selection is invalid")
        if "credential" not in request:
            raise ProviderError("Provider request is invalid")
        client = ModelClient(settings, plan_account_id=plan_account_id,
                             credential_override=request["credential"])
        if request.get("stream"):
            result = client.stream(request["messages"], request.get("tools"), request.get("parameters"),
                                   lambda text: emit({"type": "delta", "text": text}))
        else:
            result = client.complete(request["messages"], request.get("tools"), request.get("parameters"))
        emit({"type": "result", "result": result})
        return 0
    except ProviderError as exc:
        # ModelClient errors are deliberately redacted and contain no response body.
        emit({"type": "error", "error": str(exc)})
        return 1
    except Exception:
        emit({"type": "error", "error": "Provider worker failed"})
        return 1


if __name__ == "__main__":
    raise SystemExit(worker_main())
