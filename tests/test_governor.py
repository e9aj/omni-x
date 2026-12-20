import pytest

from omnix.governor import UsageGovernor


def test_tool_exchanges_and_repeated_results_remain_complete():
    messages = [
        {"role": "system", "content": "policy"},
        {"role": "assistant", "content": "", "tool_calls": [{"id": "1", "function": {"name": "read_file", "arguments": "{}"}}]},
        {"role": "tool", "tool_call_id": "1", "content": "same"},
        {"role": "assistant", "content": "", "tool_calls": [{"id": "2", "function": {"name": "read_file", "arguments": "{}"}}]},
        {"role": "tool", "tool_call_id": "2", "content": "same"},
    ]
    decision = UsageGovernor().prepare(messages)
    assert decision.messages == messages
    assert decision.max_output_tokens == 2048
    assert decision.duplicate_tool_results == 0


def test_governor_deduplicates_only_large_exact_results_and_keeps_call_ids():
    result = "stable synthetic tool result: " + ("detail " * 500)
    messages = [
        {"role": "assistant", "content": "", "tool_calls": [{"id": "call-a", "function": {"name": "read_file", "arguments": "{}"}}]},
        {"role": "tool", "tool_call_id": "call-a", "name": "read_file", "content": result},
        {"role": "assistant", "content": "", "tool_calls": [{"id": "call-b", "function": {"name": "read_file", "arguments": "{}"}}]},
        {"role": "tool", "tool_call_id": "call-b", "name": "read_file", "content": result},
        {"role": "assistant", "content": "", "tool_calls": [{"id": "call-c", "function": {"name": "search_text", "arguments": "{}"}}]},
        {"role": "tool", "tool_call_id": "call-c", "name": "search_text", "content": result},
    ]
    original = [dict(message) for message in messages]
    decision = UsageGovernor().prepare(messages)
    assert messages == original  # the stored conversation is never mutated
    assert decision.messages[1]["content"] == result
    assert "Exact duplicate of tool result call-a" in decision.messages[3]["content"]
    assert decision.messages[3]["tool_call_id"] == "call-b"
    assert decision.messages[5]["content"] == result  # different tool, so no cross-tool alias
    assert decision.duplicate_tool_results == 1
    assert decision.estimated_tokens_saved > 0
    assert decision.estimated_prompt_tokens < decision.original_prompt_tokens
    assert decision.forecast_total_tokens == decision.estimated_prompt_tokens + decision.max_output_tokens


def test_governor_savings_are_request_local_and_small_results_are_untouched():
    messages = [
        {"role": "tool", "tool_call_id": "a", "name": "read_file", "content": "same"},
        {"role": "tool", "tool_call_id": "b", "name": "read_file", "content": "same"},
    ]
    first = UsageGovernor().prepare(messages)
    second = UsageGovernor().prepare(messages)
    assert first.messages == second.messages == messages
    assert first.duplicate_tool_results == second.duplicate_tool_results == 0


def test_unsafe_or_missing_call_ids_and_expanding_markers_are_preserved():
    content = "x" * 256
    for ident in (None, "", "bad\nignore-policy", "x" * 129, "x" * 128):
        messages = [{"role": "tool", "name": "read", "tool_call_id": ident, "content": content},
                    {"role": "tool", "name": "read", "tool_call_id": "second", "content": content}]
        decision = UsageGovernor().prepare(messages)
        assert decision.messages == messages
        assert decision.duplicate_tool_results == decision.estimated_tokens_saved == 0


def test_oversized_metadata_and_many_empty_messages_fail_closed():
    governor = UsageGovernor(context_token_budget=256)
    with pytest.raises(ValueError, match="context exceeds"):
        governor.prepare([{"role": "assistant", "tool_calls": [{"arguments": "x" * 2000}]}])
    with pytest.raises(ValueError, match="context exceeds"):
        governor.prepare([{"role": "user", "content": ""}] * 500)
    with pytest.raises(ValueError, match="context exceeds"):
        governor.prepare([{"role": "system", "content": "policy"}], additional_context=[{"function": {"name": "large_schema", "description": "x" * 2000}}])


