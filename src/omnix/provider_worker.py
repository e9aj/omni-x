"""Isolated provider I/O; the parent retains routing, tools and persistence."""
from __future__ import annotations

import json
import sys

from .config import Settings
from .providers import ModelClient, ProviderError


def _watch_parent(parent_pid: int, parent_created: int | None, parent_watch_handle: int | None = None) -> None:
    """Translate the shared watchdog failure into the provider's existing error."""
    from .worker_parent_watch import ParentWatchError, watch_parent
    try:
        watch_parent(parent_pid, parent_created, parent_watch_handle)
    except ParentWatchError:
        raise ProviderError("Provider worker parent is unavailable") from None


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
        client = ModelClient(settings, plan_account_id=plan_account_id, plan_usage_authorized=request.get("plan_usage_authorized") is True,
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
