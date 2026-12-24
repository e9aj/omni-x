import pytest

from omnix.windows_lpac_diagnostics import classify_lpac_boot


def test_lpac_boot_diagnostics_return_fixed_labels_only():
    private = b"C:\\Users\\owner\\private\\token-example"
    examples = [
        (b"[PYI-4:ERROR] Failed to load Python DLL " + private, "python_runtime_load", "bootloader"),
        (b"[PYI-4:ERROR] Failed to open archive " + private, "bundle_or_archive", "bootloader"),
        (b"ModuleNotFoundError: no module named " + private, "python_import", "pre_protocol"),
        (b"Access is denied " + private, "access_denied", "pre_protocol"),
    ]
    for stderr, category, stage in examples:
        result = classify_lpac_boot(stderr, b"", -1, "exit")
        assert result["stderr_category"] == category and result["stage"] == stage
        assert result["exit_hex"] == "0xffffffff"
        assert private.decode() not in str(result)
        assert "path" not in result and "stderr" not in result
    recognised = classify_lpac_boot(b"", b'{"type":"error","error":"fixed"}\r\n', 1, "response")
    assert recognised["stage"] == "worker_protocol"
    assert recognised["stdout_bytes"] > 0 and recognised["stderr_category"] == "unclassified"


def test_lpac_boot_reports_only_allowlisted_loadlibrary_reason():
    private = b"C:\\Users\\owner\\private\\python313.dll"
    stderr = (b"[PYI-4:ERROR] Failed to load Python DLL '" + private +
              b"'\r\nLoadLibrary: The specified module could not be found.\r\n")
    result = classify_lpac_boot(stderr, b"", -1, "exit")
    assert result["stderr_category"] == "python_runtime_load"
    assert result["loadlibrary_cause"] == "module_not_found"
    assert private.decode() not in str(result)
    unknown = classify_lpac_boot(b"Failed to load Python DLL\nLoadLibrary: " + private, b"", -1, "exit")
    assert unknown["loadlibrary_cause"] == "unclassified"
    assert private.decode() not in str(unknown)


def test_lpac_bundle_diagnostics_distinguish_fixed_bootloader_stages():
    private = b"C:\\Users\\owner\\private"
    examples = [
        (b"Failed to open archive " + private, "archive_open"),
        (b"Failed to extract " + private + b": failed to open archive file!", "archive_extract"),
        (b'File "pyimod03_ctypes.py", line 1: ImportError ' + private, "python_bootstrap"),
    ]
    for stderr, expected in examples:
        result = classify_lpac_boot(stderr, b"", 1, "exit")
        assert result["stderr_category"] == "bundle_or_archive"
        assert result["bundle_cause"] == expected
        assert private.decode() not in str(result)
    assert classify_lpac_boot(b"unrecognised " + private, b"", 1, "exit")["bundle_cause"] == "unavailable"


def test_bootstrap_details_expose_only_fixed_frames_and_error_codes():
    private = b"C:\\Users\\owner\\private"
    trace = (b'Traceback (most recent call last):\n'
             b'  File "' + private + b'\\pyimod02_importers.py", line 123, in load\n'
             b'  File "pyimod03_ctypes.py", line 42, in install\n'
             b'ImportError: DLL load failed while importing _ctypes: [WinError 126] ' + private)
    result = classify_lpac_boot(trace, b"", 1, "exit")
    assert result["bootstrap_module"] == "pyimod03_ctypes"
    assert result["bootstrap_error"] == "importerror"
    assert result["bootstrap_winerror"] == "126"
    assert result["bootstrap_extension"] == "_ctypes"
    assert result["bootstrap_site"] == "ctypes_hook"
    assert private.decode() not in str(result)
    unknown = classify_lpac_boot(b'File "pyimod03_private.py"\nPrivateError: [WinError 99999] private', b"", 1, "exit")
    assert all(unknown[field] == "unavailable" for field in (
        "bootstrap_module", "bootstrap_error", "bootstrap_winerror", "bootstrap_extension"))


def test_bootstrap_importer_can_report_later_application_failure():
    trace = (b'  File "pyimod02_importers.py", line 12, in exec_module\n'
             b'  File "C:\\private\\guardian_isolated_worker.py", line 4, in <module>\n'
             b"ModuleNotFoundError: No module named '_cffi_backend'")
    result = classify_lpac_boot(trace, b"", 1, "exit")
    assert result["bootstrap_site"] == "guardian_worker"
    assert result["bootstrap_missing"] == "_cffi_backend"
    assert "private" not in str(result)


