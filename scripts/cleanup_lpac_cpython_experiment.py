"""Create or remove only the owned, bounded hosted CPython experiment directory."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import re
import stat
import time

_MARKER = ".omnix-owned-experiment"
_MAX_ENTRIES = 200_000
_MAX_DEPTH = 48
_SECONDS = 120


def _root_in_temp(root: Path, runner_temp: Path, identifier: str) -> Path:
    if not re.fullmatch(r"[0-9a-f]{32}", identifier):
        raise ValueError("invalid experiment identity")
    temp = runner_temp.resolve(strict=True)
    if (not root.is_absolute() or root.parent != temp
            or root.name != "omnix-cpython-experiment-" + identifier):
        raise ValueError("invalid experiment directory")
    return root


def _checked(path: Path) -> os.stat_result:
    info = path.lstat()
    if (stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400
            or not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode))
            or (stat.S_ISREG(info.st_mode) and info.st_nlink != 1)):
        raise ValueError("redirected or unsupported experiment entry")
    return info


def create_experiment(root: Path, runner_temp: Path, identifier: str) -> None:
    root = _root_in_temp(root, runner_temp, identifier)
    root.mkdir()  # Exclusive creation, never adopt an existing directory.
    with (root / _MARKER).open("xb") as marker:
        marker.write(identifier.encode("ascii"))


def remove_experiment(root: Path, runner_temp: Path, identifier: str) -> None:
    root = _root_in_temp(root, runner_temp, identifier)
    if not stat.S_ISDIR(_checked(root).st_mode) or root.resolve(strict=True) != root:
        raise ValueError("invalid experiment root")
    marker = root / _MARKER
    if not stat.S_ISREG(_checked(marker).st_mode):
        raise ValueError("invalid experiment marker")
    with marker.open("rb") as stream:
        if stream.read(33) != identifier.encode("ascii"):
            raise ValueError("invalid experiment marker")

    deadline = time.monotonic() + _SECONDS
    directories: list[Path] = []
    files: list[Path] = []
    pending = [(root, 0)]
    while pending:
        current, depth = pending.pop()
        if depth > _MAX_DEPTH or time.monotonic() > deadline:
            raise ValueError("experiment cleanup exceeds its bounds")
        _checked(current)
        with os.scandir(current) as entries:
            for entry in entries:
                if len(files) + len(directories) >= _MAX_ENTRIES or time.monotonic() > deadline:
                    raise ValueError("experiment cleanup exceeds its bounds")
                path = Path(entry.path)
                info = _checked(path)
                if stat.S_ISDIR(info.st_mode):
                    directories.append(path)
                    pending.append((path, depth + 1))
                else:
                    files.append(path)

    # Validate the complete tree before deleting anything. Recheck every
    # ancestor at removal time and never traverse a reparse point.
    def recheck(path: Path) -> None:
        if time.monotonic() > deadline:
            raise ValueError("experiment cleanup exceeds its bounds")
        current = path
        while current != root:
            _checked(current)
            current = current.parent
        _checked(root)

    for path in (p for p in files if p != marker):
        recheck(path)
        try:
            path.unlink()
        except PermissionError:
            recheck(path)
            os.chmod(path, stat.S_IWRITE, follow_symlinks=False)
            path.unlink()
    for path in reversed(directories):
        recheck(path)
        path.rmdir()
    recheck(marker)
    marker.unlink()
    root.rmdir()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--action", choices=("create", "remove"), required=True)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--id", required=True)
    args = parser.parse_args()
    if (os.environ.get("GITHUB_ACTIONS") != "true" or
            os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted" or
            os.environ.get("OMNIX_LPAC_CPYTHON_EXPERIMENT") != "1" or not os.environ.get("RUNNER_TEMP")):
        raise SystemExit("hosted experiment required")
    try:
        operation = create_experiment if args.action == "create" else remove_experiment
        operation(args.root, Path(os.environ["RUNNER_TEMP"]), args.id)
    except (OSError, ValueError) as error:
        # Cleanup can follow an earlier failure. Report only fixed categories.
        known = {"redirected or unsupported experiment entry": "redirected",
                 "experiment cleanup exceeds its bounds": "bounds",
                 "invalid experiment marker": "identity",
                 "invalid experiment root": "identity",
                 "invalid experiment directory": "identity",
                 "invalid experiment identity": "identity"}
        category = "os_error" if isinstance(error, OSError) else known.get(str(error), "invalid")
        code = getattr(error, "winerror", None)
        code = code if type(code) is int and 0 <= code <= 65535 else 0
        print(f"LPAC disposable directory: action={args.action} category={category} code={code}", flush=True)
        raise SystemExit("disposable experiment directory operation was unverified") from None
    print("Disposable experiment directory " + ("created" if args.action == "create" else "removed"))


if __name__ == "__main__":
    main()
