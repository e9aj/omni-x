import hashlib
import json
import os
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from omnix.queued_text_files import (open_text_attachment, open_text_bundle, public_text_bundle,
                                     read_queued_text_file, seal_text_attachment, seal_text_bundle)
from omnix.desktop_server import Handler
from omnix.store import Store


def supplied(content="A synthetic note.\r\nSecond line."):
    return {"name": "meeting.md", "content": content, "sha256": hashlib.sha256(content.encode()).hexdigest()}


def test_encrypted_queue_round_trip_binding_and_claim(tmp_path, monkeypatch):
    # Use the authenticated development fallback with a synthetic key on every OS.
    monkeypatch.setenv("OMNIX_MASTER_KEY", "synthetic-fixture-key-not-a-credential")
    monkeypatch.setattr("omnix.queued_text_files.secrets._dpapi_protect", lambda _data: None)
    monkeypatch.setattr("omnix.queued_text_files.secrets._is_windows", lambda: False)
    store = Store(tmp_path / "queue.sqlite")
    try:
        session = store.new_session("Fixture")
        other = store.new_session("Other")
        source = supplied()
        sealed = seal_text_attachment(session, source)
        public = {"version": 3, "file": sealed["file"]}
        item = store.add_queued_message(session, "Review this", sealed)
        assert item["attachment"] == public
        assert store.queued_messages(session)[0]["attachment"] == public
        raw = store.db.execute("SELECT attachment_json FROM session_message_queue WHERE id=?", (item["id"],)).fetchone()[0]
        assert source["content"] not in raw and "sealed" not in json.dumps(item)
        assert read_queued_text_file(store, session, item["id"]) == {"path": "meeting.md", "content": source["content"]}
        with pytest.raises(ValueError):
            read_queued_text_file(store, other, item["id"])
        with pytest.raises(ValueError):
            open_text_attachment(other, sealed)
        with pytest.raises(ValueError):
            open_text_attachment(session, {**sealed, "file": {**sealed["file"], "path": "other.md"}})
        for wrong in (None, {**public, "file": {**public["file"], "sha256": "0" * 64}}):
            with pytest.raises(ValueError, match="changed"):
                store.claim_queued_message(session, item["id"], "Review this", expected_attachment=wrong)
        assert store.claim_queued_message(session, item["id"], "Review this", expected_attachment=public)["claimed"]
        with pytest.raises(ValueError):
            read_queued_text_file(store, session, item["id"])
    finally:
        store.db.close()


def test_invalid_text_and_unprotected_fail_closed(monkeypatch):
    for source in (supplied(""), supplied("x" * 4001), supplied("bad\x00text"),
                   supplied("password=synthetic-secret"), {**supplied(), "name": "../other.md"},
                   {**supplied(), "sha256": "0" * 64}, {**supplied(), "extra": True}):
        with pytest.raises(ValueError):
            seal_text_attachment("session", source)
    monkeypatch.setattr("omnix.queued_text_files.secrets._dpapi_protect", lambda _data: None)
    monkeypatch.setattr("omnix.queued_text_files.secrets._is_windows", lambda: True)
    with pytest.raises(RuntimeError, match="protect"):
        seal_text_attachment("session", supplied())


def test_bundle_is_ordered_session_bound_and_rechecked_atomically(tmp_path, monkeypatch):
    monkeypatch.setenv("OMNIX_MASTER_KEY", "synthetic-fixture-key-not-a-credential")
    monkeypatch.setattr("omnix.queued_text_files.secrets._dpapi_protect", lambda _data: None)
    monkeypatch.setattr("omnix.queued_text_files.secrets._is_windows", lambda: False)
    store = Store(tmp_path / "bundle.sqlite")
    try:
        session, other = store.new_session("Fixture"), store.new_session("Other")
        files = [supplied("First synthetic text"), {**supplied("Second synthetic text"), "name": "second.txt"}]
        sealed = seal_text_bundle(session, files)
        public = public_text_bundle(sealed)
        assert [file["path"] for file in public["files"]] == ["meeting.md", "second.txt"]
        item = store.add_queued_message(session, "Review both", sealed)
        assert item["attachment"] == public
        assert "sealed" not in json.dumps(item) and "synthetic text" not in json.dumps(item)
        assert read_queued_text_file(store, session, item["id"])["files"] == [
            {"path": file["name"], "content": file["content"]} for file in files]
        with pytest.raises(ValueError):
            open_text_bundle(other, sealed)
        for snapshot in (None, {**public, "files": list(reversed(public["files"]))}):
            with pytest.raises(ValueError, match="changed"):
                store.claim_queued_message(session, item["id"], "Review both", expected_attachment=snapshot)
        assert store.claim_queued_message(session, item["id"], "Review both", expected_attachment=public)["claimed"]
    finally:
        store.db.close()


