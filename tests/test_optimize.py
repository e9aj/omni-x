import pytest

from omnix.optimize import PromptCache, compress_terminal_output, estimate_tokens, select_relevant_context, truncate_to_budget


def test_bounded_output_retains_exact_final_diagnostic():
    source = "\n".join([f"line {n}: " + "x" * 20 for n in range(100)] + ["ERROR: synthetic failure"])
    result = compress_terminal_output(source, max_lines=10, max_chars=200, retain_diagnostic_tail=True)
    assert result.startswith("line 0:")
    assert result.endswith("ERROR: synthetic failure")
    assert "[intervening " in result and " characters omitted]" in result
    assert len(result) <= 200 and len(result.splitlines()) <= 10
    assert "ERROR: synthetic failure" not in compress_terminal_output(source, max_lines=10, max_chars=200)
    assert compress_terminal_output("first\nERROR: synthetic") == "first\nERROR: synthetic"


def test_oversized_diagnostic_does_not_exceed_limits():
    source = "start\n" + "x\n" * 100 + "ERROR: " + "x" * 500
    result = compress_terminal_output(source, max_lines=8, max_chars=120, retain_diagnostic_tail=True)
    assert len(result) <= 120


@pytest.mark.parametrize("budget", [1, 4, 5, 10, 50])
def test_truncation_including_marker_stays_within_budget(budget):
    assert estimate_tokens(truncate_to_budget("x" * 1000, budget)) <= budget


def test_context_selection_rejects_empty_budget_and_stays_bounded():
    with pytest.raises(ValueError):
        select_relevant_context("query", [("one", "text")], token_budget=0)
    selected = select_relevant_context("query", [("one", "query " * 500), ("two", "query " * 500)], token_budget=20)
    assert sum(estimate_tokens(text) for _, text in selected) <= 20


def test_compression_only_removes_repetition():
    output = "Progress: 2/10\n" * 10 + "ERROR: keep this"
    result = compress_terminal_output(output)
    assert "ERROR: keep this" in result
    assert "repeated progress line omitted: 9 copies" in result
    assert estimate_tokens(result) < estimate_tokens(output)


def test_compression_preserves_repeated_failure_source_and_short_runs():
    output = ("same source line\n" * 10 + "ERROR: denied\n" * 6
              + "Progress: 2/10\n" * 3)
    result = compress_terminal_output(output)
    assert result.splitlines() == output.splitlines()
    assert "omitted" not in result


def test_terminal_output_caps_disclose_omissions():
    with pytest.raises(ValueError, match="positive"):
        compress_terminal_output("x", max_lines=0)
    with pytest.raises(ValueError, match="positive"):
        compress_terminal_output("x", max_chars=0)
    assert compress_terminal_output("one\ntwo\nthree", max_lines=2).endswith("[remaining 1 lines omitted]")
    bounded = compress_terminal_output("x" * 100, max_chars=40)
    assert len(bounded) <= 40
    assert bounded.endswith(f"[remaining {100 - bounded.index('[')} characters omitted]")
    with pytest.raises(ValueError, match="cannot disclose omissions"):
        compress_terminal_output("x" * 100, max_chars=8)


def test_context_selection_and_cache_are_bounded():
    selected = select_relevant_context("python installer", [("a", "garden herbs"), ("b", "python Windows installer")], token_budget=20)
    assert selected[0][0] == "b"
    assert estimate_tokens(selected[0][1]) <= 20
    cache = PromptCache(max_entries=1)
    cache.put("omniroute", "free", [{"role": "user", "content": "hi"}], {}, "answer")
    assert cache.get("omniroute", "free", [{"role": "user", "content": "hi"}], {}) == "answer"
