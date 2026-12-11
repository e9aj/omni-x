"""Explicit, DNS-pinned HTTP transport with bounded responses and no redirects."""
from __future__ import annotations

import http.client
import ipaddress
import re
import socket
import ssl
import threading
import time
from urllib.parse import urlsplit


class PinnedTransportError(RuntimeError):
    """A request failed without exposing headers or response content."""


# getaddrinfo is a blocking OS call and cannot reliably be interrupted. A
# bounded number of daemon workers avoids both indefinite caller waits and
# unbounded thread creation if the operating-system resolver is stuck. Slots
# remain occupied until the underlying call really finishes.
_resolver_slots = threading.BoundedSemaphore(4)


def _bounded_getaddrinfo(host: str, port: int, timeout: float, cancel_event=None):
    if not _resolver_slots.acquire(blocking=False):
        raise PinnedTransportError("endpoint resolver busy")
    done = threading.Event()
    result: list = []
    errors: list[BaseException] = []

    def resolve() -> None:
        try:
            result.append(socket.getaddrinfo(host, port, type=socket.SOCK_STREAM))
        except Exception as exc:
            errors.append(exc)
        finally:
            _resolver_slots.release()
            done.set()

    try:
        threading.Thread(target=resolve, name="omnix-dns", daemon=True).start()
    except Exception:
        _resolver_slots.release()
        raise PinnedTransportError("endpoint resolution failed") from None
    deadline = time.monotonic() + timeout
    while not done.is_set():
        if cancel_event is not None and cancel_event.is_set():
            raise PinnedTransportError("request cancelled")
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise PinnedTransportError("endpoint resolution timed out")
        done.wait(min(0.05, remaining))
    if cancel_event is not None and cancel_event.is_set():
        raise PinnedTransportError("request cancelled")
    if errors:
        raise PinnedTransportError("endpoint resolution failed") from None
    return result[0]


