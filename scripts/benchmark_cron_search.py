"""Compare bounded cron search with the previous minute-by-minute algorithm."""
import datetime as dt
from statistics import median
from time import perf_counter

from omnix.scheduling import _next_cron_occurrence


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


def main():
    start = dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc)
    fields = ["0", "0", "31", "2", "*"]
    sets = [{0}, {0}, {31}, {2}, set(range(8))]
    samples = {}
    for label, search in (("minute_reference", reference), ("calendar_search", _next_cron_occurrence)):
        timings = []
        for _ in range(3):
            begin = perf_counter()
            try:
                search(start, fields, sets, 60 * 24 * 366 * 5)
            except ValueError:
                pass
            else:
                raise AssertionError("February 31 must not occur")
            timings.append((perf_counter() - begin) * 1000)
        samples[label] = {"milliseconds": timings, "median_ms": median(timings)}
    print(samples)


if __name__ == "__main__":
    main()
