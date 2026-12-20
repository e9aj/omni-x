"""Local synthetic checks for supplemental Winsock diagnostics."""
import os
import socket

import pytest

from scripts.check_packaged_worker_boundaries import winsock_observation
from scripts.lpac_winsock_probe import loopback_connect_observation


@pytest.mark.parametrize("port", [None, True, 0, 1023, 65536, "1234"])
def test_rejects_non_fixture_ports(port):
    with pytest.raises(ValueError):
        loopback_connect_observation(port)


def test_only_fixed_observations_are_reported():
    assert winsock_observation(b"omnix_lpac_winsock:startup:10107\n") == "startup:10107"
    for value in (b"omnix_lpac_winsock:connect:65536", b"omnix_lpac_winsock:private:5",
                  b"omnix_lpac_winsock:startup:1\nomnix_lpac_winsock:startup:1"):
        assert winsock_observation(value) == "unavailable"


@pytest.mark.skipif(os.name != "nt", reason="Windows native Winsock control")
def test_native_positive_control_uses_owned_loopback_only():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(5)
        assert loopback_connect_observation(listener.getsockname()[1]) == ("connected", 0)
        connection, _ = listener.accept()
        connection.close()
