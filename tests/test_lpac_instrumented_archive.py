from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts.check_lpac_no_dll_manifest import verify_instrumented_archive
from scripts.verify_packaged_isolated_worker import _REQUIRED, verify_archive


def reader_for(modules, extra=None):
    return lambda _: SimpleNamespace(
        toc={"application": (0, 1, 1, 0, "z")} | (extra or {}),
        open_embedded_archive=lambda _: SimpleNamespace(toc=dict.fromkeys(modules)),
    )


def test_probe_socket_import_is_not_allowed_in_product_archive():
    modules = _REQUIRED | {"lpac_worker_boundary_probe", "socket", "_socket"}
    factory = reader_for(modules)
    verify_instrumented_archive(Path("synthetic.exe"), factory)
    with pytest.raises(ValueError):
        verify_archive(Path("synthetic.exe"), factory)


@pytest.mark.parametrize("extra", ["omnix.providers", "omnix.provider_worker", "ssl", "urllib.request"])
def test_probe_still_rejects_unrelated_authority(extra):
    modules = _REQUIRED | {"lpac_worker_boundary_probe", extra}
    with pytest.raises(ValueError):
        verify_instrumented_archive(Path("synthetic.exe"), reader_for(modules))


def test_probe_requires_exact_probe_and_no_multiprocessing_hook():
    with pytest.raises(ValueError):
        verify_instrumented_archive(Path("synthetic.exe"), reader_for(_REQUIRED))
    with pytest.raises(ValueError):
        verify_instrumented_archive(Path("synthetic.exe"), reader_for(
            _REQUIRED | {"lpac_worker_boundary_probe"}, {"pyi_rth_multiprocessing": ()}))
