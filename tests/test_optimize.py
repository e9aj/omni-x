import pytest

from omnix.optimize import PromptCache, compress_terminal_output, estimate_tokens, select_relevant_context, truncate_to_budget


@pytest.mark.parametrize("budget", [1, 4, 5, 10, 50])
def test_truncation_including_marker_stays_within_budget(budget):
    assert estimate_tokens(truncate_to_budget("x" * 1000, budget)) <= budget


def test_context_selection_rejects_empty_budget_and_stays_bounded():
    with pytest.raises(ValueError):
        select_relevant_context("query", [("one", "text")], token_budget=0)
    selected = select_relevant_context("query", [("one", "query " * 500), ("two", "query " * 500)], token_budget=20)
    assert sum(estimate_tokens(text) for _, text in selected) <= 20


def test_compression_only_removes_repetition():
    output = "same\n" * 10 + "ERROR: keep this"
    result = compress_terminal_output(output)
    assert "ERROR: keep this" in result
    assert "repeated line omitted" in result


def test_context_selection_and_cache_are_bounded():
    selected = select_relevant_context("python installer", [("a", "garden herbs"), ("b", "python Windows installer")], token_budget=20)
    assert selected[0][0] == "b"
    assert estimate_tokens(selected[0][1]) <= 20
    cache = PromptCache(max_entries=1)
    cache.put("omniroute", "free", [{"role": "user", "content": "hi"}], {}, "answer")
    assert cache.get("omniroute", "free", [{"role": "user", "content": "hi"}], {}) == "answer"
