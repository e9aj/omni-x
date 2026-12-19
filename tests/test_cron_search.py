import datetime as dt
import random

import pytest

from omnix.scheduling import _next_cron_occurrence, parse_schedule


def reference(candidate, fields, sets, minutes):
    for _ in range(minutes):
        weekday = (candidate.weekday() + 1) % 7
        day = candidate.day in sets[2]
        week = weekday in sets[4] or (weekday == 0 and 7 in sets[4])
        day_ok = (day or week) if fields[2] != "*" and fields[4] != "*" else (day and week)
        if candidate.minute in sets[0] and candidate.hour in sets[1] and candidate.month in sets[3] and day_ok:
            return candidate
        candidate += dt.timedelta(minutes=1)
    raise ValueError("no occurrence")


def test_skipped_search_matches_minute_reference():
    rng = random.Random(8942)
    ranges = (range(60), range(24), range(1, 32), range(1, 13), range(8))
    for _ in range(100):
        start = dt.datetime(2028, 2, 27, tzinfo=dt.timezone.utc) + dt.timedelta(minutes=rng.randrange(4000))
        sets = [set(rng.sample(list(values), rng.randint(1, len(values)))) for values in ranges]
        fields = ["*", "*", "*" if len(sets[2]) == 31 else "restricted", "*",
                  "*" if len(sets[4]) == 8 else "restricted"]
        try:
            expected = reference(start, fields, sets, 3000)
        except ValueError:
            with pytest.raises(ValueError):
                _next_cron_occurrence(start, fields, sets, 3000)
        else:
            assert _next_cron_occurrence(start, fields, sets, 3000) == expected


def test_search_includes_last_minute_and_sunday_seven():
    start = dt.datetime(2028, 2, 27, 23, 58, tzinfo=dt.timezone.utc)
    fields = ["0", "0", "*", "*", "1"]
    sets = [{0}, {0}, set(range(1, 32)), set(range(1, 13)), {1}]
    assert _next_cron_occurrence(start, fields, sets, 3) == start + dt.timedelta(minutes=2)
    with pytest.raises(ValueError):
        _next_cron_occurrence(start, fields, sets, 2)
    sunday = dt.datetime(2028, 2, 27, tzinfo=dt.timezone.utc)
    sets = [{0}, {0}, set(range(1, 32)), set(range(1, 13)), {7}]
    assert _next_cron_occurrence(sunday, ["0", "0", "*", "*", "7"], sets, 1) == sunday
    with pytest.raises(ValueError, match="no occurrence"):
        parse_schedule("0 0 31 2 *")
