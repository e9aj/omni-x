"""Bounded parent-side provider broker for a future verified LPAC channel.

No production route calls this module. The gate stays closed until the actual
worker, IPC, cancellation and isolation boundaries have packaged evidence.
The child can request one parent-selected operation and cannot supply provider
settings, credentials, prompts, tools, URLs or executable instructions.
"""
from __future__ import annotations

import hmac
import json
import math
import os
import secrets
import sys
import threading
import time
from dataclasses import asdict, fields
from pathlib import Path
from typing import Callable

from .config import Settings
from .providers import PROVIDERS

_BROKERED_LPAC_PROVIDER_ENABLED = False
_MAX_REQUEST = 16_000_000
_MAX_FRAME = 512
_MAX_RESPONSE = 16_000_000
_MAX_DELTAS = 8_000_000


class ProviderBrokerError(RuntimeError):
    """A fixed, non-sensitive broker failure."""


class _CombinedCancellation:
    """Expose caller cancellation and broker revocation to the owned transport."""

    def __init__(self, caller, revoked: threading.Event):
        self._caller = caller
        self._revoked = revoked

    def is_set(self) -> bool:
        return self._revoked.is_set() or not _BROKERED_LPAC_PROVIDER_ENABLED or self._caller.is_set()


def _json_bytes(value: object) -> bytes:
    try:
        return json.dumps(value, ensure_ascii=True, allow_nan=False, sort_keys=True,
                          separators=(",", ":")).encode("ascii")
    except (ValueError, TypeError, RecursionError, OverflowError):
        raise ProviderBrokerError("Provider broker data is invalid") from None


def _unique_fields(pairs: list[tuple[str, object]]) -> dict:
    value = {}
    for key, item in pairs:
        if key in value:
            raise ProviderBrokerError("Provider broker frame is invalid")
        value[key] = item
    return value


def _request_frame(frame: bytes) -> str:
    if type(frame) is not bytes or not 1 < len(frame) <= _MAX_FRAME or not frame.endswith(b"\n") or b"\n" in frame[:-1]:
        raise ProviderBrokerError("Provider broker frame is invalid")
    try:
        value = json.loads(frame, object_pairs_hook=_unique_fields)
    except (ValueError, UnicodeError, RecursionError):
        raise ProviderBrokerError("Provider broker frame is invalid") from None
    if (not isinstance(value, dict) or set(value) != {"type", "request_id"}
            or value["type"] != "provider_request" or not isinstance(value["request_id"], str)
            or len(value["request_id"]) != 43 or not value["request_id"].isascii()):
        raise ProviderBrokerError("Provider broker frame is invalid")
    return value["request_id"]


