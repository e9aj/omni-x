import json

from omnix.governor import UsageGovernor


def call(ident, name="read_file"):
    return {"role": "assistant", "tool_calls": [{"id": ident, "type": "function",
            "function": {"name": name, "arguments": "{}"}}]}


def test_native_unnamed_tool_results_are_deduplicated_without_changing_instructions():
    content = "fixture file line\\n" * 500
    messages = [{"role": "system", "content": content}, {"role": "user", "content": content},
                call("first"), {"role": "tool", "tool_call_id": "first", "content": content},
                call("second"), {"role": "tool", "tool_call_id": "second", "content": content}]
    result = UsageGovernor(context_token_budget=100_000).prepare(messages)
    assert result.duplicate_tool_results == 1
    assert result.messages[:5] == messages[:5]
    assert "first" in result.messages[5]["content"]
    assert result.messages[5]["tool_call_id"] == "second"
    assert result.messages[2] == messages[2] and result.messages[4] == messages[4]
    def size(items):
        return (len(json.dumps({"messages": items, "additional_context": None}, ensure_ascii=False, separators=(",", ":"))) + 3) // 4
    assert result.estimated_tokens_saved == size(messages) - size(result.messages) > 1000
    assert result.estimated_prompt_tokens == size(result.messages)


def test_ambiguous_future_and_different_tool_names_are_not_inferred():
    content = "x" * 2000
    messages = [call("same"), {"role": "tool", "tool_call_id": "same", "content": content},
                call("same", "search"), {"role": "tool", "tool_call_id": "later", "content": content}, call("later")]
    result = UsageGovernor(context_token_budget=100_000).prepare(messages)
    assert result.messages == messages and result.duplicate_tool_results == 0
