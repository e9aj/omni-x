"""Strict numeric loopback endpoint validation for local Nemotron."""
import ipaddress
import re

DEFAULT_NEMOTRON_ENDPOINT = "http://127.0.0.1:8000/v1"


def validate_nemotron_endpoint(value: str) -> str:
    if not isinstance(value, str) or len(value) > 80:
        raise ValueError("local Nemotron endpoint is invalid")
    match = re.fullmatch(r"http://(\[[0-9a-f:]+\]|[0-9.]+):([1-9][0-9]{0,4})/v1", value)
    if not match:
        raise ValueError("use a numeric loopback HTTP address with an explicit port and /v1")
    host, port = match.groups()
    try:
        address = ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        raise ValueError("local Nemotron requires a numeric loopback address") from None
    canonical_host = f"[{address}]" if address.version == 6 else str(address)
    if not address.is_loopback or host != canonical_host or int(port) > 65535:
        raise ValueError("local Nemotron requires a canonical loopback address and valid port")
    return value