class LpacProviderBroker:
    """One immutable request bound to one owned worker channel, never reusable.

    The caller must bind this object to the exact verified worker's private
    pipe. ``admit`` must recheck current routing, free/spend and permission
    policy. ``send_frame`` must be a bounded, cancellable IPC writer.
    """

    def __init__(self, settings: Settings, messages: list[dict], tools: list[dict] | None,
                 parameters: dict | None, stream: bool, plan_account_id: str | None,
                 admit: Callable[[dict], bool]):
        if not _BROKERED_LPAC_PROVIDER_ENABLED:
            raise ProviderBrokerError("LPAC provider broker is disabled")
        if (not isinstance(settings, Settings) or not isinstance(settings.provider, str) or settings.provider not in PROVIDERS
                or not isinstance(messages, list) or not messages or any(not isinstance(item, dict) for item in messages)
                or tools is not None and (not isinstance(tools, list) or any(not isinstance(item, dict) for item in tools))
                or parameters is not None and not isinstance(parameters, dict) or type(stream) is not bool
                or not callable(admit)):
            raise ProviderBrokerError("Provider broker request is invalid")
        if plan_account_id is not None and (settings.provider != "chatgpt" or not isinstance(plan_account_id, str)
                or not plan_account_id.startswith("oaiapp_") or not 8 <= len(plan_account_id) <= 256
                or any(not (char.isascii() and (char.isalnum() or char in "_-")) for char in plan_account_id)):
            raise ProviderBrokerError("Provider broker request is invalid")
        self._payload = _json_bytes({"settings": asdict(settings), "messages": messages, "tools": tools,
                                    "parameters": parameters, "stream": stream, "plan_account_id": plan_account_id})
        if len(self._payload) > _MAX_REQUEST:
            raise ProviderBrokerError("Provider broker request exceeds the size limit")
        self._id = secrets.token_urlsafe(32)
        self._admit = admit
        self._lock = threading.Lock()
        self._revoked = threading.Event()
        self._used = False

    def request_id(self) -> str:
        """Send this opaque identifier to the exact owned worker only."""
        return self._id

    def revoke(self) -> None:
        # Admission may itself be waiting on policy checks. Revocation must
        # remain observable without acquiring the admission lock.
        self._revoked.set()

    def dispatch(self, frame: bytes, send_frame: Callable[[bytes], None], *, cancel_event,
                 deadline: float, on_delta=None, trusted_transport=None) -> dict:
        """Dispatch through OMNI-X's existing owned, cancellable provider process.

        The returned result is the trusted transport's result. Child output is
        never accepted as a model result or as authority to execute a tool.
        ``trusted_transport`` is for controlled tests or an equivalent trusted
        owned-process transport. It is never supplied by the worker.
        """
        with self._lock:
            if not _BROKERED_LPAC_PROVIDER_ENABLED or self._used or self._revoked.is_set():
                raise ProviderBrokerError("Provider broker request is unavailable")
            self._used = True
            requested_id = _request_frame(frame)
            if not hmac.compare_digest(requested_id, self._id):
                raise ProviderBrokerError("Provider broker request is unavailable")
            if (type(deadline) not in (int, float) or not 0 < deadline <= 1e15 or not math.isfinite(deadline) or time.monotonic() >= deadline
                    or not callable(getattr(cancel_event, "is_set", None)) or cancel_event.is_set() or not callable(send_frame)):
                raise ProviderBrokerError("Provider broker request is cancelled or expired")
            try:
                admitted = self._admit(json.loads(self._payload)) is True
            except Exception:
                admitted = False
            if not admitted:
                raise ProviderBrokerError("Provider broker request was not authorised")

        cancel_event = _CombinedCancellation(cancel_event, self._revoked)
        payload = json.loads(self._payload)
        # Only the existing trusted transport obtains credentials and performs
        # network I/O. Keep its process ownership, deadline and cancellation.
        if trusted_transport is None:
            from .provider_process import execute_provider
            trusted_transport = execute_provider
        delta_bytes = 0

        def emit(value: dict) -> None:
            data = _json_bytes(value) + b"\n"
            if len(data) > _MAX_RESPONSE or cancel_event.is_set() or time.monotonic() >= deadline:
                raise ProviderBrokerError("Provider broker response is unavailable")
            send_frame(data)

        def delta(text: str) -> None:
            nonlocal delta_bytes
            if not isinstance(text, str):
                raise ProviderBrokerError("Provider broker response is invalid")
            delta_bytes += len(text.encode("utf-8"))
            if delta_bytes > _MAX_DELTAS:
                raise ProviderBrokerError("Provider broker response exceeds the size limit")
            emit({"type": "delta", "text": text})
            if on_delta:
                on_delta(text)

        try:
            if cancel_event.is_set() or time.monotonic() >= deadline:
                raise ProviderBrokerError("Provider broker request is cancelled or expired")
            result = trusted_transport(Settings(**payload["settings"]), payload["messages"], payload["tools"],
                payload["parameters"], delta if payload["stream"] else None, cancel_event,
                deadline=deadline, plan_account_id=payload["plan_account_id"])
            if not isinstance(result, dict):
                raise ProviderBrokerError("Provider broker response is invalid")
            emit({"type": "result", "result": result})
            return result
        except Exception as exc:
            # Never send provider exception text, credentials or request data to
            # the child. An ambiguous call is never retried by this broker.
            from .provider_process import ProviderCleanupError
            if isinstance(exc, ProviderCleanupError):
                raise
            if cancel_event.is_set():
                raise RuntimeError("Task cancelled") from None
            if time.monotonic() >= deadline:
                raise RuntimeError("Task timeout exceeded") from None
            raise ProviderBrokerError("Provider broker transport failed; request was not retried") from None


