"""Narrow entry point for the opaque broker and stateless Guardian worker.

This entry point has no desktop server, provider client or credential route.
The production launcher remains disabled until the packaged boundary suite passes.
"""
import sys


def main(arguments: list[str]) -> int:
    if arguments == ["--provider-broker-worker"]:
        from omnix.lpac_provider_worker import broker_worker_main
        return broker_worker_main()
    if arguments == ["--guardian-secret-worker"]:
        from omnix.guardian_isolated_worker import worker_main
        return worker_main()
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
