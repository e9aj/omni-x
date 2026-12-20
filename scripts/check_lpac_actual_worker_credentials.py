"""Hosted-only synthetic DPAPI check against an owned packaged worker token.

This checks thread impersonation of the actual worker token. It does not prove
Credential Manager isolation or replace a worker-process credential test.
"""
import os
from pathlib import Path


def _synthetic_dpapi_denial(process_handle: int) -> bool:
    # The hosted test uses the same synthetic check required by product launch.
    from omnix.windows_lpac_credentials import synthetic_dpapi_denial
    return synthetic_dpapi_denial(process_handle)


def check_actual_worker_credentials(bundle: Path) -> bool:
    """Hold each real worker on its private input pipe while checking its token."""
    if (os.name != "nt" or os.environ.get("GITHUB_ACTIONS") != "true"
            or os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted"
            or os.environ.get("OMNIX_LPAC_SURGICAL_DIAGNOSTIC") != "1"
            or os.environ.get("OMNIX_LPAC_IMMUTABLE_DIAGNOSTIC") != "1"):
        raise RuntimeError("hosted synthetic credential diagnostic required")
    import msvcrt
    from omnix.windows_lpac_worker import LpacWorker

    results = []
    for kind, argument in (("broker", "--provider-broker-worker"), ("guardian", "--guardian-secret-worker")):
        descriptors = []
        try:
            for _ in range(3):
                descriptors.extend(os.pipe())
            child_in, parent_in, parent_out, child_out, parent_err, child_err = descriptors
            children = (child_in, child_out, child_err)
            for fd in children:
                os.set_inheritable(fd, True)
            handles = tuple(msvcrt.get_osfhandle(fd) for fd in children)
            with LpacWorker(bundle / "omnix-isolated-worker.exe", (argument,), ipc_handles=handles,
                            stage_bundle=True, immutable_runtime=True, capture_token_boundaries=True) as worker:
                denied = _synthetic_dpapi_denial(worker._process.hProcess)
            results.append(denied)
            print(f"Hosted synthetic DPAPI worker-token check: kind={kind} "
                  f"result={'denied' if denied else 'access_observed'}; impersonation only")
        except (OSError, ValueError, RuntimeError):
            results.append(False)
            print(f"Hosted synthetic DPAPI worker-token check: kind={kind} result=unavailable")
        finally:
            for fd in descriptors:
                os.close(fd)
    return all(results)
