"""CI-only PyInstaller entry point. Never used for a product build."""
import sys

if __name__ == "__main__":
    if sys.argv[1:] == ["--provider-boundary-probe"]:
        # Import the actual worker in the instrumented process before probing.
        from omnix.provider_worker import worker_main
        from lpac_worker_boundary_probe import probe_main
        raise SystemExit(probe_main())
    if sys.argv[1:] == ["--guardian-boundary-probe"]:
        from omnix.guardian_isolated_worker import worker_main
        from lpac_worker_boundary_probe import probe_main
        raise SystemExit(probe_main())
    if sys.argv[1:] == ["--provider-worker"]:
        from omnix.provider_worker import worker_main
        raise SystemExit(worker_main())
    if sys.argv[1:] == ["--guardian-secret-worker"]:
        from omnix.guardian_isolated_worker import worker_main
        raise SystemExit(worker_main())
    from omnix.desktop_server import main
    raise SystemExit(main())
