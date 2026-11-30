import pytest

from omnix.governor import UsageGovernor


def test_governor_preserves_policy_and_latest_user_with_bounded_context():
    governor = UsageGovernor(context_token_budget=256, output_token_budget=321)
    messages = [
        {"role": "system", "content": "policy"},
        {"role": "tool", "content": "old output " * 500},
        {"role": "assistant", "content": "old answer"},
        {"role": "user", "content": "latest request"},
    ]
    decision = governor.prepare(messages)
    assert decision.messages[0]["role"] == "system"
    assert decision.messages[-1]["content"] == "latest request"
    assert decision.estimated_prompt_tokens <= 256
    assert decision.max_output_tokens == 321


def test_governor_rejects_unusable_budgets():
    with pytest.raises(ValueError):
        UsageGovernor(context_token_budget=255)
    with pytest.raises(ValueError):
        UsageGovernor(output_token_budget=0)
