"""Synthetic regression checks for executable staging source handles."""
import os
from types import SimpleNamespace

import pytest

from omnix import windows_lpac_worker as worker


def test_executable_staging_requires_write_denial(monkeypatch, tmp_path):
    source = tmp_path / "source.bin"
    destination = tmp_path / "staged.bin"
    source.write_bytes(b"synthetic runtime")
    calls = []

    def pinned(path, *, deny_write_sharing=False):
        calls.append((path, deny_write_sharing))
        return os.open(path, os.O_RDONLY | getattr(os, "O_BINARY", 0))

    monkeypatch.setattr(worker, "_windows_open_pinned_regular_file", pinned)
    monkeypatch.setattr(worker, "_windows_final_path", lambda _file: source)
    owner = SimpleNamespace(_safe_bundle_file=worker.LpacWorker._safe_bundle_file, _staged_files=[])
    worker.LpacWorker._stage_file(owner, source, destination)
    assert calls == [(source, True)]
    assert owner._staged_files == [destination]
    assert destination.read_bytes() == source.read_bytes()


@pytest.mark.skipif(os.name != "nt", reason="Win32 file sharing required")
def test_pinned_staging_source_rejects_writers_in_both_orders(tmp_path):
    import ctypes
    from ctypes import wintypes
    from omnix.brain import _windows_open_pinned_regular_file

    source = tmp_path / "synthetic.bin"
    source.write_bytes(b"synthetic")
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateFileW
    create.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                       ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
    create.restype = wintypes.HANDLE
    close = kernel.CloseHandle
    close.argtypes = (wintypes.HANDLE,)
    close.restype = wintypes.BOOL
    invalid = ctypes.c_void_p(-1).value

    def open_writer():
        return create(str(source), 0x40000000, 0x1 | 0x2 | 0x4, None, 3, 0, None)

    fd = _windows_open_pinned_regular_file(source, deny_write_sharing=True)
    try:
        writer = open_writer()
        if writer != invalid:
            close(writer)
            pytest.fail("A writer opened during executable staging")
        assert ctypes.get_last_error() == 32  # ERROR_SHARING_VIOLATION
    finally:
        os.close(fd)

    writer = open_writer()
    assert writer != invalid
    try:
        with pytest.raises(OSError) as error:
            _windows_open_pinned_regular_file(source, deny_write_sharing=True)
        assert error.value.winerror == 32
    finally:
        close(writer)