@pytest.mark.parametrize(("reason", "expected"), [
    (b"Access is denied.", "access_denied"),
    (b"The specified module could not be found.", "module_not_found"),
    (b"[WinError 127] private path", "procedure_not_found"),
    (b"private unknown detail", "unclassified"),
])
def test_extension_load_reason_is_fixed_and_never_returns_private_text(reason, expected):
    trace = b'File "pyimod02_importers.py", line 12\nImportError: DLL load failed while importing _socket: ' + reason
    result = classify_lpac_boot(trace, b"", 1, "exit")
    assert result["bootstrap_extension_cause"] == expected
    assert "private" not in str(result)
    assert classify_lpac_boot(b"unrelated private text", b"", 1, "exit")["bootstrap_extension_cause"] == "unavailable"


@pytest.mark.parametrize("exception", ["KeyError", "AttributeError", "TypeError", "IndexError", "NameError",
                                        "UnboundLocalError", "AssertionError", "UnicodeDecodeError"])
def test_frozen_importlib_bootstrap_classifies_only_fixed_operations(exception):
    private = b"private-sensitive-value"
    trace = (b'  File "pyimod02_importers.py", line 12, in exec_module\n'
             b'  File "<frozen importlib._bootstrap_external>", line 101, in get_code\n'
             + exception.encode() + b": " + private)
    result = classify_lpac_boot(trace, b"", 1, "exit")
    assert result["bootstrap_site"] == "importlib_external"
    assert result["bootstrap_operation"] == "get_code"
    assert result["bootstrap_error"] == exception.lower()
    assert result["bootstrap_capture"] == "below_limit"
    assert private.decode() not in str(result)


def test_unknown_bootstrap_frames_and_capture_limit_do_not_expose_content():
    trace = (b'  File "pyimod02_importers.py", line 12, in exec_module\n'
             b'  File "C:\\private\\secret.py", line 1, in private_operation\n'
             b'PrivateError: private-value\n' + b"x" * 4096)
    result = classify_lpac_boot(trace, b"", 1, "exit")
    assert result["bootstrap_site"] == "other"
    assert result["bootstrap_operation"] == result["bootstrap_error"] == "unavailable"
    assert result["bootstrap_capture"] == "at_limit"
    assert "private" not in str(result) and "secret" not in str(result)


@pytest.mark.parametrize(("message", "reason", "target"), [
    ("cannot import name 'private_symbol' from 'collections' (private_path)", "missing_symbol", "collections"),
    ("cannot import name 'private' from partially initialized module 'private_pkg'", "circular_import", "unavailable"),
    ("Failed to determine relative path w.r.t. top-level application directory.", "relative_path", "unavailable"),
    ("only directories are supported", "directory_only", "unavailable"),
    ("Failed to unmarshal PYZ entry 'private'!", "pyz_unmarshal", "unavailable"),
    ("DLL load failed while importing _socket: private", "dll_load", "unavailable"),
    ("private arbitrary text from 'secret_pkg'", "unclassified", "unavailable"),
])
def test_importer_failure_reason_is_fixed_and_never_returns_private_content(message, reason, target):
    trace = (b'  File "C:\\private\\pyimod02_importers.py", line 27, in <module>\n'
             + f"ImportError: {message}\n".encode())
    result = classify_lpac_boot(trace, b"", 1, "exit")
    assert result["bootstrap_reason"] == reason
    assert result["bootstrap_target"] == target
    assert result["bootstrap_importer_line"] == "27"
    assert "private" not in str(result) and "secret_pkg" not in str(result)


def test_importer_diagnosis_rejects_unknown_lines_and_non_importer_frames():
    trace = b'File "pyimod02_importers.py", line 999999\nImportError: cannot import name x from \'private\''
    result = classify_lpac_boot(trace, b"", 1, "exit")
    assert result["bootstrap_importer_line"] == result["bootstrap_target"] == "unavailable"
    result = classify_lpac_boot(b'File "private.py", line 27\nImportError: cannot import name x', b"", 1, "exit")
    assert result["bootstrap_reason"] == result["bootstrap_importer_line"] == "unavailable"


def test_fatal_trace_does_not_treat_caught_optional_import_as_fatal():
    trace = (b"OMNIX_LPAC_IMPORTER_ERROR:_ctypes:dll_load\n"
             b"[PYI-123:ERROR] Failed to execute script 'private' due to unhandled exception!\n"
             b"Traceback (most recent call last):\n"
             b'  File "C:\\private\\guardian_isolated_worker.py", line 8, in worker_main\n'
             b"ValueError: private source\n")
    result = classify_lpac_boot(trace, b"", 1, "exit")
    assert result["bootstrap_probe_target"] == "_ctypes"
    assert result["fatal_traceback"] == "unhandled"
    assert result["fatal_error"] == "valueerror"
    assert result["fatal_site"] == "guardian_worker"
    assert result["fatal_target"] == result["fatal_probe_correlation"] == "unavailable"
    assert "private" not in str(result)


