"""Verify the fixed narrow worker archive without running the executable."""
from __future__ import annotations

import argparse
from pathlib import Path

_FORBIDDEN = {"omnix.desktop_server", "omnix.providers", "omnix.provider_worker",
              "omnix.provider_process", "omnix.runtime", "omnix.runtime_factory",
              "omnix.lpac_provider_broker"}
_REQUIRED = {"omnix.lpac_provider_worker", "omnix.guardian_isolated_worker", "omnix.worker_parent_watch"}


def verify_archive(executable: Path, reader_factory=None) -> None:
    """Inspect the locally built archive index without executing code from it."""
    if reader_factory is None:
        from PyInstaller.archive.readers import CArchiveReader
        reader_factory = CArchiveReader
    reader = reader_factory(str(executable))
    if "pyi_rth_multiprocessing" in reader.toc:
        raise ValueError("multiprocessing runtime hook present")
    archives = [name for name, entry in reader.toc.items() if len(entry) == 5 and entry[4] == "z"]
    if len(archives) != 1:
        raise ValueError("embedded module index unavailable")
    modules = reader.open_embedded_archive(archives[0]).toc
    if not _REQUIRED.issubset(modules) or _FORBIDDEN.intersection(modules):
        raise ValueError("unexpected product module graph")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("bundle", type=Path)
    args = parser.parse_args()
    bundle = args.bundle.resolve(strict=True)
    executable = bundle / "omnix-isolated-worker.exe"
    if not executable.is_file() or not (bundle / "_internal").is_dir():
        raise ValueError("isolated worker bundle unavailable")
    verify_archive(executable)
    print("Packaged isolated worker: narrow module graph verified")


if __name__ == "__main__":
    main()
