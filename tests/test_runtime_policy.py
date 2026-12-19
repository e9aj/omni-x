from types import SimpleNamespace

from omnix.config import Settings
from omnix.runtime_policy import install_runtime_guards


def test_runtime_guards_recheck_permissions_and_free_catalogue():
    effective = Settings(provider="omniroute", model="free-a", mode="FREE", free_models=["free-a", "free-b"], tool_policy="allow")
    current = Settings(**effective.__dict__)
    runtime = SimpleNamespace(tools=SimpleNamespace(), router=SimpleNamespace())
    install_runtime_guards(runtime, effective, lambda: current)
    route = SimpleNamespace(provider="omniroute", model="free-a")
    assert runtime.tools.policy_guard() and runtime.router.route_guard(route)
    current.tool_policy = "ask"
    current.free_models = ["free-b"]
    assert not runtime.tools.policy_guard() and not runtime.router.route_guard(route)
    current.mode = "SMART"
    assert not runtime.router.route_guard(SimpleNamespace(provider="omniroute", model="free-b"))


def test_runtime_guards_fail_closed_when_policy_is_unavailable():
    def unavailable():
        raise RuntimeError("unavailable")

    runtime = SimpleNamespace(tools=SimpleNamespace(), router=SimpleNamespace())
    install_runtime_guards(runtime, Settings(), unavailable)
    assert not runtime.tools.policy_guard()
    assert not runtime.router.route_guard(SimpleNamespace(provider="openai", model="fixture"))
