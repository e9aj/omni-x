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


def test_oversized_metadata_and_many_empty_messages_fail_closed():
    governor = UsageGovernor(context_token_budget=256)
    with pytest.raises(ValueError, match="context exceeds"):
        governor.prepare([{"role": "assistant", "tool_calls": [{"arguments": "x" * 2000}]}])
    with pytest.raises(ValueError, match="context exceeds"):
        governor.prepare([{"role": "user", "content": ""}] * 500)


def test_governor_rejects_unusable_budgets():
    with pytest.raises(ValueError):
        UsageGovernor(context_token_budget=255)
    with pytest.raises(ValueError):
        UsageGovernor(output_token_budget=0)
