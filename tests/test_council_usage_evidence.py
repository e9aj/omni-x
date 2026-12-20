from concurrent.futures import TimeoutError
from threading import Event

import pytest

from omnix.config import Settings
from omnix.council import (Candidate, CouncilConfig, CouncilService, ModelRef, council_candidate_response,
                           council_usage_response, record_council_usage)
from omnix.providers import ProviderError
from omnix.routing import Route


@pytest.mark.parametrize("usage,expected", [
    ({"prompt_tokens": 4, "completion_tokens": 3}, (4, 3)),
    ({"input_tokens": 5, "output_tokens": 2}, (5, 2)),
    ({"prompt_tokens": True, "completion_tokens": 2}, None),
    ({"prompt_tokens": -1, "completion_tokens": 2}, None),
    ({"prompt_tokens": 4}, None),
    ({"prompt_tokens": 0, "completion_tokens": 0}, None),
    (None, None),
])
def test_council_only_records_complete_bounded_usage(usage, expected):
    class Client:
        def __init__(self, settings):
            self.settings = settings

        def complete(self, *_args, **_kwargs):
            return ({"choices": [{"message": {"content": "answer"}}], "usage": usage},
                    Route(self.settings.provider, self.settings.model))

    settings = Settings(provider="omniroute", model="m1", mode="FREE", free_models=["m1"])
    candidate = CouncilService(settings, Client).run([]).candidates[0]
    assert candidate.usage_reported is (expected is not None)
    events, records = [], []

    class Store:
        def event(self, *args):
            events.append(args)

        def record_usage(self, *args):
            records.append(args)

    record_council_usage(Store(), "task", candidate)
    if expected:
        assert records == [("task", "omniroute", "m1", *expected, 0.0)]
        assert not events
    else:
        assert not records
        assert events[0][1] == "provider_usage_unavailable"


def test_timeout_keeps_every_route_including_completed_but_unconsumed(monkeypatch):
    release = Event()

    class Client:
        def __init__(self, settings):
            self.settings = settings

        def complete(self, *_args, **_kwargs):
            if self.settings.model == "m3":
                release.wait(5)
            return ({"choices": [{"message": {"content": "answer"}}],
                     "usage": {"prompt_tokens": 4, "completion_tokens": 2}},
                    Route(self.settings.provider, self.settings.model))

    def timed_out(futures, **_kwargs):
        futures[1].result(timeout=3)
        yield futures[0]
        raise TimeoutError()

    monkeypatch.setattr("omnix.council.as_completed", timed_out)
    settings = Settings(provider="omniroute", model="m1", mode="FREE", free_models=["m1", "m2", "m3"])
    config = CouncilConfig(mode="council", models=tuple(ModelRef("omniroute", m) for m in ("m1", "m2", "m3")))
    try:
        result = CouncilService(settings, Client).run([], config)
        assert [item.model for item in result.candidates] == ["m1", "m2", "m3"]
        assert [item.usage_reported for item in result.candidates] == [True, True, False]
        assert result.candidates[2].error == "CouncilTimeout"
    finally:
        release.set()


def test_provider_error_text_never_reaches_council_results():
    class Client:
        def __init__(self, _settings):
            pass

        def complete(self, *_args, **_kwargs):
            raise ProviderError("synthetic sensitive response text")

    settings = Settings(provider="omniroute", model="m1", mode="FREE", free_models=["m1"])
    result = CouncilService(settings, Client).run([])
    assert result.candidates[0].error == "Council provider request failed"
    assert result.errors == ["Council provider request failed"]


def test_public_response_distinguishes_unavailable_from_reported_usage():
    unknown = Candidate("provider", "model", error="CouncilTimeout")
    assert council_candidate_response(unknown)["usage_reported"] is False
    assert council_usage_response(unknown)["input_tokens"] is None
    assert council_usage_response(unknown)["estimated_cost"] is None
    known = Candidate("provider", "model", input_tokens=3, output_tokens=2, usage_reported=True)
    assert council_candidate_response(known)["usage_reported"] is True
    assert council_usage_response(known)["output_tokens"] == 2
