"""Opaque LPAC provider handshake. This worker has no provider or credential authority."""
from __future__ import annotations

import json
import sys

from .worker_parent_watch import watch_parent


def broker_worker_main() -> int:
    try:
        raw = sys.stdin.buffer.readline(513)
        if not raw.endswith(b"\n") or len(raw) > 512:
            raise ValueError
        def unique(pairs):
            value = {}
            for key, item in pairs:
                if key in value:
                    raise ValueError
                value[key] = item
            return value
        request = json.loads(raw, object_pairs_hook=unique)
        if (not isinstance(request, dict)
                or set(request) != {"type", "request_id", "parent_pid", "parent_created", "parent_watch_handle"}
                or request["type"] != "broker_start" or not isinstance(request["request_id"], str)
                or len(request["request_id"]) != 43
                or any(not (c.isascii() and (c.isalnum() or c in "_-")) for c in request["request_id"])
                or request["parent_watch_handle"] is None):
            raise ValueError
        watch_parent(request["parent_pid"], request["parent_created"], request["parent_watch_handle"])
        # The only authority returned is an opaque identifier already chosen by
        # the parent. No result, settings, prompt or credential is accepted.
        print(json.dumps({"type": "provider_request", "request_id": request["request_id"]},
                         separators=(",", ":")), flush=True)
        return 0
    except Exception:
        print('{"type":"error","error":"Provider broker handshake failed"}', flush=True)
        return 1
