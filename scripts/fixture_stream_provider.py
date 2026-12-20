"""Loopback-only SSE provider used by isolated packaged desktop smoke tests."""
from __future__ import annotations

import argparse
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path == "/v1/models":
            # The packaged runtime independently verifies the gateway catalogue
            # before sending. These two synthetic routes are explicitly free.
            payload = json.dumps({"data": [{"id": model, "free": True,
                                            "pricing": {"prompt": "0", "completion": "0"},
                                            "capabilities": {"tool_calling": True}}
                                           for model in ("fixture-free", "fixture-free-alt")]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        if self.path != "/status":
            self.send_error(404)
            return
        with self.server.request_lock:
            request_count = self.server.request_count
            request_models = list(self.server.request_models)
        payload = json.dumps({
            "fixture": "omnix-local-provider-v1",
            "accepted": self.server.accepted.is_set(),
            "waiting_for_release": self.server.waiting.is_set(),
            "request_count": request_count,
            "request_models": request_models,
        }).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_POST(self) -> None:
        if self.path == "/release" and self.server.mode == "gate-first" and self.server.accepted.is_set():
            self.server.released.set()
            self.send_response(204)
            self.end_headers()
            return
        length = int(self.headers.get("Content-Length", "0"))
        if self.path != "/v1/chat/completions" or length <= 0 or length > 1_000_000:
            self.send_error(400)
            return
        payload = json.loads(self.rfile.read(length))
        if not isinstance(payload, dict):
            self.send_error(400)
            return
        model = payload.get("model")
        with self.server.request_lock:
            self.server.request_count += 1
            if isinstance(model, str) and len(model) <= 200 and len(self.server.request_models) < 16:
                self.server.request_models.append(model)
        self.server.accepted.set()
        # A fixed synthetic tool is available only for an exact test sentinel.
        # Ordinary fixture prompts always receive the harmless text response.
        messages = payload.get("messages")
        tools = payload.get("tools")
        fixture_tool = (isinstance(messages, list) and messages and isinstance(messages[-1], dict)
                        and messages[-1].get("role") == "user"
                        and messages[-1].get("content") == "__omnix_fixture_tool_call__"
                        and isinstance(tools, list) and any(isinstance(tool, dict)
                            and isinstance(tool.get("function"), dict)
                            and tool["function"].get("name") == "fixture_echo" for tool in tools))
        if fixture_tool:
            call = {"id": "fixture-call", "type": "function",
                    "function": {"name": "fixture_echo", "arguments": "{}"}}
            if payload.get("stream"):
                event = {"model": model, "choices": [{"index": 0, "delta": {
                    "tool_calls": [{"index": 0, **call}]}, "finish_reason": "tool_calls"}]}
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                self.wfile.write(b"data: " + json.dumps(event).encode() + b"\n\ndata: [DONE]\n\n")
            else:
                result = {"model": model, "choices": [{"index": 0, "message": {
                    "role": "assistant", "content": None, "tool_calls": [call]}, "finish_reason": "tool_calls"}]}
                data = json.dumps(result).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            return
        if not payload.get("stream"):
            response = {
                "id": "chatcmpl-omnix-fixture",
                "object": "chat.completion",
                "model": "fixture-free",
                "choices": [{
                    "index": 0,
                    "message": {"role": "assistant", "content": "fixture response"},
                    "finish_reason": "stop",
                }],
                "usage": {"prompt_tokens": 10, "completion_tokens": 3, "total_tokens": 13},
            }
            encoded = json.dumps(response).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)
            return
        if self.server.mode == "stall-headers":
            time.sleep(60)
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for text in ("fixture ", "response"):
            event = {"model": "fixture-free", "choices": [{"index": 0, "delta": {"content": text}}]}
            self.wfile.write(b"data: " + json.dumps(event).encode() + b"\n\n")
            self.wfile.flush()
            if text == "fixture ":
                if self.server.mode == "gate-first":
                    if self.server.released.is_set():
                        time.sleep(5)
                    else:
                        self.server.waiting.set()
                        try:
                            if not self.server.released.wait(timeout=45):
                                return
                        finally:
                            self.server.waiting.clear()
                else:
                    time.sleep(60 if self.server.mode == "stall-stream" else 5)
        self.wfile.write(b"data: [DONE]\n\n")
        self.wfile.flush()

    def log_message(self, *_args: object) -> None:
        pass


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--mode", choices=("normal", "stall-headers", "stall-stream", "gate-first"), default="normal")
    args = parser.parse_args()
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    server.daemon_threads = True
    server.mode = args.mode
    server.accepted = threading.Event()
    server.released = threading.Event()
    server.waiting = threading.Event()
    server.request_lock = threading.Lock()
    server.request_count = 0
    server.request_models = []
    server.serve_forever()


if __name__ == "__main__":
    main()
