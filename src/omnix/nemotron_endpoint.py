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

def validate_nemotron_alias(value: str) -> str:
    """Accept a bounded catalogue identifier, never a URL or instruction."""
    import re
    if (not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/:-]{0,199}", value)
            or ".." in value or "//" in value or value.endswith(("/", ":"))):
        raise ValueError("local Nemotron model alias is invalid")
    return value


def local_nemotron_wire_model(settings) -> str:
    """Resolve an owner-declared ID only for its exact configured loopback endpoint."""
    canonical = "nvidia/nemotron-3-ultra-550b-a55b"
    alias, endpoint = settings.nemotron_local_alias, settings.nemotron_local_alias_endpoint
    if not isinstance(alias, str) or not isinstance(endpoint, str):
        raise ValueError("local Nemotron alias binding is invalid")
    if not alias:
        if endpoint:
            raise ValueError("local Nemotron alias binding is invalid")
        return canonical
    validate_nemotron_alias(alias)
    if validate_nemotron_endpoint(endpoint) != (settings.nemotron_local_endpoint or (settings.base_url if settings.provider == "nemotron-local" else "") or DEFAULT_NEMOTRON_ENDPOINT):
        raise ValueError("local Nemotron alias belongs to a different endpoint")
    return alias
