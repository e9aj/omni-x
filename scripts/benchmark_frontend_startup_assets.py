"""Measure statically imported Vite entry JS/CSS in local production builds.

This is an asset-size comparison, not a browser timing or OS-cold benchmark.
Dynamic imports, HTML, images and fonts are excluded.
"""
from __future__ import annotations

import argparse
import gzip
import json
from pathlib import Path, PurePosixPath
import platform
import zlib


def startup_assets(directory: Path) -> dict:
    root = directory.resolve(strict=True)
    manifest_path = (root / ".vite" / "manifest.json").resolve(strict=True)
    if not manifest_path.is_relative_to(root):
        raise ValueError("Vite manifest is outside the build")
    if manifest_path.stat().st_size > 10_000_000:
        raise ValueError("Vite manifest exceeds the size limit")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(manifest, dict) or len(manifest) > 10_000:
        raise ValueError("Invalid Vite manifest")
    entries = [key for key, value in manifest.items() if isinstance(value, dict) and value.get("isEntry")]
    if len(entries) != 1:
        raise ValueError("Exactly one Vite entry is required")
    pending, visited, files = entries[:], set(), set()
    while pending:
        key = pending.pop()
        if key in visited:
            continue
        if not isinstance(key, str) or key not in manifest or not isinstance(manifest[key], dict):
            raise ValueError("Invalid static import")
        visited.add(key)
        item = manifest[key]
        imports, css = item.get("imports", []), item.get("css", [])
        if (not isinstance(imports, list) or not all(isinstance(v, str) for v in imports)
                or not isinstance(css, list) or not all(isinstance(v, str) for v in css)
                or not isinstance(item.get("file"), str)):
            raise ValueError("Invalid Vite asset metadata")
        pending.extend(imports)
        files.update([item["file"], *css])
    totals = {"javascript": {"files": 0, "bytes": 0, "gzip_bytes": 0},
              "css": {"files": 0, "bytes": 0, "gzip_bytes": 0}}
    for name in sorted(files):
        path = PurePosixPath(name)
        if (not name or "\\" in name or path.is_absolute() or ".." in path.parts
                or ":" in name or path.suffix not in {".js", ".css"}):
            raise ValueError("Invalid startup asset path")
        asset = (root / Path(*path.parts)).resolve(strict=True)
        if not asset.is_relative_to(root) or not asset.is_file() or asset.stat().st_size > 50_000_000:
            raise ValueError("Startup asset is outside the build or exceeds the size limit")
        data = asset.read_bytes()
        group = totals["javascript" if path.suffix == ".js" else "css"]
        group["files"] += 1
        group["bytes"] += len(data)
        group["gzip_bytes"] += len(gzip.compress(data, compresslevel=9, mtime=0))
    return totals


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path, help="Vite production dist directory")
    parser.add_argument("--baseline", type=Path, help="Optional comparable baseline dist directory")
    args = parser.parse_args()
    result = {"environment": {"python": platform.python_version(), "zlib": zlib.ZLIB_RUNTIME_VERSION,
                              "gzip_level": 9},
              "candidate": startup_assets(args.build)}
    if args.baseline:
        baseline = startup_assets(args.baseline)
        result["baseline"] = baseline
        result["change"] = {kind: {key: result["candidate"][kind][key] - baseline[kind][key]
                                   for key in baseline[kind]} for kind in baseline}
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
