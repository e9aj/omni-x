import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from omnix.config import Settings
from omnix.desktop_server import Handler
from omnix.store import Store
from omnix.task_service import TaskService


def test_outcome_pages_bind_exact_metadata_and_do_not_disclose_content(tmp_path, monkeypatch):
    monkeypatch.setenv("OMNIX_IPC_TOKEN", "outcome-page-fixture-token")
    store = Store(tmp_path / "outcome-pages.sqlite")
    service = TaskService(Settings(), store=store)
    try:
        team_id = service.save_workforce("Fixture", [{"role": "Reviewer", "prompt": "Review a local item"}], "")
        team = next(item for item in store.workforce() if item["id"] == team_id)
        parent = store.create_job("Private parent")
        children = []
        for index in range(45):
            child = store.create_job(f"Private prompt {index}", parent_job_id=parent,
                policy={"agent_id": team["tasks"][0]["agent_id"], "workforce_id": team_id,
                        "workforce_name": team["name"], "workforce_revision": team["revision"]}, delegation_role="Reviewer")
            store.finish_job(child, "failed" if index < 2 else "completed", result="Private result")
            children.append(child)
        proposal = store.generate_workforce_improvement_proposals()[0]
        sample = store.workforce_improvement_comparison(proposal)["outcome_review"]["baseline"]
        assert sample["sample_count"] == 45 and len(sample["entries"]) == 20
        digest = sample["review_sha256"]
        pages = [store.workforce_outcome_page(proposal, "baseline", offset, digest) for offset in (0, 20, 40)]
        assert [page["next_offset"] for page in pages] == [20, 40, None]
        assert {entry["task_id"] for page in pages for entry in page["entries"]} == set(children)
        assert "Private" not in json.dumps(pages)
        for cohort, offset, checksum in (("baseline", 1, digest), ("baseline", 60, digest),
                                         ("follow_up", 0, digest), ("baseline", 20, "0" * 64)):
            with pytest.raises(ValueError):
                store.workforce_outcome_page(proposal, cohort, offset, checksum)
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.tasks = service
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            url = f"http://127.0.0.1:{server.server_port}/v1/workforce/learning/proposals/{proposal}/outcome-page?cohort=baseline&offset=20&sha256={digest}"
            headers = {"Authorization": "Bearer outcome-page-fixture-token", "Origin": "tauri://localhost"}
            with pytest.raises(urllib.error.HTTPError) as denied:
                urllib.request.urlopen(url, timeout=3)
            assert denied.value.code == 401
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=3) as response:
                assert json.load(response) == pages[1]
            with pytest.raises(urllib.error.HTTPError) as invalid:
                urllib.request.urlopen(urllib.request.Request(url + "&offset=40", headers=headers), timeout=3)
            assert invalid.value.code == 409
        finally:
            server.shutdown(); server.server_close(); thread.join(timeout=3)
        store.record_usage(children[-1], "fixture-provider", "fixture-model", 10, 5)
        with pytest.raises(ValueError, match="changed|unavailable"):
            store.workforce_outcome_page(proposal, "baseline", 20, digest)
    finally:
        service.close()
        store.db.close()
