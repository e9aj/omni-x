from pathlib import Path

import pytest

from scripts import compare_backend_startup as benchmark


def test_comparison_alternates_fresh_directories_without_exposing_paths(tmp_path, monkeypatch):
    sources = [tmp_path / name for name in ("baseline", "candidate")]
    for source in sources:
        (source / "omnix").mkdir(parents=True)
        (source / "omnix" / "desktop_server.py").write_text("", encoding="utf-8")
    calls = []

    def sample(source, directory):
        assert directory.is_dir()
        calls.append((source, directory))
        return {"health_ready_ms": float(len(calls))}

    monkeypatch.setattr(benchmark, "sample", sample)
    result = benchmark.compare(*sources, 3)
    assert [source for source, _ in calls] == [sources[0], sources[1], sources[1], sources[0], sources[0], sources[1]]
    assert len({directory for _, directory in calls}) == 6
    assert result["medians_ms"] == {"baseline": {"health_ready_ms": 4}, "candidate": {"health_ready_ms": 3}}
    assert str(tmp_path) not in str(result)


def test_comparison_rejects_invalid_sources_and_pair_counts(tmp_path):
    with pytest.raises(ValueError):
        benchmark.compare(tmp_path, tmp_path, 1)
    with pytest.raises(ValueError):
        benchmark.compare(tmp_path, tmp_path, 2)
    with pytest.raises(ValueError):
        benchmark.summarise([])
