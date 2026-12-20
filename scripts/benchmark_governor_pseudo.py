"""Reproducible synthetic context estimate for repeated pseudo-tool output."""
import json

from omnix.governor import UsageGovernor


def main():
    result = "OMNI-X tool result (read_file):\n" + "synthetic line of output\n" * 500
    messages = [{"role": "user", "content": result} for _ in range(20)]
    governor = UsageGovernor(context_token_budget=1_000_000)
    baseline = governor.prepare(messages)
    compact = governor.prepare(messages, pseudo_tool_results={i: "read_file" for i in range(len(messages))})
    print(json.dumps({"synthetic_results": len(messages), "baseline_estimated_tokens": baseline.estimated_prompt_tokens,
                      "compact_estimated_tokens": compact.estimated_prompt_tokens,
                      "estimated_tokens_saved": compact.estimated_tokens_saved,
                      "duplicate_results": compact.duplicate_tool_results}, sort_keys=True))


if __name__ == "__main__":
    main()
