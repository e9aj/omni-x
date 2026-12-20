import importlib.util
import json
from pathlib import Path
import subprocess
import sys

import pytest


SPEC = importlib.util.spec_from_file_location(
    "frontend_asset_benchmark", Path(__file__).resolve().parents[1] / "scripts/benchmark_frontend_startup_assets.py")
BENCHMARK = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BENCHMARK)


def build(tmp_path, manifest):
    (tmp_path / ".vite").mkdir()
    (tmp_path / ".vite/manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    for name, content in {"entry.js": "entry", "shared.js": "shared", "style.css": "style", "lazy.js": "lazy"}.items():
        (tmp_path / name).write_text(content, encoding="utf-8")
    return tmp_path


def test_counts_static_assets_once_and_excludes_dynamic_imports(tmp_path):
    root = build(tmp_path, {
        "entry": {"file": "entry.js", "isEntry": True, "imports": ["shared"], "dynamicImports": ["lazy"], "css": ["style.css"]},
        "shared": {"file": "shared.js", "imports": ["entry"], "css": ["style.css"]},
        "lazy": {"file": "lazy.js", "isDynamicEntry": True},
    })
    result = BENCHMARK.startup_assets(root)
    assert result["javascript"]["files"] == 2
    assert result["javascript"]["bytes"] == 11
    assert result["css"]["files"] == 1
    assert result == BENCHMARK.startup_assets(root)


@pytest.mark.parametrize("file", ["../outside.js", "C:/outside.js", "assets\\entry.js", "entry.exe"])
def test_rejects_invalid_asset_paths(tmp_path, file):
    root = build(tmp_path, {"entry": {"file": file, "isEntry": True}})
    with pytest.raises(ValueError, match="Invalid startup asset path"):
        BENCHMARK.startup_assets(root)


def test_rejects_missing_static_import(tmp_path):
    root = build(tmp_path, {"entry": {"file": "entry.js", "isEntry": True, "imports": ["missing"]}})
    with pytest.raises(ValueError, match="Invalid static import"):
        BENCHMARK.startup_assets(root)


def test_cli_reports_compression_environment_and_comparison(tmp_path):
    baseline, candidate = tmp_path / "baseline", tmp_path / "candidate"
    baseline.mkdir()
    candidate.mkdir()
    build(baseline, {"entry": {"file": "entry.js", "isEntry": True, "imports": ["shared"]},
                     "shared": {"file": "shared.js"}})
    build(candidate, {"entry": {"file": "entry.js", "isEntry": True}})
    output = subprocess.check_output([sys.executable, str(SPEC.origin), str(candidate), "--baseline", str(baseline)], text=True)
    result = json.loads(output)
    assert result["environment"]["gzip_level"] == 9
    assert result["change"]["javascript"]["files"] == -1
    assert result["change"]["javascript"]["bytes"] == -6
