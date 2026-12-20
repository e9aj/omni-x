"""Verify the fixed narrow worker archive without running the executable."""
from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path
import stat
import zipfile

NETWORK_EXCLUDES = ("socket", "_socket", "socketserver", "ssl", "_ssl", "http.client", "urllib.request")
_FORBIDDEN = {"omnix.desktop_server", "omnix.providers", "omnix.provider_worker",
              "omnix.provider_process", "omnix.runtime", "omnix.runtime_factory",
              "omnix.lpac_provider_broker", *NETWORK_EXCLUDES}
_REQUIRED = {"omnix.lpac_provider_worker", "omnix.guardian_isolated_worker", "omnix.worker_parent_watch"}

_NETWORK_FILES = {"socket", "socketserver", "ssl", "_socket", "_ssl", "http/client", "urllib/request"}


def verify_network_bundle(bundle: Path) -> None:
    """Reject network modules in the onedir runtime, including the base archive.

    This packaging check reduces available modules. OS isolation remains a
    separate, mandatory boundary for any future restricted execution.
    """
    internal = bundle / "_internal"
    base = internal / "base_library.zip"
    if not base.is_file() or not 0 < base.stat().st_size <= 100_000_000:
        raise ValueError("worker base library unavailable")
    with zipfile.ZipFile(base) as archive:
        entries = archive.infolist()
        if len(entries) > 10_000:
            raise ValueError("worker base library exceeds entry limit")
        for entry in entries:
            name = entry.filename.replace("\\", "/").lower()
            stem = name.removesuffix(".pyc").removesuffix(".py")
            if stem in _NETWORK_FILES:
                raise ValueError("network module present in worker base library")
    for index, entry in enumerate(internal.iterdir()):
        if index >= 10_000:
            raise ValueError("worker runtime exceeds entry limit")
        # Windows extension names may include an ABI suffix.
        if entry.name.lower().split(".", 1)[0] in {"_socket", "_ssl"}:
            raise ValueError("network extension present in worker runtime")


def bundle_fingerprints(root: Path) -> dict[str, tuple[int, str]]:
    """Fingerprint a bounded, non-redirected build bundle without executing it."""
    root = root.absolute()
    files: dict[str, tuple[int, str]] = {}
    directories = [(root, 0)]
    directory_count = total = 0

    def inspect(path: Path, directory: bool):
        info = path.lstat()
        expected = stat.S_ISDIR if directory else stat.S_ISREG
        if (not expected(info.st_mode) or stat.S_ISLNK(info.st_mode)
                or getattr(info, "st_file_attributes", 0) & 0x400 or path.resolve(strict=True) != path):
            raise ValueError("redirected or unsupported bundle entry")
        return info

    while directories:
        current, depth = directories.pop()
        directory_count += 1
        if depth > 12 or directory_count > 500:
            raise ValueError("bundle directory limit exceeded")
        inspect(current, True)
        with os.scandir(current) as entries:
            for index, entry in enumerate(entries):
                if index >= 2000:
                    raise ValueError("bundle entry limit exceeded")
                path = Path(entry.path)
                if entry.is_dir(follow_symlinks=False):
                    if directory_count + len(directories) >= 500:
                        raise ValueError("bundle directory limit exceeded")
                    directories.append((path, depth + 1))
                    continue
                info = inspect(path, False)
                total += info.st_size
                if len(files) >= 2000 or info.st_size > 400_000_000 or total > 750_000_000:
                    raise ValueError("bundle size limit exceeded")
                digest = hashlib.sha256()
                length = 0
                with path.open("rb") as stream:
                    while chunk := stream.read(1024 * 1024):
                        length += len(chunk)
                        if length > info.st_size:
                            raise ValueError("bundle changed while reading")
                        digest.update(chunk)
                if length != info.st_size or inspect(path, False).st_size != info.st_size:
                    raise ValueError("bundle changed while reading")
                files[path.relative_to(root).as_posix()] = (info.st_size, digest.hexdigest())
    return files


def compare_bundles(installed: Path, staged: Path) -> None:
    """Require the installer to preserve every staged runtime file and byte."""
    if bundle_fingerprints(installed) != bundle_fingerprints(staged):
        raise ValueError("installed isolated worker differs from staged bundle")


def verify_installed_signed(bundle: Path) -> None:
    """Require the installed bytes and neighbouring attestation to match the product pin."""
    from omnix import worker_bundle_attestation as attestation

    pin = attestation.PRODUCT_WORKER_SIGNING_KEY_SHA256
    if not pin:
        raise ValueError("product worker signing identity is unavailable")
    attestation.verify_worker_bundle(bundle.absolute(), bundle.absolute().parent / "isolated-worker-attestation", pin)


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
    parser.add_argument("--compare-with", type=Path)
    parser.add_argument("--require-signed", action="store_true", help="Require the independently pinned installed attestation")
    args = parser.parse_args()
    bundle = args.bundle.resolve(strict=True)
    executable = bundle / "omnix-isolated-worker.exe"
    if not executable.is_file() or not (bundle / "_internal").is_dir():
        raise ValueError("isolated worker bundle unavailable")
    if args.compare_with:
        compare_bundles(args.bundle, args.compare_with)
        print("Installed isolated worker: exact staged bundle verified")
    if args.require_signed:
        verify_installed_signed(bundle)
        print("Installed isolated worker: product-pinned attestation verified")
    verify_archive(executable)
    verify_network_bundle(bundle)
    print("Packaged isolated worker: narrow module graph verified")


if __name__ == "__main__":
    main()
