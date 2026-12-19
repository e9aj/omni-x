from pathlib import Path

from omnix.store import Store


def test_local_universal_search_covers_existing_runtime_records(tmp_path: Path):
    store = Store(tmp_path / "search.sqlite3")
    session = store.new_session("Weather resilience")
    store.add_message(session, "user", "Compare flood planning approaches for coastal towns")
    task = store.create_job("Review flood maps for the coastal resilience programme")
    workflow = store.save_workflow("Coastal review", {"steps": [{"prompt": "Compare flood maps"}]})
    store.save_workforce("Risk team", [{"role": "Analyst", "prompt": "Review coastal flood exposure"}], "")
    suggestion = store.add_memory_suggestion("coastal-planning", "Flood exposure is a key planning concern")
    store.decide_memory_suggestion(suggestion, "approved")

    found = store.search_records("coastal flood")
    entities = {item["entity"] for item in found["results"]}
    assert {"conversation", "task", "workflow", "workforce", "agent", "memory"} <= entities
    assert next(item for item in found["results"] if item["entity"] == "conversation")["reference"] == session
    assert next(item for item in found["results"] if item["entity"] == "task")["reference"] == task
    assert next(item for item in found["results"] if item["entity"] == "workflow")["reference"] == workflow
    assert found["method"] == "local-keyword-search"
    store.db.close()


def test_universal_search_bounds_results_and_redacts_secret_like_previews(tmp_path: Path):
    store = Store(tmp_path / "search-redaction.sqlite3")
    for index in range(25):
        store.new_session(f"Project Alpha {index}")
        store.add_memory_suggestion(f"alpha-{index}", f"Alpha note {index} api_key=secret-value")
    for suggestion in store.memory_suggestions("pending"):
        store.decide_memory_suggestion(suggestion["id"], "approved")

    found = store.search_records("alpha", per_type=4)
    assert len(found["results"]) <= 50
    assert found["truncated"] is True
    memory = next(item for item in found["results"] if item["entity"] == "memory")
    assert "secret-value" not in memory["snippet"]
    assert "[redacted]" in memory["snippet"]
    store.db.close()


def test_universal_search_keeps_relevant_records_when_newer_records_match_one_term(tmp_path: Path):
    store = Store(tmp_path / "search-task-ranking.sqlite3")
    expected_task = store.create_job("Synthetic Workforce history fixture")
    expected_session = store.new_session("Synthetic Workforce history fixture")
    expected_workflow = store.save_workflow("Synthetic Workforce history fixture", {"steps": []})
    expected_memory = "synthetic-workforce-history-fixture"
    suggestion = store.add_memory_suggestion(expected_memory, "Synthetic Workforce history fixture")
    store.decide_memory_suggestion(suggestion, "approved")
    for index in range(25):
        store.create_job(f"Synthetic unrelated task {index}")
        store.new_session(f"Synthetic unrelated conversation {index}")
        store.save_workflow(f"Synthetic unrelated workflow {index}", {"steps": []})
        suggestion = store.add_memory_suggestion(f"synthetic-unrelated-{index}", "Synthetic unrelated memory")
        store.decide_memory_suggestion(suggestion, "approved")

    found = store.search_records("Synthetic Workforce history fixture")

    for entity, expected in (("task", expected_task), ("conversation", expected_session),
                             ("workflow", expected_workflow), ("memory", expected_memory)):
        items = [item for item in found["results"] if item["entity"] == entity]
        assert items[0]["reference"] == expected
    assert found["truncated"] is True
    store.db.close()


def test_universal_search_rejects_empty_and_unsearchable_queries(tmp_path: Path):
    store = Store(tmp_path / "search-validation.sqlite3")
    for query in ("", "   ", "!!!", "x" * 201):
        try:
            store.search_records(query)
        except ValueError:
            pass
        else:
            raise AssertionError(f"invalid query was accepted: {query!r}")
    store.db.close()


def test_search_previews_show_late_matches_without_exposing_credentials(tmp_path: Path):
    store = Store(tmp_path / "search-excerpts.sqlite3")
    session = store.new_session("Example")
    secret = "synthetic-sensitive-value"
    content = "Earlier text. " * 60 + f"api_key={secret} distinctive evidence " + "Later text. " * 40
    store.add_message(session, "user", content)
    task = store.create_job(content)
    suggestion = store.add_memory_suggestion("example", content)
    store.decide_memory_suggestion(suggestion, "approved")
    found = store.search_records("distinctive")
    for entity, reference in (("conversation", session), ("task", task), ("memory", "example")):
        item = next(row for row in found["results"] if row["entity"] == entity and row["reference"] == reference)
        assert "distinctive" in item["snippet"]
        assert secret not in item["snippet"]
        assert len(item["snippet"]) <= 240
    store.db.close()


def test_conversation_search_limits_distinct_sessions_not_messages(tmp_path: Path):
    store = Store(tmp_path / "search-distinct.sqlite3")
    first = store.new_session("Shared phrase")
    second = store.new_session("Shared phrase")
    for _ in range(30):
        store.add_message(first, "user", "Shared phrase")
    store.add_message(second, "user", "Shared phrase")
    found = store.search_records("Shared phrase", per_type=2)
    assert {item["reference"] for item in found["results"] if item["entity"] == "conversation"} == {first, second}
    assert found["truncated"] is False
    store.db.close()
