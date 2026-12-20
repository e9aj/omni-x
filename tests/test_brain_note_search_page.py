import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from omnix.brain import MarkdownVault
from omnix.brain_note_search_page import brain_note_search_request, search_brain_note_page
from omnix.desktop_server import Handler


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
            urllib.request.urlopen(urllib.request.Request(url, data=payload, headers=headers), timeout=3)
        assert error.value.code == 401
        headers["Authorization"] = "Bearer synthetic-token"
        with urllib.request.urlopen(urllib.request.Request(url, data=payload, headers=headers), timeout=3) as response:
            result = json.load(response)
        assert result["writes_performed"] is False
        assert [item["path"] for item in result["results"]] == ["current.md"]
        assert vault.read("current.md") == "searchable fixture"
        missing = tmp_path / "missing-vault"
        monkeypatch.setenv("OMNIX_VAULT_DIR", str(missing))
        with pytest.raises(urllib.error.HTTPError):
            urllib.request.urlopen(urllib.request.Request(url, data=payload, headers=headers), timeout=3)
        assert not missing.exists()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
