"""Isolated provider I/O; the parent retains routing, tools and persistence."""
from __future__ import annotations

import json
import sys

from .config import Settings
from .providers import ModelClient, ProviderError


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
        settings = Settings(**request["settings"])
        client = ModelClient(settings)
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
