import json
import os
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from omnix.brain import MarkdownVault
from omnix.brain_note_search_page import brain_note_search_request, search_brain_note_page
from omnix.brain_note_listing import extended_note_listing
from omnix.desktop_server import Handler


def _open_read_only_search(request):
    # Windows can abort a loopback connection before any HTTP status arrives.
    # This fixture only submits a read-only search. A real HTTP error, timeout
    # or any other transport error still fails the test immediately.
    for attempt in range(3):
        try:
            return urllib.request.urlopen(request, timeout=3)
        except ConnectionAbortedError as exc:
            if getattr(exc, "winerror", None) != 10053 or attempt == 2:
                raise


def test_read_only_search_retries_only_windows_connection_abort(monkeypatch):
    attempts = []
    def open_fixture(request, timeout):
        attempts.append(request)
        if len(attempts) < 3:
            error = ConnectionAbortedError("synthetic loopback abort")
            error.winerror = 10053
            raise error
        return "response"
    monkeypatch.setattr(urllib.request, "urlopen", open_fixture)
    assert _open_read_only_search("synthetic") == "response"
    assert len(attempts) == 3
    def other_error(request, timeout):
        raise ConnectionAbortedError("other failure")
    monkeypatch.setattr(urllib.request, "urlopen", other_error)
    with pytest.raises(ConnectionAbortedError):
        _open_read_only_search("synthetic")


class FixtureVault:
    def __init__(self, contents):
        self.contents = contents
        self.reads = []
        self.updated = 1.0

    def list_notes(self):
        return [{"path": path, "size": len(content.encode()), "updated": self.updated}
                for path, content in self.contents.items()]

    def read(self, path):
        self.reads.append(path)
        if path == "unreadable.md":
            raise ValueError("unavailable")
        return self.contents[path]


def test_pages_cover_late_and_excess_matches_without_writes():
    contents = {f"note-{i:03}.md": "ordinary text" for i in range(300)}
    contents.update({f"match-{i:03}.md": "searchable example" for i in range(45)})
    vault = FixtureVault(contents)
    original = contents.copy()
    offset, snapshot, matches, scanned = 0, None, [], 0
    while True:
        page = search_brain_note_page(vault, "searchable", offset, snapshot)
        assert page["writes_performed"] is False
        assert page["scanned"] <= 100 and len(page["results"]) <= 20
        matches.extend(item["path"] for item in page["results"])
        scanned += page["scanned"]
        snapshot = page["snapshot"]
        offset = page["next_offset"]
        if offset is None:
            break
    assert set(matches) == {f"match-{i:03}.md" for i in range(45)}
    assert len(matches) == 45 and scanned == len(contents)
    assert len(vault.reads) == len(contents) and contents == original


def test_page_snapshot_binds_query_and_listing_and_rejects_invalid_requests():
    vault = FixtureVault({"a.md": "searchable", "b.md": "searchable"})
    first = search_brain_note_page(vault, "searchable")
    with pytest.raises(ValueError):
        search_brain_note_page(vault, "different", 1, first["snapshot"])
    vault.updated = 2.0
    with pytest.raises(ValueError):
        search_brain_note_page(vault, "searchable", 1, first["snapshot"])
    for body in ({"query": "searchable", "offset": 1}, {"query": "!", "offset": 0},
                 {"query": "searchable", "offset": True}, {"query": "searchable", "offset": 0, "extra": 1},
                 {"query": "searchable", "offset": 0, "snapshot": "bad"}):
        with pytest.raises(ValueError):
            brain_note_search_request(body, vault)


def test_byte_bound_skips_unreadable_and_redacts_snippets():
    vault = FixtureVault({"one.md": "x" * 4_000_000, "two.md": "x" * 4_000_000, "extra.md": "x" * 4_000_000,
                          "three.md": "searchable password=synthetic-secret",
                          "unreadable.md": "searchable"})
    first = search_brain_note_page(vault, "searchable")
    assert first["scanned"] == 2 and first["next_offset"] == 2
    second = search_brain_note_page(vault, "searchable", 2, first["snapshot"])
    assert second["skipped"] == 1 and second["next_offset"] is None
    assert [item["path"] for item in second["results"]] == ["three.md"]
    assert "synthetic-secret" not in second["results"][0]["snippet"]
    empty = search_brain_note_page(FixtureVault({}), "searchable")
    assert empty["scanned"] == 0 and empty["next_offset"] is None


