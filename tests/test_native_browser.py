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


def test_local_form_inspection_never_returns_values_or_destinations(tmp_path, monkeypatch):
    import json
    import socket
    monkeypatch.setattr(socket, "create_connection", lambda *args, **kwargs: pytest.fail("network access"))
    (tmp_path / "form.html").write_text(
        '<form action="https://example.invalid/secret"><input name="private-name" value="private-value" required>'
        '<input type="password" disabled><textarea>private-text</textarea><button>Send</button></form>'
        '<template><form><input></form></template>', encoding="utf-8")
    result = ToolRegistry(tmp_path).call("inspect_local_html_forms", {"path": "form.html"})
    forms = json.loads(result)["forms"]
    assert len(forms) == 1
    assert [item["type"] for item in forms[0]["controls"]] == ["text", "password", "textarea", "button"]
    assert forms[0]["controls"][0]["required"] and forms[0]["controls"][1]["disabled"]
    assert "private" not in result and "example.invalid" not in result


def test_local_form_inspection_bounds_forms_and_controls(tmp_path):
    import json
    (tmp_path / "forms.html").write_text(("<form>" + "<input>" * 110 + "</form>") * 60, encoding="utf-8")
    forms = json.loads(ToolRegistry(tmp_path).call("inspect_local_html_forms", {"path": "forms.html"}))["forms"]
    assert len(forms) == 50
    assert all(len(form["controls"]) == 100 for form in forms)


def test_local_outline_returns_bounded_labels_without_destinations_or_hidden_text(tmp_path, monkeypatch):
    import json
    import socket
    monkeypatch.setattr(socket, "create_connection", lambda *args, **kwargs: pytest.fail("network access"))
    (tmp_path / "outline.html").write_text(
        '<h1>Guide <em>start</em></h1><template><a href="private">hidden</a></template>'
        '<a href="https://example.invalid/?token=secret">Open guide</a>' + '<h2>x</h2>' * 210,
        encoding="utf-8")
    result = ToolRegistry(tmp_path).call("inspect_local_html_outline", {"path": "outline.html"})
    items = json.loads(result)["items"]
    assert items[:2] == [{"type": "heading", "label": "Guide start", "level": 1}, {"type": "link", "label": "Open guide"}]
    assert len(items) == 200
    assert "secret" not in result and "hidden" not in result and "example.invalid" not in result
    assert "outside" in ToolRegistry(tmp_path).call("inspect_local_html_outline", {"path": "../outside.html"})


def test_local_html_inspection_rejects_oversized_input(tmp_path):
    (tmp_path / "large.html").write_bytes(b"x" * 1_000_001)
    assert "size limit" in ToolRegistry(tmp_path).call("inspect_local_html", {"path": "large.html"})


def test_local_html_output_bound_includes_separators(tmp_path):
    (tmp_path / "many.html").write_text("<b>x</b>" * 100_000, encoding="utf-8")
    result = ToolRegistry(tmp_path).call("inspect_local_html", {"path": "many.html"})
    assert len(result) <= 100_000


def test_mismatched_closing_tag_does_not_reveal_template_content(tmp_path):
    (tmp_path / "hidden.html").write_text("<template><style>hidden</template>still hidden</style>also hidden</template><p>visible</p>", encoding="utf-8")
    result = ToolRegistry(tmp_path).call("inspect_local_html", {"path": "hidden.html"})
    assert "still hidden" not in result and "also hidden" not in result
    assert "visible" in result


def test_untrusted_hidden_nesting_is_bounded_for_all_inspectors(tmp_path):
    (tmp_path / "nested.html").write_text("<template>" + "<div>" * 4096 + "private", encoding="utf-8")
    registry = ToolRegistry(tmp_path)
    for name in ("inspect_local_html", "inspect_local_html_outline", "inspect_local_html_forms"):
        result = registry.call(name, {"path": "nested.html"})
        assert "nesting exceeds limit" in result
        assert "private" not in result


def test_hidden_sections_are_excluded_from_text_outline_and_forms(tmp_path):
    (tmp_path / "visibility.html").write_text(
        '<div hidden="false"><div><h1>private heading</h1></div>private tail<form><input></form></div>'
        '<section aria-hidden="TrUe"><a>private link</a></section>'
        '<input hidden><h2>Visible</h2><form><button>Go</button></form>', encoding="utf-8")
    registry = ToolRegistry(tmp_path)
    text = registry.call("inspect_local_html", {"path": "visibility.html"})
    outline = registry.call("inspect_local_html_outline", {"path": "visibility.html"})
    forms = registry.call("inspect_local_html_forms", {"path": "visibility.html"})
    assert "private" not in text and "Visible" in text
    assert "private" not in outline and "Visible" in outline
    assert len(__import__("json").loads(forms)["forms"]) == 1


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


def test_windows_rejects_devices_and_alternate_streams_before_open(tmp_path, monkeypatch):
    import os
    from omnix.native_browser import inspect_html
    if os.name != "nt":
        pytest.skip("Windows path semantics")
    monkeypatch.setattr("omnix.native_browser.os.open", lambda *args, **kwargs: pytest.fail("unsafe path opened"))
    for name in ("CON", "nul.txt", "page.html:private", "COM¹.html", "lpt²", "CONIN$", "conout$"):
        with pytest.raises(ValueError, match="device or alternate stream"):
            inspect_html(tmp_path / name, tmp_path)


def test_local_html_rejects_non_regular_file_without_blocking(tmp_path):
    import os
    if not hasattr(os, "mkfifo"):
        pytest.skip("FIFO not supported on this platform")
    fifo = tmp_path / "pipe.html"
    os.mkfifo(fifo)
    result = ToolRegistry(tmp_path).call("inspect_local_html", {"path": "pipe.html"})
    assert "regular file" in result


def test_posix_workspace_open_rejects_symlinked_parent(tmp_path):
    import os
    from omnix.native_browser import inspect_html
    if os.name == "nt" or not hasattr(os, "O_NOFOLLOW") or os.open not in os.supports_dir_fd:
        pytest.skip("descriptor-relative no-follow open unavailable")
    workspace = tmp_path / "workspace"
    outside = tmp_path / "outside"
    workspace.mkdir()
    outside.mkdir()
    (outside / "page.html").write_text("private", encoding="utf-8")
    (workspace / "redirect").symlink_to(outside, target_is_directory=True)
    with pytest.raises(OSError):
        inspect_html(workspace / "redirect" / "page.html", workspace)
