from concurrent.futures import ThreadPoolExecutor
from threading import BoundedSemaphore, Event

from omnix.config import Settings
from omnix.council import CouncilConfig, CouncilService, ModelRef
from omnix.provider_process import ProviderCleanupError
from omnix.routing import Route


def settings():
    return Settings(provider="omniroute", model="m1", mode="FREE", free_models=["m1", "m2", "m3"])


def test_council_capacity_is_shared_across_requests(monkeypatch):
    entered, release = Event(), Event()
    monkeypatch.setattr("omnix.council._COUNCIL_SLOTS", BoundedSemaphore(1))

    class Client:
        def __init__(self, config):
            self.config = config

        def complete(self, *_args, **_kwargs):
            entered.set()
            assert release.wait(5)
            return ({"choices": [{"message": {"content": "answer"}}]}, Route("omniroute", "m1"))

    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(CouncilService(settings(), Client).run, [])
        try:
            assert entered.wait(3)
            second = CouncilService(settings(), Client).run([])
            assert second.candidates[0].error == "Council capacity unavailable; retry later"
        finally:
            release.set()
        assert first.result(timeout=3).answer == "answer"


def test_timeout_cancels_owned_provider_and_prevents_queued_dispatch(monkeypatch):
    stopped = Event()
    calls = []

    def execute(config, _messages, _tools, _parameters, _delta, cancel, *, deadline):
        calls.append((config.model, deadline))
        assert cancel.wait(3)
        stopped.set()
        raise RuntimeError("cancelled")

    monkeypatch.setattr("omnix.routing.execute_provider", execute)
    config = CouncilConfig(mode="council", max_concurrency=1, timeout_seconds=0.1,
                           models=tuple(ModelRef("omniroute", model) for model in ("m1", "m2", "m3")))
    result = CouncilService(settings()).run([], config)
    assert stopped.wait(3)
    assert len(calls) == 1 and calls[0][0] == "m1" and calls[0][1] is not None
    assert len(result.candidates) == 3


def test_unverified_worker_cleanup_blocks_further_council_dispatch(monkeypatch):
    monkeypatch.setattr("omnix.council._COUNCIL_CLEANUP_UNVERIFIED", Event())
    calls = []

    def execute(*_args, **_kwargs):
        calls.append(True)
        raise ProviderCleanupError("synthetic cleanup failure")

    monkeypatch.setattr("omnix.routing.execute_provider", execute)
    service = CouncilService(settings())
    first, second = service.run([]), service.run([])
    assert calls == [True]
    assert "cleanup is unverified" in first.candidates[0].error
    assert "cleanup is unverified" in second.candidates[0].error
