from concurrent.futures import ThreadPoolExecutor

import pytest

from omnix.request_budget import RequestBudget


def test_concurrent_reservations_never_exceed_shared_limit():
    budget = RequestBudget(7)
    with ThreadPoolExecutor(max_workers=20) as pool:
        results = list(pool.map(lambda _: budget.reserve(), range(100)))
    assert sum(results) == 7
    assert budget.remaining == 0
    assert not budget.reserve()


@pytest.mark.parametrize("value", [True, 0, -1, 1001, 1.5, "2"])
def test_invalid_limits_are_rejected(value):
    with pytest.raises(ValueError):
        RequestBudget(value)
