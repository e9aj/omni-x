import pytest

from omnix import cli


@pytest.mark.parametrize("launch_fails", [False, True])
def test_background_cli_queues_before_starting_detached_worker(monkeypatch, capsys, launch_fails):
    calls = []

    class Service:
        def __init__(self, *_args, **_kwargs):
            pass

        def enqueue(self, prompt, *, start_worker):
            calls.append((prompt, start_worker))
            return "fixture-job"

        def close(self):
            calls.append("closed")

    def launch(*_args, **_kwargs):
        if launch_fails:
            raise OSError("fixture")
        calls.append("launched")

    monkeypatch.setattr(cli, "TaskService", Service)
    monkeypatch.setattr(cli, "load_settings", lambda: object())
    monkeypatch.setattr(cli.subprocess, "Popen", launch)
    assert cli.main(["background", "run", "fixture"]) == (1 if launch_fails else 0)
    assert calls[0] == ("fixture", False)
    assert calls[-1] == "closed"
    output = capsys.readouterr()
    assert "fixture-job" in (output.err if launch_fails else output.out)
