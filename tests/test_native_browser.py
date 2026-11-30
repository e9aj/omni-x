import pytest

from omnix.tools import ToolRegistry


def test_local_html_inspection_is_non_executing_and_workspace_scoped(tmp_path, monkeypatch):
    import socket
    monkeypatch.setattr(socket, "create_connection", lambda *args, **kwargs: pytest.fail("network access"))
    (tmp_path / "page.html").write_text(
        '<h1>Welcome &amp; hello</h1><script>secret_script()</script>'
        '<style>hidden_style</style><img src="https://example.invalid/x">'
        '<a href="https://example.invalid">Read more</a>', encoding="utf-8")
    registry = ToolRegistry(tmp_path)
    result = registry.call("inspect_local_html", {"path": "page.html"})
    assert "Welcome & hello" in result and "Read more" in result
    assert "secret_script" not in result and "hidden_style" not in result
    assert "outside" in registry.call("inspect_local_html", {"path": "../outside.html"})


def test_local_html_inspection_rejects_oversized_input(tmp_path):
    (tmp_path / "large.html").write_bytes(b"x" * 1_000_001)
    assert "size limit" in ToolRegistry(tmp_path).call("inspect_local_html", {"path": "large.html"})


def test_windows_opened_document_handle_cannot_escape_workspace(tmp_path, monkeypatch):
    import os
    import pytest
    if os.name != "nt":
        pytest.skip("Windows handle verification")
    (tmp_path / "page.html").write_text("safe", encoding="utf-8")
    outside = tmp_path.parent / "outside.html"
    monkeypatch.setattr("omnix.native_browser._windows_final_path", lambda source: outside)
    result = ToolRegistry(tmp_path).call("inspect_local_html", {"path": "page.html"})
    assert "outside the configured workspace" in result
    assert "safe" not in result
