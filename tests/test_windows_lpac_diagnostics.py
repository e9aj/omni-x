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
