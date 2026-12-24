"""Hosted-only redacted loader trace for the fixed narrow worker."""
import json
import os
from pathlib import Path
import subprocess

if __package__:
    from .lpac_loader_snaps import (
        LoaderCapture, LoaderDiagnosticUnavailable, diagnostic_stage,
        temporary_image_loader_snaps, verify_capture_control,
    )
else:
    from lpac_loader_snaps import (
        LoaderCapture, LoaderDiagnosticUnavailable, diagnostic_stage,
        temporary_image_loader_snaps, verify_capture_control,
    )


def require_hosted():
    if (os.name != "nt" or os.environ.get("GITHUB_ACTIONS") != "true"
            or os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted"
            or os.environ.get("OMNIX_LPAC_LOADER_DIAGNOSTIC") != "1"
            or os.environ.get("OMNIX_LPAC_DIAGNOSTIC_APPROVED") != "1"
            or os.environ.get("OMNIX_LPAC_IMMUTABLE_DIAGNOSTIC") != "1"
            or not os.environ.get("RUNNER_TEMP")):
        raise LoaderDiagnosticUnavailable("selection:invalid_state")


def run(bundle: Path) -> None:
    require_hosted()
    with diagnostic_stage("imports"):
        from check_packaged_lpac_protocol_boundaries import _run_case, protocol_cases
        from run_lpac_minimal_worker_probe import _broker_request, _host_broker, response_category
        from verify_packaged_isolated_worker import verify_archive
        from check_packaged_worker_boundaries import _host_environment
        from omnix.process_identity import current_windows_creation_time
        from omnix.windows_lpac_diagnostics import classify_lpac_boot

    executable = bundle / "omnix-isolated-worker.exe"
    if not executable.is_file() or not (bundle / "_internal").is_dir():
        raise LoaderDiagnosticUnavailable("selection:invalid_state")
    with diagnostic_stage("selection"):
        verify_archive(executable)
        created = current_windows_creation_time()
        _, argument, request, code, expected = protocol_cases(os.getpid(), created)[0]
    with diagnostic_stage("control"):
        host = subprocess.run([str(executable), argument], input=request, capture_output=True,
                              env=_host_environment(), timeout=30, check=False)
        if (host.returncode != code or len(host.stderr) > 4096
                or response_category(host.stdout, expected) != "expected"):
            raise LoaderDiagnosticUnavailable("control:invalid_state")
        _host_broker(executable, created)

    cases = (("guardian", argument, request, False, code, expected),
             ("broker", "--provider-broker-worker", lambda handle: _broker_request(handle, created, False),
              True, 0, {"type": "provider_request", "request_id": "a" * 43}))
    with diagnostic_stage("image_flag"), temporary_image_loader_snaps("omnix-isolated-worker.exe"):
        with diagnostic_stage("control"):
            control = verify_capture_control()
        summaries = {}
        for name, argument, request, watch, expected_code, expected in cases:
            capture = LoaderCapture()
            try:
                actual, output, error = _run_case(executable, argument, request, parent_watch=watch,
                    immutable_runtime=True, diagnostic_attach=capture.attach)
                response = response_category(output, expected)
                details = classify_lpac_boot(error, output, actual, "exit")
                keys = ("stage", "stderr_category", "loadlibrary_cause", "fatal_site",
                        "fatal_import_reason", "fatal_wsa_status", "fatal_wsa_error", "fatal_importer")
                result = "passed" if actual == expected_code and response == "expected" and len(error) <= 4096 else "failed"
                print(f"Isolated worker loader: kind={name} result={result} response={response} "
                      + " ".join(f"{key}={details[key]}" for key in keys))
            except Exception:
                print(f"Isolated worker loader: kind={name} result=unavailable")
            finally:
                with diagnostic_stage("capture_finish"):
                    summaries[name] = capture.finish()
            print(f"Isolated worker loader summary: kind={name} " + json.dumps(summaries[name], sort_keys=True))
    print("Isolated worker loader control: " + json.dumps(control, sort_keys=True))
    if not control["passed"] or any(
        summary["worker_count"] != 1 or not summary["capture_complete"]
        for summary in summaries.values()
    ):
        raise LoaderDiagnosticUnavailable("evidence:missing_loader_status")


if __name__ == "__main__":
    try:
        require_hosted()
        selected = os.environ.get("OMNIX_LPAC_ONEDIR")
        if not selected:
            raise LoaderDiagnosticUnavailable("selection:invalid_state")
        run(Path(selected).resolve(strict=True))
    except LoaderDiagnosticUnavailable as error:
        print(f"Isolated worker loader unavailable ({error}); no raw trace was emitted.")
        raise SystemExit(1) from None
    except Exception:
        print("Isolated worker loader unavailable; no raw trace was emitted.")
        raise SystemExit(1) from None
