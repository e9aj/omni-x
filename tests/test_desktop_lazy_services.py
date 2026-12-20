from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import Mock

import pytest

from omnix.desktop_server import DesktopServer, Handler
from omnix.config import Settings
from omnix.store import Store
from omnix.task_service import TaskService


def test_optional_services_initialise_once_on_first_use(monkeypatch):
    import omnix.chatgpt_oauth as chatgpt
    import omnix.openrouter_oauth as openrouter
    import omnix.skills_manager as skills
    import omnix.integration_catalog as catalog

    auth, router, skill_manager = object(), object(), object()
    auth_factory = Mock(return_value=auth)
    router_factory = Mock(return_value=router)
    skills_factory = Mock(return_value=skill_manager)
    register = Mock(side_effect=lambda registry: registry)
    monkeypatch.setattr(chatgpt, "manager", auth_factory)
    monkeypatch.setattr(openrouter, "OpenRouterOAuthManager", router_factory)
    monkeypatch.setattr(skills, "SkillsManager", skills_factory)
    monkeypatch.setattr(catalog, "register_researched_integrations", register)
    server = DesktopServer(("127.0.0.1", 0), Handler)
    try:
        for factory in (auth_factory, router_factory, skills_factory, register):
            factory.assert_not_called()
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda _: server.chatgpt_oauth, range(32)))
        assert all(result is auth for result in results)
        auth_factory.assert_called_once_with()
        assert server.openrouter_oauth is router
        assert server.skills is skill_manager
        assert server.integrations.store is server.tasks.store
        router_factory.assert_called_once_with()
        skills_factory.assert_called_once_with(server._workspace)
        register.assert_called_once()
    finally:
        server.server_close()


def test_failed_optional_initialisation_can_be_retried(monkeypatch):
    import omnix.chatgpt_oauth as chatgpt
    result = object()
    factory = Mock(side_effect=[RuntimeError("fixture failure"), result])
    monkeypatch.setattr(chatgpt, "manager", factory)
    server = DesktopServer(("127.0.0.1", 0), Handler)
    try:
        try:
            _ = server.chatgpt_oauth
        except RuntimeError:
            pass
        else:
            raise AssertionError("initialisation should fail")
        assert server.chatgpt_oauth is result
        assert factory.call_count == 2
    finally:
        server.server_close()


def test_startup_benchmark_child_rejects_missing_synthetic_root(monkeypatch):
    from scripts.benchmark_desktop_initialisation import child
    monkeypatch.delenv("OMNIX_BENCHMARK_ROOT", raising=False)
    with pytest.raises(RuntimeError, match="disposable synthetic"):
        child()


def test_task_executor_is_created_once_only_on_demand_and_closed(tmp_path):
    store = Store(tmp_path / "lazy.sqlite3")
    service = TaskService(Settings(), store, tmp_path, max_workers=2)
    try:
        assert service._worker_pool is None
        with ThreadPoolExecutor(max_workers=8) as callers:
            pools = list(callers.map(lambda _: service._pool, range(24)))
        assert all(pool is pools[0] for pool in pools)
        assert pools[0].submit(lambda: 42).result(timeout=5) == 42
    finally:
        service.close()
        store.db.close()
    with pytest.raises(RuntimeError, match="stopping"):
        _ = service._pool


def test_idle_task_service_closes_without_creating_executor(tmp_path):
    store = Store(tmp_path / "idle.sqlite3")
    service = TaskService(Settings(), store, tmp_path)
    try:
        service.close()
        assert service._worker_pool is None
        with pytest.raises(RuntimeError, match="stopping"):
            _ = service._pool
    finally:
        store.db.close()
    with pytest.raises(ValueError, match="max_workers"):
        TaskService(Settings(), store, tmp_path, max_workers=0)


def test_authenticated_health_does_not_load_worker_executor(tmp_path):
    root = Path(__file__).resolve().parents[1]
    env = {key: os.environ[key] for key in ("PATH", "SystemRoot", "WINDIR", "TEMP", "TMP") if key in os.environ}
    env.update({key: str(tmp_path) for key in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA",
                                              "OMNIX_DATA_DIR", "OMNIX_VAULT_DIR", "OMNIX_SKILLS_DIR")})
    env["OMNIX_IPC_TOKEN"] = "benchmark-only"
    code = ("import runpy,sys; "
            "sample=runpy.run_path(sys.argv[1])['sample']; "
            "sample(__import__('pathlib').Path(sys.argv[2])); "
            "assert 'concurrent.futures.thread' not in sys.modules")
    subprocess.run([sys.executable, "-I", "-B", "-c", code, str(root / "scripts/benchmark_backend_startup.py"),
                    str(root / "src")], cwd=tmp_path, env=env, capture_output=True, text=True, check=True, timeout=30)
