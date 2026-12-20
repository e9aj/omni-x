"""Hosted-only boundary probe for the narrow broker and Guardian imports.

This entry point is built separately from the product. Its probe can access
only the fixed synthetic fixtures in lpac_worker_boundary_probe.
"""
from __future__ import annotations

import sys


def main(arguments: list[str]) -> int:
    if arguments == ["--provider-boundary-probe"]:
        # Import the actual opaque broker, without the host provider client.
        from omnix.lpac_provider_worker import broker_worker_main as worker
    elif arguments == ["--guardian-boundary-probe"]:
        from omnix.guardian_isolated_worker import worker_main as worker
    else:
        return 2
    if not callable(worker):
        return 2
    from lpac_worker_boundary_probe import probe_main
    return probe_main()


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
