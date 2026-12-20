"""Compare full-scan and targeted skill verification on synthetic packages."""
from __future__ import annotations

import json
import os
import statistics
import tempfile
import time
from pathlib import Path

from omnix import skills_manager as skills


def legacy_context(manager: skills.SkillsManager, prompt: str):
    """Previous full-scan path for these permission-free synthetic fixtures."""
    tokens = {part.lower().strip(".,:;!?()[]{}\"") for part in prompt.split() if len(part) > 3}
    blocks, names = [], []
    for item in manager.browse():
        if not item.enabled:
            continue
        record = next((entry for entry in manager.browse() if entry.name == item.name), None)
        if record is None:
            continue
        reviewed = skills._package_snapshot(Path(record.path))
        state = manager.state[item.name]
        if state["reviewed_sha256"] != reviewed["sha256"] or state["reviewed_manifest"] != reviewed["manifest"]:
            continue
        parts = set(item.name.lower().replace("_", "-").split("-"))
        if item.name.lower() in tokens or tokens & parts:
            blocks.append(f"## Reviewed skill: {item.name}\n{reviewed['content']}")
            names.append(item.name)
    return "\n\n".join(blocks), names, []


def main():
    with tempfile.TemporaryDirectory(prefix="omnix-skill-benchmark-") as temp:
        root = Path(temp)
        os.environ["OMNIX_DATA_DIR"] = str(root / "data")
        os.environ["OMNIX_SKILLS_DIR"] = str(root / "empty")
        for index in range(16):
            name = "database-review" if index == 0 else f"unrelated-{index}"
            directory = root / "skills" / name
            directory.mkdir(parents=True)
            (directory / "SKILL.md").write_text(f"description: Synthetic {name}\n\nReview {name}\n", encoding="utf-8")
            (directory / "reference.txt").write_text("synthetic reference\n" * 500, encoding="utf-8")
        manager = skills.SkillsManager(root)
        for item in manager.browse():
            snapshot = manager.inspect(item.name)
            manager.state[item.name] = {"enabled": True, "reviewed_manifest_version": 1,
                                        "reviewed_sha256": snapshot["sha256"], "reviewed_manifest": snapshot["manifest"]}
        original = skills._package_snapshot
        counts = [0]

        def counted(marker):
            counts[0] += 1
            return original(marker)

        skills._package_snapshot = counted
        samples = {"full_scan": [], "targeted": []}
        snapshots = {}
        expected = None
        try:
            for index in range(5):
                order = ("full_scan", "targeted") if index % 2 == 0 else ("targeted", "full_scan")
                for mode in order:
                    counts[0] = 0
                    start = time.perf_counter()
                    result = legacy_context(manager, "database") if mode == "full_scan" else manager.relevant_context("database")
                    samples[mode].append((time.perf_counter() - start) * 1000)
                    snapshots[mode] = counts[0]
                    if expected is None:
                        expected = result
                    elif result != expected:
                        raise RuntimeError("Context outputs differ")
        finally:
            skills._package_snapshot = original
        print(json.dumps({"median_ms": {key: statistics.median(values) for key, values in samples.items()},
                          "package_snapshots": snapshots, "samples": 5, "synthetic_packages": 16}, indent=2))


if __name__ == "__main__":
    main()
