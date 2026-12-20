"""Bind tool-probe evidence to the configured gateway without storing its URL."""
import hashlib
import json
from urllib.parse import urlsplit


def gateway_probe_scope(settings):
    if getattr(settings, "provider", None) != "omniroute":
        return None
    base = getattr(settings, "base_url", "") or "http://127.0.0.1:20128/v1"
    try:
        parsed = urlsplit(base)
        if (parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username is not None
                or parsed.password is not None or parsed.query or parsed.fragment):
            return None
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        identity = [parsed.scheme, parsed.hostname.lower(), port, parsed.path.rstrip("/")]
        return hashlib.sha256(json.dumps(identity, separators=(",", ":")).encode("utf-8")).hexdigest()
    except (ValueError, TypeError, AttributeError):
        return None


def gateway_probe_label(settings):
    """Show the destination origin without exposing credentials, query or path."""
    if gateway_probe_scope(settings) is None:
        return None
    parsed = urlsplit(getattr(settings, "base_url", "") or "http://127.0.0.1:20128/v1")
    host = parsed.hostname
    host = f"[{host}]" if ":" in host else host
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    return f"{parsed.scheme}://{host}:{port}"
