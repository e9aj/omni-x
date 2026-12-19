"""Host/LPAC Guardian protocol checks with synthetic local source only."""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import threading
import time

import pytest

from omnix.guardian_isolated import review_python_secret_candidates_isolated
from omnix.guardian_isolated_worker import candidate_lines, review_request
from omnix.windows_lpac_worker import LpacUnavailable


def test_stateless_guardian_worker_returns_only_bounded_candidate_metadata():
    source = '# password = "commented-out"\npassword = "example-not-a-secret"\n'
    assert candidate_lines(source) == [2]
    request = json.dumps({"version": 1, "kind": "python_secret_candidates", "source": source}).encode() + b"\n"
    result = review_request(request)
    assert result == {"version": 1, "sha256": hashlib.sha256(source.encode()).hexdigest(),
                      "line_count": 2, "lines": [2]}
    assert "example-not-a-secret" not in json.dumps(result)
    for malformed in (b"{}\n", b'{"version":1,"kind":"python_secret_candidates","source":"x"}',
                      b'{"version":true,"kind":"python_secret_candidates","source":"x"}\n',
                      b'{"version":1,"version":1,"kind":"python_secret_candidates","source":"x"}\n',
                      b'{"version":1,"kind":"unexpected","source":"x"}\n'):
        with pytest.raises(ValueError):
            review_request(malformed)

    child = subprocess.run([sys.executable, "-m", "omnix.guardian_isolated_worker"], input=request,
                           capture_output=True, timeout=5)
    assert child.returncode == 0 and json.loads(child.stdout) == result
    bad = subprocess.run([sys.executable, "-m", "omnix.guardian_isolated_worker"], input=b"not-json\n",
                         capture_output=True, timeout=5)
    assert bad.returncode == 1 and bad.stdout in {
        b'{"error":"Guardian isolated review failed"}\n',
        b'{"error":"Guardian isolated review failed"}\r\n',
    }


def test_guardian_product_gate_blocks_without_reading(tmp_path):
    with pytest.raises(LpacUnavailable, match="not yet verified"):
        review_python_secret_candidates_isolated(tmp_path, "missing.py")


def test_guardian_requires_both_product_verification_gates(monkeypatch):
    import omnix.guardian_isolated as isolated
    import omnix.windows_lpac_worker as runtime

    monkeypatch.setattr(isolated, "PRODUCT_LPAC_GUARDIAN_VERIFIED", True)
    assert not isolated.isolated_guardian_ready()
    monkeypatch.setattr(runtime, "PRODUCT_LPAC_RUNTIME_VERIFIED", True)
    assert isolated.isolated_guardian_ready()
    monkeypatch.setattr(isolated, "PRODUCT_LPAC_GUARDIAN_VERIFIED", False)
    assert not isolated.isolated_guardian_ready()


def test_guardian_forwards_caller_lifetime_to_owned_exchange(monkeypatch, tmp_path):
    import omnix.guardian_isolated as isolated

    (tmp_path / "fixture.py").write_text('value = "ordinary fixture"\n', encoding="utf-8")
    event = threading.Event()
    deadline = time.monotonic() + 5
    monkeypatch.setattr(isolated, "PRODUCT_LPAC_GUARDIAN_VERIFIED", True)
    monkeypatch.setattr(isolated.windows_lpac_worker, "PRODUCT_LPAC_RUNTIME_VERIFIED", True)

    def exchange(request, *, cancel_event, deadline):
        assert cancel_event is event
        assert deadline == expected_deadline
        return json.dumps(review_request(request)).encode() + b"\n"

    expected_deadline = deadline
    monkeypatch.setattr(isolated, "_exchange_lpac", exchange)
    result = isolated.review_python_secret_candidates_isolated(
        tmp_path, "fixture.py", cancel_event=event, deadline=deadline)
    assert result["findings"] == []


def test_guardian_host_validates_lpac_response_before_recording(monkeypatch, tmp_path):
    import omnix.guardian_isolated as isolated

    marker = "example-not-a-secret"
    fixture = tmp_path / "fixture.py"
    fixture.write_text(f'password = "{marker}"\n', encoding="utf-8")
    monkeypatch.setattr(isolated, "PRODUCT_LPAC_GUARDIAN_VERIFIED", True)
    monkeypatch.setattr(isolated.windows_lpac_worker, "PRODUCT_LPAC_RUNTIME_VERIFIED", True)
    seen = []

    def exchange(request: bytes, **_policy) -> bytes:
        value = json.loads(request)
        seen.append(value)
        return json.dumps(review_request(request), separators=(",", ":")).encode() + b"\n"

    monkeypatch.setattr(isolated, "_exchange_lpac", exchange)
    result = isolated.review_python_secret_candidates_isolated(tmp_path, "fixture.py")
    assert seen[0] == {"version": 1, "kind": "python_secret_candidates", "source": fixture.read_bytes().decode("utf-8")}
    assert set(result) == {"path", "sha256", "bytes", "line_count", "rule_set", "findings"}
    assert result["findings"][0]["line"] == 1 and marker not in json.dumps(result)

    def forged(request: bytes, **_policy) -> bytes:
        valid = review_request(request)
        return json.dumps(valid | {"lines": [2]}).encode() + b"\n"

    monkeypatch.setattr(isolated, "_exchange_lpac", forged)
    with pytest.raises(LpacUnavailable, match="host verification"):
        isolated.review_python_secret_candidates_isolated(tmp_path, "fixture.py")
    monkeypatch.setattr(isolated, "_exchange_lpac", lambda _request, **_policy: b'{"version":1,"version":1}\n')
    with pytest.raises(LpacUnavailable, match="response is invalid"):
        isolated.review_python_secret_candidates_isolated(tmp_path, "fixture.py")
