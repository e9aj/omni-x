import json
import random

import pytest

from omnix.governor import UsageGovernor


def full_length(messages, context):
    return len(json.dumps({"messages": messages, "additional_context": context},
                          ensure_ascii=False, separators=(",", ":")))


def test_large_cached_lengths_match_full_json_with_escapes_and_metadata():
    randomizer = random.Random(41)
    values = ['café "\\\n\t' * 800, "🚀" * 5000, "\ud800" * 5000, "plain" * 1000]
    governor = UsageGovernor(context_token_budget=1_000_000)
    for _ in range(30):
        messages = [{"role": randomizer.choice(["user", "tool"]), "content": randomizer.choice(values),
                     "metadata": {"nested": [True, 1, None, '"\\']}} for _ in range(8)]
        context = [{"name": "read", "description": "é\n"}]
        assert governor._request_characters(messages, context) == full_length(messages, context)
    assert len(governor._content_lengths) == len(values)


def test_cache_is_bounded_and_isolated_to_governor():
    governor = UsageGovernor(context_token_budget=1_000_000)
    for index in range(150):
        messages = [{"role": "user", "content": str(index) + "x" * 16_000}]
        assert governor._request_characters(messages, None) == full_length(messages, None)
    assert len(governor._content_lengths) <= 128
    assert governor._cached_characters <= 2_000_000
    assert not UsageGovernor()._content_lengths


def test_cached_duplicate_accounting_matches_full_request_and_budget():
    content = 'quoted "text" café\n' * 500
    messages = [{"role": "tool", "name": "read", "tool_call_id": str(index), "content": content}
                for index in range(3)]
    governor = UsageGovernor(context_token_budget=100_000)
    for _ in range(2):
        decision = governor.prepare(messages, [{"name": "read"}])
        assert decision.original_prompt_tokens == (full_length(messages, [{"name": "read"}]) + 3) // 4
        assert decision.estimated_prompt_tokens == (full_length(decision.messages, [{"name": "read"}]) + 3) // 4
        assert decision.duplicate_tool_results == 2
    with pytest.raises(ValueError, match="context exceeds"):
        UsageGovernor(context_token_budget=256).prepare(messages)