def test_bundle_rejects_duplicates_size_tampering_and_invalid_file(monkeypatch):
    first = supplied("a" * 4000)
    second = {**supplied("b" * 4000), "name": "second.txt"}
    third = {**supplied("c"), "name": "third.md"}
    for files in ([first], [first, {**second, "name": "MEETING.md"}], [first, second, third],
                  [first, {**second, "sha256": "0" * 64}], [first, {**second, "name": "../x.txt"}]):
        with pytest.raises(ValueError):
            seal_text_bundle("synthetic-session", files)
    monkeypatch.setattr("omnix.queued_text_files.secrets._dpapi_protect", lambda _data: None)
    monkeypatch.setattr("omnix.queued_text_files.secrets._is_windows", lambda: True)
    with pytest.raises(RuntimeError, match="protect"):
        seal_text_bundle("synthetic-session", [first, second])


def test_authenticated_review_restart_and_retry(tmp_path, monkeypatch):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "synthetic-queue-token")
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("OMNIX_MASTER_KEY", "synthetic-fixture-key-not-a-credential")
    monkeypatch.setattr("omnix.queued_text_files.secrets._dpapi_protect", lambda _data: None)
    monkeypatch.setattr("omnix.queued_text_files.secrets._is_windows", lambda: False)
    store = Store()
    session, other = store.new_session("Fixture"), store.new_session("Other")
    store.db.close()
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    headers = {"Authorization": "Bearer synthetic-queue-token", "Origin": "tauri://localhost"}

    def post(body, scope=session, authenticated=True):
        request = urllib.request.Request(f"http://127.0.0.1:{server.server_port}/v1/sessions/{scope}/queue",
            data=json.dumps(body).encode(), headers=headers if authenticated else {}, method="POST")
        with urllib.request.urlopen(request, timeout=5) as response:
            return json.load(response)

    def denied(body, **kwargs):
        with pytest.raises(urllib.error.HTTPError) as error:
            post(body, **kwargs)
        error.value.close()

    try:
        denied({"action": "add", "content": "Review", "attachment_file": supplied()}, authenticated=False)
        denied({"action": "add", "content": "Review", "attachment_file": supplied(), "attachment_paths": ["one.md"]})
        item = post({"action": "add", "content": "Review", "attachment_file": supplied()})["item"]
        assert item["attachment"]["version"] == 3 and "sealed" not in json.dumps(item)
        denied({"action": "read_attachment", "id": item["id"]}, scope=other)
        assert post({"action": "read_attachment", "id": item["id"]})["content"] == supplied()["content"]
        denied({"action": "claim", "id": item["id"], "content": "Review"})
        assert post({"action": "claim", "id": item["id"], "content": "Review", "attachment_snapshot": item["attachment"]})["claimed"]
        post({"action": "review", "id": item["id"]})
        denied({"action": "retry", "id": item["id"], "content": "Review", "attachment_snapshot": {**item["attachment"], "file": {}}})
        assert post({"action": "retry", "id": item["id"], "content": "Review", "attachment_snapshot": item["attachment"]})["claimed"]
        post({"action": "complete", "id": item["id"]})
        files = [supplied("First synthetic text"), {**supplied("Second synthetic text"), "name": "second.txt"}]
        denied({"action": "add", "content": "Review", "attachment_files": files, "attachment_file": files[0]})
        bundle = post({"action": "add", "content": "Review both", "attachment_files": files})["item"]
        assert bundle["attachment"]["version"] == 4 and "sealed" not in json.dumps(bundle)
        denied({"action": "read_attachment", "id": bundle["id"]}, scope=other)
        assert [file["content"] for file in post({"action": "read_attachment", "id": bundle["id"]})["files"]] == [file["content"] for file in files]
        wrong = {**bundle["attachment"], "files": list(reversed(bundle["attachment"]["files"]))}
        denied({"action": "claim", "id": bundle["id"], "content": "Review both", "attachment_snapshot": wrong})
        assert post({"action": "claim", "id": bundle["id"], "content": "Review both", "attachment_snapshot": bundle["attachment"]})["claimed"]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(5)
    reopened = Store()
    try:
        assert reopened.recover_interrupted_queue_dispatches() == 1
        assert [file["content"] for file in read_queued_text_file(reopened, session, bundle["id"])["files"]] == [file["content"] for file in files]
    finally:
        reopened.db.close()


@pytest.mark.skipif(os.name != "nt", reason="Windows DPAPI only")
def test_windows_dpapi_synthetic_round_trip():
    source = supplied("First line\r\nSecond line\r\n")
    sealed = seal_text_attachment("synthetic-session", source)
    assert sealed["sealed"]["kind"] == "dpapi"
    assert open_text_attachment("synthetic-session", sealed)["content"] == source["content"]
    with pytest.raises(ValueError):
        open_text_attachment("different-session", sealed)


@pytest.mark.skipif(os.name != "nt", reason="Windows DPAPI only")
def test_windows_dpapi_bundle_synthetic_round_trip():
    files = [supplied("First synthetic text"), {**supplied("Second synthetic text"), "name": "second.txt"}]
    sealed = seal_text_bundle("synthetic-session", files)
    assert all(file["sealed"]["kind"] == "dpapi" for file in sealed["files"])
    assert [file["content"] for file in open_text_bundle("synthetic-session", sealed)["files"]] == [file["content"] for file in files]
    with pytest.raises(ValueError):
        open_text_bundle("different-session", sealed)
