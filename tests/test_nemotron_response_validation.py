"""Local synthetic NIM responses must not masquerade as completed text."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from omnix.config import Settings
from omnix.providers import ModelClient, NVIDIA_NEMOTRON_MODEL, ProviderError


@pytest.mark.parametrize("method", ["complete", "stream"])
@pytest.mark.parametrize("case", ["wrong_model", "reasoning_only", "truncated", "valid"])
def test_local_response_requires_matching_model_and_final_text(method, case):
    seen = []

    class Fixture(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_GET(self):
            seen.append(self.path)
            self.send_response(200); self.end_headers()
            self.wfile.write(b'{"data":[{"id":"ultra-local"}]}')

        def do_POST(self):
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen.append(self.path)
            model = "unexpected-model" if case == "wrong_model" else "ultra-local"
            content = "" if case == "reasoning_only" else "final answer"
            finish = "length" if case == "truncated" else "stop"
            self.send_response(200); self.end_headers()
            if request.get("stream"):
                event = {"model": model, "choices": [{"delta": {"content": content, "reasoning_content": "synthetic reasoning"}, "finish_reason": finish}]}
                self.wfile.write(f"data: {json.dumps(event)}\n\ndata: [DONE]\n\n".encode())
            else:
                event = {"model": model, "choices": [{"message": {"role": "assistant", "content": content, "reasoning_content": "synthetic reasoning"}, "finish_reason": finish}]}
                self.wfile.write(json.dumps(event).encode())

    server = ThreadingHTTPServer(("127.0.0.1", 0), Fixture)
    thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
    try:
        endpoint = f"http://127.0.0.1:{server.server_port}/v1"
        settings = Settings(provider="nemotron-local", model=NVIDIA_NEMOTRON_MODEL, base_url=endpoint,
                            nemotron_local_endpoint=endpoint, nemotron_local_alias="ultra-local",
                            nemotron_local_alias_endpoint=endpoint, mode="SMART", allow_paid=True)
        client = ModelClient(settings)
        deltas = []
        call = lambda: (client.stream([{"role": "user", "content": "synthetic"}], on_delta=deltas.append)
                        if method == "stream" else client.complete([{"role": "user", "content": "synthetic"}]))
        if case == "valid":
            result = call()
            assert result["choices"][0]["message"]["content"] == "final answer"
        else:
            with pytest.raises(ProviderError):
                call()
            if case == "wrong_model":
                assert not deltas
        assert seen == ["/v1/models", "/v1/chat/completions"]
    finally:
        server.shutdown(); server.server_close(); thread.join()
