"""Select the fixed, separate packaged LPAC image without a fallback."""
from __future__ import annotations

import stat
import sys
from pathlib import Path

from .windows_lpac_worker import LpacUnavailable


def _select_packaged_image(backend: Path) -> Path:
    """Reject missing or redirected paths before the launcher stages the bundle."""
    try:
        if (not backend.is_absolute() or backend.name.casefold() != "omnix-backend.exe"
                or not backend.is_file() or backend.resolve(strict=True) != backend):
            raise ValueError
        directory = backend.parent / "isolated-worker"
        image = directory / "omnix-isolated-worker.exe"
        internal = directory / "_internal"
        for path, is_directory in ((directory, True), (image, False), (internal, True)):
            info = path.lstat()
            if (getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
                    or path.resolve(strict=True) != path
                    or not (path.is_dir() if is_directory else path.is_file())):
                raise ValueError
        return image
    except (OSError, RuntimeError, ValueError):
        raise LpacUnavailable("Packaged Windows isolated worker image is unavailable") from None


def packaged_lpac_image() -> Path:
    """Resolve only the worker beside the frozen desktop backend."""
    if not getattr(sys, "frozen", False):
        raise LpacUnavailable("Packaged Windows isolated worker image is unavailable")
    return _select_packaged_image(Path(sys.executable))
