import json
import os
import subprocess
import sys
import time
from dataclasses import asdict
from pathlib import Path

import pytest

from omnix import cli
from omnix.config import Settings
from omnix.store import Store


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


@pytest.mark.parametrize("command", ["schedule", "delegate"])
def test_cli_hands_schedules_and_delegations_to_worker(monkeypatch, command):
    calls = []

    class Service:
        def __init__(self, *_args, **_kwargs): pass
        def schedule(self, _prompt, _when, *, start_worker):
            calls.append(start_worker)
            return "fixture-schedule"
        def delegate(self, _parent, _tasks, *, start_worker):
            calls.append(start_worker)
            return ["fixture-child"]
        def close(self): pass

    monkeypatch.setattr(cli, "TaskService", Service)
    monkeypatch.setattr(cli, "load_settings", lambda: object())
    monkeypatch.setattr(cli.subprocess, "Popen", lambda *_args, **_kwargs: calls.append("launched"))
    args = ["schedule", "add", "fixture", "every 1h"] if command == "schedule" else ["delegate", "parent", "fixture"]
    assert cli.main(args) == 0
    assert calls == [False, "launched"]


@pytest.mark.skipif(os.environ.get("OMNIX_RUN_PROVIDER_PROCESS_TESTS") != "1", reason="real process test runs in hosted CI")
def test_detached_cli_handoff_runs_without_foreground_cancellation(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    settings = Settings(provider="openai", mode="FREE", allow_paid=False, retry_limit=0, max_steps=1)
    (data / "config.json").write_text(json.dumps(asdict(settings)), encoding="utf-8")
    allowed = {"PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "COMSPEC", "TEMP", "TMP"}
    env = {key: value for key, value in os.environ.items() if key.upper() in allowed}
    # Child processes must exercise this checkout even when an editable install
    # points to a different checkout. Do not inherit the caller's Python path.
    env.update({"OMNIX_DATA_DIR": str(data), "HOME": str(tmp_path), "USERPROFILE": str(tmp_path),
                "APPDATA": str(tmp_path), "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")})
    result = subprocess.run([sys.executable, "-m", "omnix.cli", "background", "run", "fixture"],
                            env=env, capture_output=True, text=True, timeout=30, check=True)
    job = result.stdout.strip().split("Job: ")[-1].strip()
    assert job and len(job) < 80
    store = Store(data / "omnix.sqlite3")
    try:
        deadline = time.monotonic() + 20
        row = store.job(job)
        while row and row["state"] in {"queued", "running"} and time.monotonic() < deadline:
            time.sleep(0.1)
            row = store.job(job)
        # No credentials or paid route are supplied; the worker must run and
        # fail safely rather than being cancelled by the foreground CLI.
        assert row and row["state"] == "failed"
    finally:
        store.db.close()