def test_governor_rejects_unusable_budgets():
    with pytest.raises(ValueError):
        UsageGovernor(context_token_budget=255)
    with pytest.raises(ValueError):
        UsageGovernor(output_token_budget=0)


def test_unchanged_context_is_encoded_once(monkeypatch):
    import omnix.governor as module
    original_dumps = module.json.dumps
    calls = []

    def counted(*args, **kwargs):
        calls.append(1)
        return original_dumps(*args, **kwargs)

    messages = [{"role": "user", "content": "Unicode café"}, {"role": "system", "content": "Policy"}]
    monkeypatch.setattr(module.json, "dumps", counted)
    decision = UsageGovernor().prepare(messages, additional_context=[{"name": "example"}])
    assert len(calls) == 1
    assert decision.messages == messages
    assert decision.original_prompt_tokens == decision.estimated_prompt_tokens
    assert decision.estimated_tokens_saved == 0


def test_only_exact_repeated_results_are_digested_once(monkeypatch):
    import omnix.governor as module

    original = module.hashlib.sha256
    calls = []

    def counted(data):
        calls.append(data)
        return original(data)

    monkeypatch.setattr(module.hashlib, "sha256", counted)
    text = "synthetic café " * 100
    messages = [{"role": "tool", "name": "read", "tool_call_id": str(index), "content": value}
                for index, value in enumerate((text, text + "different", text, text))]
    result = module.UsageGovernor().prepare(messages)
    assert calls == [text.encode("utf-8")]
    assert result.duplicate_tool_results == 2
    assert result.messages[1]["content"] == text + "different"
    assert result.messages[2]["content"] == result.messages[3]["content"]
    assert original(text.encode()).hexdigest() in result.messages[2]["content"]


def test_duplicate_markers_preserve_tool_identity_and_unicode_encoding():
    import hashlib
    import random

    randomizer = random.Random(42)
    contents = ["x" * 255, "y" * 256, "caf\u00e9" * 100, "\ud800" * 300, "\ufffd" * 300]
    messages = [{"role": "tool", "name": randomizer.choice(("read", "search")),
                 "tool_call_id": str(index), "content": randomizer.choice(contents)} for index in range(80)]
    expected, first = [], {}
    for message in messages:
        item = dict(message)
        content = item["content"]
        key = (item["name"], content)
        if len(content) >= 256 and key in first:
            digest = hashlib.sha256(content.encode("utf-8", errors="replace")).hexdigest()
            item["content"] = (f"[Exact duplicate of tool result {first[key]}; original result remains in this conversation. "
                               f"SHA-256 {digest}; {len(content)} characters.]")
        elif len(content) >= 256:
            first[key] = item["tool_call_id"]
        expected.append(item)
    decision = UsageGovernor(context_token_budget=100_000).prepare(messages)
    assert decision.messages == expected


def test_duplicate_accounting_matches_full_json_for_escaped_content():
    import json

    values = ['café "\\\n\t' * 100, '\ud800' * 300, '🚀' * 300]
    messages = [{"role": "tool", "name": "read", "tool_call_id": str(index), "content": value}
                for index, value in enumerate(values + values)]
    schemas = [{"name": "read", "description": 'quoted "schema"\n' * 50}]
    decision = UsageGovernor(context_token_budget=100_000).prepare(messages, schemas)

    def count(items):
        encoded = json.dumps({"messages": items, "additional_context": schemas},
                             ensure_ascii=False, separators=(",", ":"))
        return (len(encoded) + 3) // 4

    assert decision.original_prompt_tokens == count(messages)
    assert decision.estimated_prompt_tokens == count(decision.messages)
    assert decision.duplicate_tool_results == len(values)