class PinnedHTTP:
    """Pin a validated address set per instance; authenticate TLS for the hostname."""

    def __init__(self, endpoint: str, allowed_hosts: tuple[str, ...], timeout: float = 10):
        if not isinstance(endpoint, str) or not 1 <= len(endpoint) <= 2048 or any(ord(c) < 33 or ord(c) == 127 or c == "\\" for c in endpoint):
            raise ValueError("invalid endpoint")
        try:
            parts = urlsplit(endpoint)
            host, port = parts.hostname, parts.port
        except ValueError as exc:
            raise ValueError("invalid endpoint") from exc
        if parts.scheme not in {"http", "https"} or not host or host not in allowed_hosts or parts.username is not None or parts.password is not None or parts.fragment or parts.query or (port is not None and not 1 <= port <= 65535):
            raise PermissionError("endpoint is not permitted")
        if not isinstance(timeout, (int, float)) or isinstance(timeout, bool) or not 0 < timeout <= 300:
            raise ValueError("invalid timeout")
        try:
            numeric = ipaddress.ip_address(host)
        except ValueError:
            numeric = None
        if parts.scheme == "http" and (numeric is None or not numeric.is_loopback):
            raise PermissionError("unencrypted transport requires numeric loopback")
        if numeric is not None and not (numeric.is_loopback or numeric.is_global):
            raise PermissionError("endpoint address is not permitted")
        self.host, self.port, self.scheme = host, port or (443 if parts.scheme == "https" else 80), parts.scheme
        self.path = parts.path or "/"
        self.timeout = float(timeout)
        self._addresses: tuple[tuple[int, str], ...] | None = None
        self._address_lock = threading.Lock()

    def _resolve(self, cancel_event=None) -> tuple[tuple[int, str], ...]:
        try:
            rows = _bounded_getaddrinfo(self.host, self.port, self.timeout, cancel_event)
            addresses = tuple(sorted({(row[0], str(ipaddress.ip_address(row[4][0]))) for row in rows if row[0] in (socket.AF_INET, socket.AF_INET6)}))
        except PinnedTransportError:
            raise
        except (OSError, ValueError) as exc:
            raise PinnedTransportError("endpoint resolution failed") from exc
        if not addresses:
            raise PinnedTransportError("endpoint resolution failed")
        try:
            literal = ipaddress.ip_address(self.host)
        except ValueError:
            literal = None
        if any(not (ipaddress.ip_address(ip).is_global or (literal is not None and literal.is_loopback and ipaddress.ip_address(ip).is_loopback)) for _, ip in addresses):
            raise PermissionError("endpoint resolved to a prohibited address")
        with self._address_lock:
            if self._addresses is None:
                self._addresses = addresses
            elif self._addresses != addresses:
                raise PermissionError("endpoint address changed")
        return addresses

    def request(self, method: str, body: bytes = b"", headers: dict[str, str] | None = None,
                max_bytes: int = 2_000_000, cancel_event=None, on_headers=None) -> tuple[int, bytes]:
        if (method not in {"GET", "POST", "HEAD"} or not isinstance(body, bytes) or len(body) > 2_000_000
                or isinstance(max_bytes, bool) or not isinstance(max_bytes, int) or not 1 <= max_bytes <= 2_000_000
                or (on_headers is not None and not callable(on_headers))):
            raise ValueError("invalid request")
        supplied = dict(headers or {})
        if any(not isinstance(k, str) or not isinstance(v, str) or re.fullmatch(r"[!#$%&'*+.^_`|~0-9A-Za-z-]+", k) is None or k.lower() in {"host", "connection", "content-length", "transfer-encoding", "proxy-authorization"} or any(c in v for c in "\r\n") for k, v in supplied.items()):
            raise ValueError("invalid request headers")
        if cancel_event is not None and cancel_event.is_set():
            raise PinnedTransportError("request cancelled")
        addresses = self._resolve(cancel_event)
        if cancel_event is not None and cancel_event.is_set():
            raise PinnedTransportError("request cancelled")
        family, ip = addresses[0]
        sock = socket.socket(family, socket.SOCK_STREAM)
        connection = http.client.HTTPConnection(self.host, self.port, timeout=self.timeout)
        # Socket idle timeouts alone can be defeated by a slow stream of bytes.
        # Interrupt the socket at a fixed deadline even during header/body reads.
        # DNS has its own bounded wait; the underlying OS resolver may remain
        # active after timeout, with a fixed cap on outstanding lookups.
        expired = threading.Event()
        stopped = threading.Event()
        cancelled = threading.Event()
        active_socket = [sock]
        socket_lock = threading.Lock()

        def interrupt() -> None:
            expired.set()
            with socket_lock:
                active = active_socket[0]
            try:
                active.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                active.close()
            except OSError:
                pass

        def watch_cancel() -> None:
            if cancel_event is None:
                return
            while not stopped.wait(0.05):
                if cancel_event.is_set():
                    cancelled.set()
                    interrupt()
                    return

        watchdog = threading.Timer(self.timeout, interrupt)
        watchdog.daemon = True
        watcher = threading.Thread(target=watch_cancel, name="omnix-http-cancel", daemon=True)
        watchdog.start()
        watcher.start()
        try:
            # Preserve the configured deadline for connect, TLS and request
            # headers; short polling is applied only after headers are parsed.
            sock.settimeout(self.timeout)
            sock.connect((ip, self.port))
            if self.scheme == "https":
                sock = ssl.create_default_context().wrap_socket(sock, server_hostname=self.host)
                with socket_lock:
                    active_socket[0] = sock
            connection.sock = sock
            connection.request(method, self.path, body=body, headers={**supplied, "Connection": "close"})
            response = connection.getresponse()
            if cancel_event is not None and cancel_event.is_set():
                raise PinnedTransportError("request cancelled")
            if expired.is_set():
                raise PinnedTransportError("endpoint request timed out")
            if 300 <= response.status < 400:
                raise PinnedTransportError("redirects are not permitted")
            if on_headers is not None:
                # Header consumers must explicitly filter and redact values.
                on_headers(response.status, response.getheaders())
            if method == "HEAD":
                # HEAD must never download a response body, even if a server
                # incorrectly sends one. The connection is closed below.
                raw = b""
            elif not hasattr(response, "read1"):
                raw = response.read(max_bytes + 1)
            else:
                # Poll the body read so cancellation is observed even when an
                # HTTPResponse file wrapper buffers socket IO.
                sock.settimeout(min(self.timeout, 0.1))
                chunks = bytearray()
                while True:
                    if cancel_event is not None and cancel_event.is_set():
                        raise PinnedTransportError("request cancelled")
                    if expired.is_set():
                        if cancelled.is_set():
                            raise PinnedTransportError("request cancelled")
                        raise PinnedTransportError("endpoint request timed out")
                    try:
                        chunk = response.read1(min(64 * 1024, max_bytes + 1 - len(chunks)))
                    except socket.timeout:
                        continue
                    if not chunk:
                        break
                    chunks.extend(chunk)
                    if len(chunks) > max_bytes:
                        raise PinnedTransportError("response exceeds size limit")
                raw = bytes(chunks)
            if cancel_event is not None and cancel_event.is_set():
                raise PinnedTransportError("request cancelled")
            if expired.is_set():
                raise PinnedTransportError("endpoint request timed out")
            if len(raw) > max_bytes:
                raise PinnedTransportError("response exceeds size limit")
            return response.status, raw
        except PinnedTransportError:
            raise
        except (OSError, ssl.SSLError, http.client.HTTPException, ValueError) as exc:
            if cancelled.is_set() or (cancel_event is not None and cancel_event.is_set()):
                raise PinnedTransportError("request cancelled") from None
            if expired.is_set():
                raise PinnedTransportError("endpoint request timed out") from None
            raise PinnedTransportError("endpoint request failed") from None
        finally:
            stopped.set()
            watchdog.cancel()
            watcher.join(timeout=0.1)
            connection.close()
            sock.close()

    def stream(self, method: str, body: bytes, headers: dict[str, str], *, on_chunk,
               cancel_event=None, max_bytes: int = 8_000_000) -> tuple[int, bytes]:
        """Read a bounded pinned response incrementally; cancellation closes its socket."""
        if (method != "POST" or not isinstance(body, bytes) or len(body) > 2_000_000
                or not callable(on_chunk) or isinstance(max_bytes, bool)
                or not isinstance(max_bytes, int) or not 1 <= max_bytes <= 16_000_000):
            raise ValueError("invalid streaming request")
        supplied = dict(headers or {})
        if any(not isinstance(k, str) or not isinstance(v, str)
               or re.fullmatch(r"[!#$%&'*+.^_`|~0-9A-Za-z-]+", k) is None
               or k.lower() in {"host", "connection", "content-length", "transfer-encoding", "proxy-authorization"}
               or any(c in v for c in "\r\n") for k, v in supplied.items()):
            raise ValueError("invalid streaming request headers")
        if cancel_event is not None and cancel_event.is_set():
            raise PinnedTransportError("request cancelled")
        addresses = self._resolve()
        family, ip = addresses[0]
        sock = socket.socket(family, socket.SOCK_STREAM)
        connection = http.client.HTTPConnection(self.host, self.port, timeout=self.timeout)
        stopped = threading.Event()
        expired = threading.Event()

        def interrupt() -> None:
            expired.set()
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

        def watch_cancel() -> None:
            if cancel_event is None:
                return
            while not stopped.wait(0.05):
                if cancel_event.is_set():
                    interrupt()
                    return

        watchdog = threading.Timer(self.timeout, interrupt)
        watchdog.daemon = True
        watcher = threading.Thread(target=watch_cancel, name="omnix-http-cancel", daemon=True)
        watchdog.start()
        watcher.start()
        try:
            sock.settimeout(self.timeout)
            sock.connect((ip, self.port))
            if self.scheme == "https":
                sock = ssl.create_default_context().wrap_socket(sock, server_hostname=self.host)
            connection.sock = sock
            connection.request(method, self.path, body=body,
                               headers={**supplied, "Connection": "close"})
            response = connection.getresponse()
            if expired.is_set():
                raise PinnedTransportError("endpoint request timed out")
            if 300 <= response.status < 400:
                raise PinnedTransportError("redirects are not permitted")
            total = 0
            if not 200 <= response.status < 300:
                raw = response.read(min(max_bytes, 128 * 1024) + 1)
                if len(raw) > min(max_bytes, 128 * 1024):
                    raise PinnedTransportError("error response exceeds size limit")
                return response.status, raw
            while True:
                if cancel_event is not None and cancel_event.is_set():
                    raise PinnedTransportError("request cancelled")
                chunk = response.read1(64 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_bytes:
                    raise PinnedTransportError("stream exceeds size limit")
                on_chunk(chunk)
                if expired.is_set():
                    raise PinnedTransportError("endpoint request timed out")
            return response.status, b""
        except PinnedTransportError:
            raise
        except (OSError, ssl.SSLError, http.client.HTTPException, ValueError) as exc:
            if cancel_event is not None and cancel_event.is_set():
                raise PinnedTransportError("request cancelled") from None
            raise PinnedTransportError("streaming request failed") from None
        finally:
            stopped.set()
            watchdog.cancel()
            watcher.join(timeout=0.1)
            connection.close()
            sock.close()
