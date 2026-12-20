"""Local synthetic controls for the supplemental LPAC WinHTTP observation."""
import ctypes
import os
import socket
from types import SimpleNamespace

import pytest

from scripts.check_packaged_worker_boundaries import winhttp_observation
from scripts.lpac_winhttp_probe import loopback_send_observation


@pytest.mark.parametrize("port", [True, 0, 1023, 65536, "1234"])
def test_winhttp_requires_a_fixed_loopback_port(port):
    with pytest.raises(ValueError):
        loopback_send_observation(port)


@pytest.mark.parametrize(("raw", "expected"), [
    (b"omnix_lpac_winhttp:send:12029\n", "send:12029"),
    (b"omnix_lpac_winhttp:sent:0\n", "sent:0"),
    (b"omnix_lpac_winhttp:send:65536\n", "unavailable"),
    (b"omnix_lpac_winhttp:send:5\nomnix_lpac_winhttp:send:5\n", "unavailable"),
    (b"omnix_lpac_winhttp:secret:5\n", "unavailable"),
    (b"x" * 4097, "unavailable"),
])
def test_observations_only_accept_one_bounded_fixed_label(raw, expected):
    assert winhttp_observation(raw) == expected


def test_failed_send_closes_every_owned_handle(monkeypatch):
    closed = []

    class Function:
        def __init__(self, result):
            self.result = result

        def __call__(self, *args):
            if self.result == "close":
                closed.append(args[0])
                return True
            return self.result

    library = SimpleNamespace(**{name: Function(value) for name, value in {
        "WinHttpCloseHandle": "close", "WinHttpOpen": 1, "WinHttpSetTimeouts": True,
        "WinHttpConnect": 2, "WinHttpOpenRequest": 3, "WinHttpSendRequest": False,
    }.items()})
    monkeypatch.setattr(ctypes, "WinDLL", lambda *a, **kw: library, raising=False)
    monkeypatch.setattr(ctypes, "get_last_error", lambda: 12029, raising=False)
    assert loopback_send_observation(1234) == ("send", 12029)
    assert closed == [3, 2, 1]


@pytest.mark.skipif(os.name != "nt", reason="Windows WinHTTP control")
def test_native_send_reaches_only_the_owned_loopback_listener():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(5)
        assert loopback_send_observation(listener.getsockname()[1]) == ("sent", 0)
        connection, _ = listener.accept()
        connection.close()