def test_fatal_trace_uses_last_chained_traceback_and_correlates_only_named_target():
    trace = (b"OMNIX_LPAC_IMPORTER_ERROR:_ctypes:dll_load\n"
             b"Traceback (most recent call last):\nImportError: DLL load failed while importing _ctypes: Access is denied.\n"
             b"The above exception was the direct cause of the following exception:\n"
             b"Traceback (most recent call last):\n"
             b'  File "private/process_identity.py", line 4, in <module>\n'
             b"ImportError: DLL load failed while importing _socket: [WinError 126] private\n")
    result = classify_lpac_boot(trace, b"", 1, "exit")
    assert result["fatal_traceback"] == "unconfirmed"
    assert result["fatal_site"] == "process_identity"
    assert result["fatal_target"] == "_socket" and result["fatal_winerror"] == "126"
    assert result["fatal_probe_correlation"] == "different_target"
    assert "private" not in str(result)
    limited = classify_lpac_boot(trace + b"x" * 4096, b"", 1, "exit")
    assert limited["fatal_traceback"] == "at_limit" and limited["fatal_target"] == "unavailable"


@pytest.mark.parametrize(("path", "site"), [
    ("C:/private/ctypes/__init__.py", "stdlib_ctypes"),
    ("C:/private/socket.py", "stdlib_socket"),
    ("C:/private/ssl.py", "stdlib_ssl"),
    ("C:/private/hashlib.py", "stdlib_hashlib"),
    ("C:/private/notctypes/__init__.py", "other"),
])
def test_fatal_stdlib_site_is_a_fixed_suffix(path, site):
    trace = f'Traceback (most recent call last):\n  File "{path}", line 4, in <module>\nImportError: cannot import name private\n'
    result = classify_lpac_boot(trace.encode(), b"", 1, "exit")
    assert result["fatal_site"] == site and result["fatal_import_reason"] == "missing_symbol"
    assert "private" not in str(result)


@pytest.mark.parametrize(("error", "reason"), [
    ("ImportError: cannot import name x from partially initialized module y", "circular_import"),
    ("ModuleNotFoundError: No module named 'private'", "missing_module"),
    ("ImportError: DLL load failed while importing _ctypes: Access is denied.", "dll_load"),
    ("ImportError: private detail", "unclassified"),
    ("ValueError: private detail", "unavailable"),
])
def test_fatal_import_reason_is_fixed(error, reason):
    trace = ("Traceback (most recent call last):\n" + error + "\n").encode()
    result = classify_lpac_boot(trace, b"", 1, "exit")
    assert result["fatal_import_reason"] == reason
    assert "private" not in str(result)


@pytest.mark.parametrize(("message", "code", "status"), [
    ("WSAStartup failed: network not ready", "unavailable", "network_not_ready"),
    ("WSAStartup failed: requested version not supported", "unavailable", "version_unsupported"),
    ("WSAStartup failed: error code 10013", "10013", "error_code"),
    ("WSAStartup failed: error code 10106", "10106", "error_code"),
    ("WSAStartup failed: error code 54321", "unavailable", "unrecognised_code"),
    ("WSAStartup failed: error code 123456 private", "unavailable", "other_failure"),
])
def test_fatal_winsock_failure_is_fixed_and_redacted(message, code, status):
    trace = f'Traceback (most recent call last):\n  File "socket.py", line 48, in <module>\nImportError: {message}\n'
    result = classify_lpac_boot(trace.encode(), b"", 1, "exit")
    assert result["fatal_import_reason"] == "winsock_initialisation_failed"
    assert result["fatal_wsa_error"] == code
    assert result["fatal_wsa_status"] == status
    assert "private" not in str(result)


def test_fatal_winsock_reports_nearest_known_importer_only():
    trace = (b'Traceback (most recent call last):\n'
             b'  File "C:/private/omnix_isolated_entry.py", line 7, in main\n'
             b'  File "C:/private/omnix/worker_parent_watch.py", line 4, in <module>\n'
             b'  File "C:/private/socket.py", line 48, in <module>\n'
             b'ImportError: WSAStartup failed: error code 10107\n')
    result = classify_lpac_boot(trace, b"", 1, "exit")
    assert result["fatal_importer"] == "parent_watch"
    assert result["fatal_wsa_error"] == "10107"
    assert "private" not in str(result)


def test_fatal_importer_does_not_expose_unknown_paths():
    trace = (b'Traceback (most recent call last):\n'
             b'  File "C:/private/other/worker_parent_watch.py", line 4, in <module>\n'
             b'  File "socket.py", line 48, in <module>\n'
             b'ImportError: WSAStartup failed: error code 10107\n')
    result = classify_lpac_boot(trace, b"", 1, "exit")
    assert result["fatal_importer"] == "unavailable"
    assert "private" not in str(result)
