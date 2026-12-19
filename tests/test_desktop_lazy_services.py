from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock

import pytest

from omnix.desktop_server import DesktopServer, Handler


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
