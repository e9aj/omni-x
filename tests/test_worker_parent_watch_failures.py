from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from omnix import process_identity, worker_parent_watch


@pytest.mark.parametrize("creation", [19, OSError("unavailable")])
def test_windows_parent_identity_failure_closes_handle(monkeypatch, creation):
    import ctypes

    kernel = SimpleNamespace(OpenProcess=Mock(return_value=123), WaitForSingleObject=Mock(), CloseHandle=Mock())
    monkeypatch.setattr(worker_parent_watch, "os", SimpleNamespace(name="nt", getppid=lambda: 10))
    monkeypatch.setattr(ctypes, "WinDLL", lambda *args, **kwargs: kernel, raising=False)
    clock = Mock(side_effect=creation) if isinstance(creation, Exception) else Mock(return_value=creation)
    monkeypatch.setattr(process_identity, "windows_creation_time", clock)
    with pytest.raises(worker_parent_watch.ParentWatchError, match="parent is unavailable"):
        worker_parent_watch.watch_parent(10, 20)
    kernel.CloseHandle.assert_called_once_with(123)


def test_windows_parent_watch_thread_failure_closes_handle(monkeypatch):
    import ctypes

    kernel = SimpleNamespace(OpenProcess=Mock(return_value=123), WaitForSingleObject=Mock(), CloseHandle=Mock())
    monkeypatch.setattr(worker_parent_watch, "os", SimpleNamespace(name="nt", getppid=lambda: 10))
    monkeypatch.setattr(ctypes, "WinDLL", lambda *args, **kwargs: kernel, raising=False)
    monkeypatch.setattr(process_identity, "windows_creation_time", lambda handle: 20)
    monkeypatch.setattr(worker_parent_watch, "threading", SimpleNamespace(Thread=Mock(side_effect=RuntimeError("unavailable"))))
    with pytest.raises(worker_parent_watch.ParentWatchError, match="parent is unavailable"):
        worker_parent_watch.watch_parent(10, 20)
    kernel.CloseHandle.assert_called_once_with(123)
