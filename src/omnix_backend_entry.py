"""PyInstaller entry point for the managed OMNI-X desktop backend."""

import sys


if __name__ == "__main__":
    if sys.argv[1:] == ["--provider-broker-worker"]:
        from omnix.lpac_provider_worker import broker_worker_main
        raise SystemExit(broker_worker_main())
    if sys.argv[1:] == ["--provider-worker"]:
        from omnix.provider_worker import worker_main
        raise SystemExit(worker_main())
    if sys.argv[1:] == ["--guardian-secret-worker"]:
        from omnix.guardian_isolated_worker import worker_main
        raise SystemExit(worker_main())
    from omnix.desktop_server import main
    raise SystemExit(main())
