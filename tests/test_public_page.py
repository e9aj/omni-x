import threading

import pytest

from omnix.public_page import fetch_public_html
from omnix.tools import ToolRegistry


def test_public_page_requires_approval_before_network(monkeypatch):
    calls = []
    class Transport:
        def __init__(self, endpoint, hosts, timeout):
            calls.append((endpoint, hosts, timeout))
        def request(self, *_args, **_kwargs):
            pytest.fail("request sent without approval")
    monkeypatch.setattr("omnix.public_page.PinnedHTTP", Transport)
    with pytest.raises(PermissionError):
        fetch_public_html("https://example.org/path", lambda _action: False)
    assert len(calls) == 1


@pytest.mark.parametrize("url", ["http://example.org/", "https://127.0.0.1/", "https://user:pass@example.org/", "https://example.org/?secret=value", "https://example.org/#fragment", "https://example.org/\u202espoof"])
def test_public_page_rejects_sensitive_or_local_urls(url, monkeypatch):
    monkeypatch.setattr("omnix.public_page.PinnedHTTP", lambda *_args, **_kwargs: pytest.fail("transport constructed"))
    with pytest.raises(ValueError):
        fetch_public_html(url, lambda _action: pytest.fail("invalid URL approved"))


def test_public_page_returns_untrusted_bounded_text_without_scripts(monkeypatch):
    seen = []
    class Transport:
        def __init__(self, endpoint, hosts, timeout):
            assert endpoint == "https://example.org/read" and hosts == ("example.org",)
        def request(self, method, **kwargs):
            seen.append((method, kwargs))
            return 200, b"<h1>Result</h1><script>hidden()</script><p>Visible</p>"
    monkeypatch.setattr("omnix.public_page.PinnedHTTP", Transport)
    approvals = []
    result = fetch_public_html("https://example.org/read", lambda action: approvals.append(action) or True)
    assert result == "Untrusted page text:\nResult\nVisible"
    assert "https://example.org/read" in approvals[0]
    assert seen[0][0] == "GET" and seen[0][1]["max_bytes"] == 1_000_000
    assert "Authorization" not in seen[0][1]["headers"]


def test_public_page_cancellation_after_approval_prevents_request(tmp_path, monkeypatch):
    cancel = threading.Event()
    class Transport:
        def __init__(self, *_args, **_kwargs):
            pass
        def request(self, *_args, **_kwargs):
            pytest.fail("request sent after cancellation")
    monkeypatch.setattr("omnix.public_page.PinnedHTTP", Transport)
    def approve(_action):
        cancel.set()
        return True
    registry = ToolRegistry(tmp_path, approver=approve, cancel_event=cancel)
    with pytest.raises(RuntimeError, match="cancelled"):
        registry.fetch_public_html("https://example.org/read")


def test_registered_public_page_tool_enforces_approval(tmp_path, monkeypatch):
    requests = []
    class Transport:
        def __init__(self, *_args, **_kwargs):
            pass
        def request(self, method, **_kwargs):
            requests.append(method)
            return 200, b"<p>Fixture</p>"
    monkeypatch.setattr("omnix.public_page.PinnedHTTP", Transport)
    denied = ToolRegistry(tmp_path)
    assert "requires explicit approval" in denied.call("fetch_public_html", {"url": "https://example.org/"})
    assert not requests
    approved = ToolRegistry(tmp_path, approver=lambda _: True)
    assert approved.call("fetch_public_html", {"url": "https://example.org/"}) == "Untrusted page text:\nFixture"
    assert requests == ["GET"]