def _owned_lpac_handshake(request_id: str, cancel_event, deadline: float) -> bytes:
    """Exchange an opaque ID only with one owned, verified LPAC process."""
    if os.name != "nt" or not getattr(sys, "frozen", False):
        raise ProviderBrokerError("Packaged Windows provider isolation is unavailable")
    import msvcrt
    from .bounded_worker_pipes import exchange_owned_pipes
    from .process_identity import current_windows_creation_time
    from .windows_lpac_worker import LpacWorker

    executable = Path(sys.executable)
    if executable.name.casefold() != "omnix-backend.exe" or not (executable.parent / "_internal").is_dir():
        raise ProviderBrokerError("Packaged Windows provider isolation is unavailable")
    opened: set[int] = set()

    def pipe():
        pair = os.pipe()
        opened.update(pair)
        return pair

    def close(fd):
        if fd in opened:
            os.close(fd)
            opened.remove(fd)

    try:
        child_in, parent_in = pipe()
        parent_out, child_out = pipe()
        parent_err, child_err = pipe()
        for fd in (child_in, child_out, child_err):
            os.set_inheritable(fd, True)
        handles = tuple(msvcrt.get_osfhandle(fd) for fd in (child_in, child_out, child_err))
        with LpacWorker(executable, ("--provider-broker-worker",), ipc_handles=handles,
                        stage_bundle=True, parent_watch=True, product_runtime=True) as worker:
            for fd in (child_in, child_out, child_err):
                close(fd)
            if not worker.parent_watch_handle:
                raise ProviderBrokerError("Provider broker parent supervision is unavailable")
            request = _json_bytes({"type": "broker_start", "request_id": request_id,
                "parent_pid": os.getpid(), "parent_created": current_windows_creation_time(),
                "parent_watch_handle": worker.parent_watch_handle}) + b"\n"
            for fd in (parent_in, parent_out, parent_err):
                opened.remove(fd)
            return exchange_owned_pipes(worker, request, parent_in, parent_out, parent_err,
                                        timeout=30, cancel_event=cancel_event, deadline=deadline)
    finally:
        for fd in tuple(opened):
            close(fd)


def execute_brokered_lpac_provider(settings: Settings, messages: list[dict], tools: list[dict] | None,
                                   parameters: dict | None, on_delta, cancel_event, *, deadline: float,
                                   plan_account_id: str | None, admit: Callable[[dict], bool]) -> dict:
    """Gated future route; the trusted owned provider transport remains authoritative.

    The LPAC worker receives only an opaque handshake. It never sees credentials,
    prompts, tools or provider output. No current caller routes here.
    """
    lease = LpacProviderBroker(settings, messages, tools, parameters, on_delta is not None, plan_account_id, admit)
    if (not callable(getattr(cancel_event, "is_set", None)) or type(deadline) not in (int, float)
            or not 0 < deadline <= 1e15 or not math.isfinite(deadline)):
        raise ProviderBrokerError("Provider broker cancellation or deadline is invalid")
    if cancel_event.is_set():
        raise RuntimeError("Task cancelled")
    if time.monotonic() >= deadline:
        raise RuntimeError("Task timeout exceeded")
    try:
        frame = _owned_lpac_handshake(lease.request_id(), cancel_event, deadline)
        # The worker has exited and its owned resources are closed before any
        # provider call. Discard wire-format frames; only the trusted transport
        # supplies the returned result and streaming callbacks.
        return lease.dispatch(frame, lambda _frame: None, cancel_event=cancel_event,
                              deadline=deadline, on_delta=on_delta)
    finally:
        lease.revoke()
