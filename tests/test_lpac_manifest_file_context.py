from types import SimpleNamespace

import pytest

from scripts import check_packaged_lpac_runtime_execute as diagnostic


def test_manifest_file_context_labels_are_bounded():
    assert diagnostic.manifest_file_context_label(1000) == "read_allowed default=created explicit_directory=created"
    assert diagnostic.manifest_file_context_label(1010) == "read_allowed default=access_denied explicit_directory=created"
    assert diagnostic.manifest_file_context_label(1011) == "read_allowed default=access_denied explicit_directory=access_denied"
    assert diagnostic.manifest_file_context_label(76) == "read_denied"
    assert diagnostic.manifest_file_context_label(77) == "read_failed"
    assert diagnostic.manifest_file_context_label(78) == "read_invalid"
    for code in (-1, 0, 75, 79, 1006, 1056, 1060, 2**32 - 1):
        with pytest.raises(ValueError):
            diagnostic.manifest_file_context_label(code)


def test_manifest_file_context_requires_host_positive_and_fixed_worker(monkeypatch, tmp_path):
    probe = tmp_path / "synthetic.exe"
    calls = []

    def host(arguments, **kwargs):
        calls.append(("host", arguments[1:]))
        assert kwargs["timeout"] == 20
        return SimpleNamespace(returncode=1000)

    class Worker:
        def __init__(self, executable, arguments, **kwargs):
            calls.append(("worker", arguments))
            assert executable == probe and kwargs == {"stage_bundle": True}

        def __enter__(self): return self
        def __exit__(self, *_): pass
        def wait(self, timeout):
            assert timeout == 20_000
            return 1011

    monkeypatch.setattr(diagnostic.subprocess, "run", host)
    monkeypatch.setattr(diagnostic, "LpacWorker", Worker)
    result = diagnostic.check_manifest_file_context(probe, {})
    assert result == "minimal manifest file/context: host=created lpac=read_allowed default=access_denied explicit_directory=access_denied"
    assert calls == [("host", ["runtime-actctx-file-control", "minimal"]),
                     ("worker", ("runtime-actctx-file-control", "minimal"))]
    monkeypatch.setattr(diagnostic.subprocess, "run", lambda *_a, **_kw: SimpleNamespace(returncode=71))
    with pytest.raises(ValueError, match="host control"):
        diagnostic.check_manifest_file_context(probe, {})
    assert len(calls) == 2