def test_authenticated_page_reads_only_synthetic_vault(tmp_path, monkeypatch):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "synthetic-token")
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("OMNIX_VAULT_DIR", str(tmp_path / "vault"))
    vault = MarkdownVault(tmp_path / "vault")
    vault.write("current.md", "searchable fixture")
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}/v1/brain/search-page"
    payload = json.dumps({"query": "searchable", "offset": 0}).encode()
    headers = {"Origin": "tauri://localhost", "Content-Type": "application/json"}
    try:
        with pytest.raises(urllib.error.HTTPError) as error:
            _open_read_only_search(urllib.request.Request(url, data=payload, headers=headers))
        assert error.value.code == 401
        headers["Authorization"] = "Bearer synthetic-token"
        with _open_read_only_search(urllib.request.Request(url, data=payload, headers=headers)) as response:
            result = json.load(response)
        assert result["writes_performed"] is False
        assert [item["path"] for item in result["results"]] == ["current.md"]
        assert vault.read("current.md") == "searchable fixture"
        missing = tmp_path / "missing-vault"
        monkeypatch.setenv("OMNIX_VAULT_DIR", str(missing))
        with pytest.raises(urllib.error.HTTPError):
            _open_read_only_search(urllib.request.Request(url, data=payload, headers=headers))
        assert not missing.exists()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def test_extended_search_reaches_beyond_default_listing_and_binds_scope(tmp_path):
    root = tmp_path / "vault"
    root.mkdir()
    for i in range(1005):
        (root / f"note-{i:04}.md").write_text("needle" if i == 1004 else "ordinary", encoding="utf-8")
    (root / ".history").mkdir()
    (root / ".history" / "hidden.md").write_text("needle", encoding="utf-8")
    vault = MarkdownVault(root, create=False)
    normal = search_brain_note_page(vault, "needle")
    assert normal["listed"] == 1000 and normal["listing_limited"] is True
    extended = search_brain_note_page(vault, "needle", extended=True)
    assert extended["listed"] == 1005 and extended["listing_limited"] is False
    with pytest.raises(ValueError):
        search_brain_note_page(vault, "needle", 1000, normal["snapshot"], extended=True)
    last = search_brain_note_page(vault, "needle", 1000, extended["snapshot"], extended=True)
    assert [item["path"] for item in last["results"]] == ["note-1004.md"]
    assert last["next_offset"] is None and last["writes_performed"] is False
    (root / "new.md").write_text("new", encoding="utf-8")
    with pytest.raises(ValueError):
        search_brain_note_page(vault, "needle", 1000, extended["snapshot"], extended=True)
    with pytest.raises(ValueError):
        brain_note_search_request({"query": "needle", "offset": 0, "extended": 1}, vault)


def test_extended_listing_excludes_redirects_and_reports_limits(tmp_path, monkeypatch):
    import omnix.brain_note_listing as listing
    root = tmp_path / "vault"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.md").write_text("needle", encoding="utf-8")
    (root / "safe.md").write_text("safe", encoding="utf-8")
    try:
        os.symlink(outside, root / "redirect", target_is_directory=True)
        os.symlink(outside / "secret.md", root / "redirect.md")
    except OSError:
        pass  # Windows may require a privilege to create symbolic links.
    try:
        os.link(outside / "secret.md", root / "linked.md")
    except OSError:
        pass
    notes, _ = extended_note_listing(root)
    assert [item["path"] for item in notes] == ["safe.md"]
    (root / "second.md").write_text("safe", encoding="utf-8")
    monkeypatch.setattr(listing, "MAX_NOTES", 1)
    notes, limited = extended_note_listing(root)
    assert len(notes) == 1 and limited


def test_extended_listing_never_creates_missing_directories(tmp_path):
    from omnix.brain_note_listing import _open_search_directory
    root = tmp_path / "vault"
    root.mkdir()
    with pytest.raises((OSError, ValueError)):
        with _open_search_directory(root, root / "missing"):
            pass
    assert not (root / "missing").exists()


def test_extended_listing_bounds_depth_entries_and_directories(tmp_path, monkeypatch):
    import omnix.brain_note_listing as listing
    root = tmp_path / "vault"
    nested = root / "a" / "b"
    nested.mkdir(parents=True)
    (root / "root.md").write_text("safe", encoding="utf-8")
    (nested / "deep.md").write_text("needle", encoding="utf-8")
    monkeypatch.setattr(listing, "MAX_DEPTH", 1)
    notes, limited = listing.extended_note_listing(root)
    assert [item["path"] for item in notes] == ["root.md"] and limited
    monkeypatch.setattr(listing, "MAX_DEPTH", 12)
    monkeypatch.setattr(listing, "MAX_DIRECTORIES", 1)
    assert listing.extended_note_listing(root)[1]
    monkeypatch.setattr(listing, "MAX_DIRECTORIES", 512)
    monkeypatch.setattr(listing, "MAX_ENTRIES", 1)
    assert listing.extended_note_listing(root)[1]
