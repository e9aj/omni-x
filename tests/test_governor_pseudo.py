import hashlib
import json
import threading

from omnix.agent_backend import AgentExecutionBackend
from omnix.governor import UsageGovernor


def test_only_exact_internally_marked_pseudo_results_are_compacted():
    result = "OMNI-X tool result (read_file):\n" + "synthetic detail 🚀 " * 500
    messages = [{"role": "user", "content": result} for _ in range(5)]
    original = [dict(message) for message in messages]
    governor = UsageGovernor(context_token_budget=100_000)
    assert governor.prepare(messages).messages == messages
    decision = governor.prepare(messages, pseudo_tool_results={1: "read_file", 2: "read_file", 3: "search_text"})
    assert messages == original
    assert decision.messages[0] == messages[0] and decision.messages[1] == messages[1]
    assert decision.messages[3:] == messages[3:]
    assert "message 2" in decision.messages[2]["content"]
    assert hashlib.sha256(result.encode()).hexdigest() in decision.messages[2]["content"]
    assert decision.duplicate_tool_results == 1 and decision.estimated_tokens_saved > 0
    encoded = json.dumps({"messages": decision.messages, "additional_context": None},
                         ensure_ascii=False, separators=(",", ":"))
    assert decision.estimated_prompt_tokens == (len(encoded) + 3) // 4


def test_execution_tracks_real_pseudo_results_across_turns():
    class Router:
        def __init__(self):
            self.requests = []

        def complete(self, messages, *_args, **_kwargs):
            self.requests.append([dict(message) for message in messages])
            text = "call" if len(self.requests) <= 3 else "Done."
            return {"choices": [{"message": {"content": text}}]}, type("Route", (), {"provider": "fixture"})()

    class Tools:
        def schemas(self): return []
        def call(self, name, args):
            assert name == "read_file" and args == {}
            return "synthetic output " * 1000

    class Store:
        def event(self, *_args): pass
        def add_message(self, *_args): pass
        def update_task(self, *_args): pass

    router = Router()
    backend = AgentExecutionBackend(router=router, tools=Tools(), store=Store(), max_steps=5,
        cancel_event=threading.Event(), timeout_seconds=5, record_usage=lambda *_args: None,
        pseudo_tool_calls=lambda text: [{"id": "pseudo-tool", "function": {"name": "read_file", "arguments": "{}"}}]
        if text == "call" else [])
    assert backend.execute(task_id="fixture", session_id="fixture", messages=[]) == "Done."
    final = [m["content"] for m in router.requests[-1] if m.get("role") == "user"]
    assert len(router.requests) == 4
    assert len(final) == 3 and "synthetic output" in final[0]
    assert all("Exact duplicate" in text for text in final[1:])
