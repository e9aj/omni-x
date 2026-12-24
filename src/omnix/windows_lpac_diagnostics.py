"""Fixed, non-content diagnostic categories for packaged LPAC worker failures."""
from __future__ import annotations

import re


_MAX_CAPTURE = 4096

# PyInstaller 6.22.3 loader/pyimod02_importers.py. Only these source
# locations and fixed error categories may leave the hosted diagnostic.
_IMPORTER_LINES = {20, 21, 22, 24, 25, 27, 78, 169, 175, 382, 448, 631, 646, 651}
_IMPORT_TARGETS = {"sys", "os", "io", "_thread", "_frozen_importlib", "pyimod01_archive",
                   "importlib", "collections", "encodings", "types", "enum", "pathlib", "typing",
                   "marshal", "zlib", "struct", "ctypes", "hashlib", "json", "re", "_socket", "_ctypes"}
_PROBE_MARKERS = {"import_os", "import_io", "import_frozen", "import_thread", "import_archive",
                  "finder_lookup", "loader_execute", "loader_code", "entrypoint_code", "install",
                  "top_path", "top_state", "top_condition", "top_definition",
                  "class_finder", "class_loader", "class_resource", "class_entrypoint"}
_PROBE_TARGETS = {"_socket", "_ctypes", "_ssl", "_hashlib", "_struct", "zlib", "_sqlite3", "_cffi_backend", "_winapi", "select",
                  "os", "io", "ntpath", "stat", "importlib", "pathlib", "collections", "encodings", "types",
                  "enum", "typing", "warnings", "functools", "zipimport", "tokenize", "pyimod01_archive"}
_PROBE_REASONS = {"dll_load", "missing_module", "missing_symbol", "unclassified"}


def _bootstrap_probe_error(sample: str) -> tuple[str, str]:
    """Read the first fixed importer observation, which may have been caught."""
    for target, reason in re.findall(r"(?m)^omnix_lpac_importer_error:([a-z0-9_]{1,40}):([a-z_]{1,40})\r?$", sample):
        if target in _PROBE_TARGETS | {"unavailable"} and reason in _PROBE_REASONS:
            return target, reason
    return "unavailable", "unavailable"


def _bootstrap_probe_winerror(sample: str, target: str) -> str:
    """Accept only a fixed Win32 code for the same instrumented import."""
    allowed = {"2", "3", "5", "32", "80", "126", "127", "193", "577", "1114", "14000", "14001"}
    for name, code in re.findall(r"(?m)^omnix_lpac_importer_winerror:([a-z0-9_]{1,40}):(\d{1,5})\r?$", sample):
        if name == target and name in _PROBE_TARGETS and code in allowed:
            return code
    return "unavailable"


def _bootstrap_probe_marker(sample: str) -> str:
    """Accept only fixed markers from the separate hosted instrumented build."""
    found = re.findall(r"(?m)^omnix_lpac_importer_probe:([a-z_]{1,40})\r?$", sample)
    return next((marker for marker in found if marker in _PROBE_MARKERS), "unavailable")


def _bootstrap_import_diagnosis(sample: str) -> tuple[str, str, str]:
    """Classify fixed PyInstaller reasons without returning exception text or names."""
    frames = re.findall(r'(?m)^\s*file "([^"\r\n]+)", line (\d{1,6})', sample)
    importer = [int(line) for path, line in frames
                if path.replace("\\", "/").rsplit("/", 1)[-1] == "pyimod02_importers.py"]
    if not importer:
        return "unavailable", "unavailable", "unavailable"
    line = str(importer[-1]) if importer[-1] in _IMPORTER_LINES else "unavailable"
    errors = re.findall(r"(?m)^\s*(importerror|modulenotfounderror|runtimeerror|keyerror):\s*([^\r\n]{0,512})", sample)
    if not errors:
        return "unavailable", "unavailable", line
    kind, message = errors[-1]
    fixed = (
        ("failed to determine relative path w.r.t. top-level application directory", "relative_path"),
        ("only directories are supported", "directory_only"),
        ("failed to unmarshal pyz entry", "pyz_unmarshal"),
        ("pyz magic pattern mismatch", "pyz_magic"),
        ("python magic pattern mismatch", "python_magic"),
        ("bootloader did not set sys._pyinstaller_pyz", "missing_pyz"),
        ("failed to setup pyz archive reader", "pyz_reader_setup"),
        ("failed to retrieve bytecode for", "missing_bytecode"),
        ("attempted relative import with no known parent package", "relative_import"),
        ("dll load failed while importing", "dll_load"),
    )
    reason = next((label for prefix, label in fixed if message.startswith(prefix)), "unclassified")
    if "partially initialized module" in message:
        reason = "circular_import"
    elif message.startswith("cannot import name "):
        reason = "missing_symbol"
    elif message.startswith("no module named ") or kind == "modulenotfounderror":
        reason = "missing_module"
    elif message.startswith("loader for ") and " cannot handle " in message:
        reason = "loader_name_mismatch"
    target = re.search(r"(?:from |no module named )['\"]([a-z_][a-z0-9_.]{0,80})['\"]", message)
    return reason, target.group(1) if target and target.group(1) in _IMPORT_TARGETS else "unavailable", line


def _bootstrap_details(sample: str) -> tuple[str, str, str, str]:
    """Classify only known bootstrap frames and errors without returning text."""
    modules = ("pyimod01_archive", "pyimod02_importers", "pyimod03_ctypes", "pyimod04_pywin32")
    found = re.findall(r'(?m)^\s*file "[^"\r\n]*?\b(pyimod0[1-4]_[a-z0-9_]+)\.py"', sample)
    module = next((name for name in reversed(found) if name in modules), "unavailable")
    if module == "unavailable":
        return module, "unavailable", "unavailable", "unavailable"
    errors = ("permissionerror", "modulenotfounderror", "importerror", "oserror",
              "runtimeerror", "valueerror", "systemerror", "filenotfounderror",
              "keyerror", "attributeerror", "typeerror", "indexerror", "nameerror",
              "unboundlocalerror", "assertionerror", "recursionerror", "eoferror",
              "unicodedecodeerror", "unicodeencodeerror", "syntaxerror", "memoryerror")
    matches = re.findall(r"(?m)^\s*([a-z]+(?:error|exception)):", sample)
    error = next((name for name in reversed(matches) if name in errors), "unavailable")
    winerror = re.search(r"\[winerror (\d{1,5})\]", sample)
    number = winerror.group(1) if winerror and winerror.group(1) in {
        "2", "3", "5", "32", "126", "127", "193", "1114", "14000", "14001"
    } else "unavailable"
    extension = re.search(r"\bwhile importing (_ctypes|_socket|_ssl|zlib|_struct|_hashlib)\b", sample)
    return module, error, number, extension.group(1) if extension else "unavailable"


def _bootstrap_context(sample: str) -> tuple[str, str]:
    """Distinguish bootstrap frames from later application imports."""
    if "pyimod" not in sample:
        return "unavailable", "unavailable"
    frames = re.findall(r'(?m)^\s*file "([^"\r\n]+)", line \d+', sample)
    sites = {
        "pyimod01_archive.py": "archive", "pyimod02_importers.py": "importer",
        "pyimod03_ctypes.py": "ctypes_hook", "pyimod04_pywin32.py": "win32_hook",
        "pyiboot01_bootstrap.py": "boot_script", "omnix_backend_entry.py": "backend_entry",
        "provider_worker.py": "provider_worker", "guardian_isolated_worker.py": "guardian_worker",
        "<frozen importlib._bootstrap>": "importlib_bootstrap",
        "<frozen importlib._bootstrap_external>": "importlib_external",
        "<frozen zipimport>": "zipimport",
    }
    last = frames[-1].replace("\\", "/").rsplit("/", 1)[-1] if frames else ""
    site = sites.get(last, "other" if frames else "unavailable")
    missing = re.search(r"no module named ['\"](_ctypes|_socket|_ssl|zlib|_struct|_hashlib|_cffi_backend|_sqlite3|cryptography|cryptography\.hazmat\.bindings\._rust)['\"]", sample)
    return site, missing.group(1) if missing else "unavailable"


def _bootstrap_operation(sample: str) -> str:
    """Return only a known final traceback operation, never a frame or path."""
    if "pyimod" not in sample:
        return "unavailable"
    frames = re.findall(r'(?m)^\s*file "([^"\r\n]+)", line \d+(?:, in ([^\r\n]{1,80}))?', sample)
    if not frames:
        return "unavailable"
    filename, operation = frames[-1]
    basename = filename.replace("\\", "/").rsplit("/", 1)[-1]
    known_frames = {
        "<frozen importlib._bootstrap>", "<frozen importlib._bootstrap_external>",
        "<frozen zipimport>", "pyimod01_archive.py", "pyimod02_importers.py",
        "pyimod03_ctypes.py", "pyimod04_pywin32.py", "pyiboot01_bootstrap.py",
    }
    if basename not in known_frames:
        return "unavailable"
    operations = {
        "<module>": "module", "__init__": "init", "install": "install",
        "find_spec": "find_spec", "_find_spec": "find_spec",
        "_find_and_load": "find_and_load", "_find_and_load_unlocked": "find_and_load_unlocked",
        "_load_unlocked": "load_unlocked", "exec_module": "exec_module",
        "create_module": "create_module", "get_code": "get_code", "get_data": "get_data",
        "_get_spec": "get_spec", "_path_isfile": "path_isfile", "_path_stat": "path_stat",
        "_compile_bytecode": "compile_bytecode", "_call_with_frames_removed": "call_with_frames_removed",
        "_setup": "setup", "_install": "install",
    }
    return operations.get(operation, "unavailable")


def _extension_load_cause(sample: str) -> str:
    """Classify only fixed Windows DLL-loader messages for known extensions."""
    match = re.search(r"\bdll load failed while importing (?:_ctypes|_socket|_ssl|zlib|_struct|_hashlib):\s*([^\r\n]{1,120})", sample)
    if not match:
        return "unavailable"
    reason = match.group(1).strip().rstrip(".")
    phrases = {
        "access is denied": "access_denied",
        "the specified module could not be found": "module_not_found",
        "the system cannot find the file specified": "module_not_found",
        "the specified procedure could not be found": "procedure_not_found",
        "a dynamic link library (dll) initialization routine failed": "dll_initialisation_failed",
        "%1 is not a valid win32 application": "bad_image_format",
    }
    if reason in phrases:
        return phrases[reason]
    code = re.match(r"\[winerror (5|126|127|193|1114)\]", reason)
    return {"5": "access_denied", "126": "module_not_found", "127": "procedure_not_found",
            "193": "bad_image_format", "1114": "dll_initialisation_failed"}.get(code.group(1), "unclassified") if code else "unclassified"


def _fatal_bootstrap_trace(sample: str, at_limit: bool, probe_target: str) -> dict[str, str]:
    """Classify the final traceback separately from caught importer probes.

    A traceback without the bootloader's unhandled-exception notice remains
    unconfirmed. No frame names or exception text are returned verbatim.
    """
    result = {"fatal_traceback": "absent", "fatal_error": "unavailable", "fatal_site": "unavailable",
              "fatal_operation": "unavailable", "fatal_target": "unavailable", "fatal_import_reason": "unavailable",
              "fatal_extension_cause": "unavailable", "fatal_winerror": "unavailable", "fatal_wsa_error": "unavailable",
              "fatal_wsa_status": "unavailable",
              "fatal_probe_correlation": "unavailable", "fatal_importer": "unavailable"}
    if at_limit:
        result["fatal_traceback"] = "at_limit"
        return result
    headers = list(re.finditer(r"(?m)^traceback \(most recent call last\):\s*$", sample))
    if not headers:
        return result
    trace = sample[headers[-1].end():]
    result["fatal_traceback"] = ("unhandled" if re.search(
        r"failed to execute script[^\r\n]{0,160}unhandled exception", sample) else "unconfirmed")
    errors = {"importerror", "modulenotfounderror", "permissionerror", "oserror", "filenotfounderror",
              "runtimeerror", "valueerror", "systemerror", "keyerror", "attributeerror", "typeerror",
              "indexerror", "nameerror", "unboundlocalerror", "assertionerror", "recursionerror",
              "eoferror", "unicodedecodeerror", "unicodeencodeerror", "syntaxerror", "memoryerror"}
    error_lines = [(match.group(1), match.group(0)) for match in re.finditer(r"(?m)^([a-z]+error|[a-z]+exception):[^\r\n]*", trace)]
    if not error_lines:
        return result
    kind, line = error_lines[0]
    if kind not in errors:
        return result
    result["fatal_error"] = kind
    if kind in {"importerror", "modulenotfounderror"}:
        if line.startswith("importerror: wsastartup failed:"):
            reason = "winsock_initialisation_failed"
            status = {"importerror: wsastartup failed: network not ready": "network_not_ready",
                      "importerror: wsastartup failed: requested version not supported": "version_unsupported"}
            result["fatal_wsa_status"] = status.get(line, "other_failure")
            code = re.fullmatch(r"importerror: wsastartup failed: error code ([0-9]{1,5})", line)
            if code:
                allowed = {"10013", "10014", "10022", "10036", "10067", "10091", "10092", "10093",
                           "10104", "10105", "10106", "10107"}
                if code.group(1) in allowed:
                    result["fatal_wsa_error"] = code.group(1)
                    result["fatal_wsa_status"] = "error_code"
                else:
                    result["fatal_wsa_status"] = "unrecognised_code"
        elif "partially initialized module" in line:
            reason = "circular_import"
        elif line.startswith("importerror: cannot import name "):
            reason = "missing_symbol"
        elif kind == "modulenotfounderror" or line.startswith("importerror: no module named "):
            reason = "missing_module"
        elif "dll load failed" in line:
            reason = "dll_load"
        else:
            reason = "unclassified"
        result["fatal_import_reason"] = reason
    frames = re.findall(r'(?m)^\s*file "([^"\r\n]+)", line \d+(?:, in ([^\r\n]{1,80}))?', trace[:trace.find(line)])
    # Report only fixed application/bootstrap categories from the nearest
    # matching frame. Paths and arbitrary module names never leave the host.
    importer_sites = {
        "omnix/provider_worker.py": "provider_worker",
        "omnix/providers.py": "provider_client",
        "omnix/pinned_http.py": "pinned_http",
        "omnix/lpac_provider_worker.py": "provider_worker",
        "omnix/guardian_isolated_worker.py": "guardian_worker",
        "omnix/worker_parent_watch.py": "parent_watch",
        "omnix/process_identity.py": "process_identity",
        "omnix_isolated_entry.py": "isolated_entry",
        "pyiboot01_bootstrap.py": "boot_script",
        "pyi_rth_multiprocessing.py": "multiprocessing_hook",
        "pyi_rth_inspect.py": "inspect_hook",
        "pyi_rth_pkgutil.py": "pkgutil_hook",
    }
    for frame, _ in reversed(frames):
        path = frame.replace("\\", "/")
        match = next((label for suffix, label in importer_sites.items()
                      if path == suffix or path.endswith("/" + suffix)), None)
        if match:
            result["fatal_importer"] = match
            break
    if frames:
        path, operation = frames[-1]
        path = path.replace("\\", "/")
        sites = {"pyimod01_archive.py": "archive", "pyimod02_importers.py": "importer",
                 "pyimod03_ctypes.py": "ctypes_hook", "pyiboot01_bootstrap.py": "boot_script",
                 "omnix_backend_entry.py": "backend_entry", "provider_worker.py": "provider_worker",
                 "lpac_provider_worker.py": "provider_worker", "guardian_isolated_worker.py": "guardian_worker",
                 "worker_parent_watch.py": "parent_watch", "process_identity.py": "process_identity",
                 "<frozen importlib._bootstrap>": "importlib_bootstrap",
                 "<frozen importlib._bootstrap_external>": "importlib_external"}
        stdlib_sites = {"ctypes/__init__.py": "stdlib_ctypes", "socket.py": "stdlib_socket",
                        "ssl.py": "stdlib_ssl", "hashlib.py": "stdlib_hashlib"}
        stdlib_site = next((label for suffix, label in stdlib_sites.items()
                            if path == suffix or path.endswith("/" + suffix)), None)
        result["fatal_site"] = stdlib_site or sites.get(path.rsplit("/", 1)[-1], "other")
        operations = {"<module>": "module", "install": "install", "exec_module": "exec_module",
                      "create_module": "create_module", "_find_and_load": "find_and_load",
                      "_find_and_load_unlocked": "find_and_load_unlocked", "_load_unlocked": "load_unlocked",
                      "worker_main": "worker_main", "watch_parent": "watch_parent"}
        result["fatal_operation"] = operations.get(operation, "unavailable")
    target = re.search(r"while importing (_ctypes|_socket|_ssl|_hashlib|_struct|zlib)\b|"
                       r"no module named ['\"](_ctypes|_socket|_ssl|_hashlib|_struct|zlib)['\"]", line)
    if target:
        result["fatal_target"] = target.group(1) or target.group(2)
        if probe_target in _PROBE_TARGETS:
            result["fatal_probe_correlation"] = "same_target" if result["fatal_target"] == probe_target else "different_target"
    result["fatal_extension_cause"] = _extension_load_cause(line)
    code = re.search(r"\[winerror (2|3|5|32|80|126|127|193|577|1114|14000|14001)\]|"
                     r"dll load failed with error code (2|3|5|32|80|126|127|193|577|1114|14000|14001)\b", line)
    if code:
        result["fatal_winerror"] = code.group(1) or code.group(2)
    return result


def classify_lpac_boot(stderr: bytes, stdout: bytes, exit_code: int, phase: str) -> dict[str, object]:
    """Return only allowlisted labels/counts; never return worker output or paths."""
    if not isinstance(stderr, bytes) or not isinstance(stdout, bytes):
        raise TypeError("LPAC diagnostics require bounded byte streams")
    sample = stderr[:_MAX_CAPTURE].decode("utf-8", errors="replace").casefold()
    # PyInstaller includes a separate LoadLibrary failure after the private
    # Python DLL path. Report only an exact, allowlisted Windows error phrase.
    # The path and all other bootloader output remain private.
    loadlibrary_cause = "unavailable"
    match = re.search(r"(?m)^\s*loadlibrary:\s*([^\r\n]{1,120})", sample)
    if match:
        reason = match.group(1).strip().rstrip(".")
        loadlibrary_cause = {
            "access is denied": "access_denied",
            "the specified module could not be found": "module_not_found",
            "the system cannot find the file specified": "module_not_found",
            "a dynamic link library (dll) initialization routine failed": "dll_initialisation_failed",
            "%1 is not a valid win32 application": "bad_image_format",
        }.get(reason, "unclassified")
    if "failed to load python" in sample or "python313.dll" in sample or "python3.dll" in sample:
        category = "python_runtime_load"
    elif "failed to extract" in sample or "failed to open archive" in sample or "pyimod" in sample:
        category = "bundle_or_archive"
    elif "modulenotfounderror" in sample or "importerror" in sample or "no module named" in sample:
        category = "python_import"
    elif "access is denied" in sample or "winerror 5" in sample or "error 5" in sample:
        category = "access_denied"
    elif "specified module could not be found" in sample or "winerror 126" in sample or "error 126" in sample:
        category = "dependency_load"
    elif "[pyi-" in sample or "pyinstaller" in sample:
        category = "pyinstaller_bootloader"
    else:
        category = "unclassified"
    # PyInstaller uses distinct messages for opening its embedded archive,
    # extracting entries and importing bootstrap modules. Never expose entry
    # names, paths, traceback text or arbitrary exception strings.
    bundle_cause = "unavailable"
    if category == "bundle_or_archive":
        if "failed to extract" in sample:
            bundle_cause = "archive_extract"
        elif "failed to open archive" in sample:
            bundle_cause = "archive_open"
        elif "pyimod" in sample:
            bundle_cause = "python_bootstrap"
    if stdout.startswith(b'{"type":"error"') or stdout.startswith(b'{"version":'):
        stage = "worker_protocol"
    elif category in {"python_runtime_load", "bundle_or_archive", "pyinstaller_bootloader"}:
        stage = "bootloader"
    elif stdout:
        stage = "unexpected_stdout"
    else:
        stage = "pre_protocol"
    bootstrap_module, bootstrap_error, bootstrap_winerror, bootstrap_extension = _bootstrap_details(sample)
    bootstrap_site, bootstrap_missing = _bootstrap_context(sample)
    bootstrap_reason, bootstrap_target, bootstrap_importer_line = _bootstrap_import_diagnosis(sample)
    probe_target, probe_reason = _bootstrap_probe_error(sample)
    return {**_fatal_bootstrap_trace(sample, len(stderr) >= _MAX_CAPTURE, probe_target),
            "phase": phase if phase in {"launch", "started", "write", "exit", "response"} else "unknown",
            "stage": stage, "stderr_category": category,
            "loadlibrary_cause": loadlibrary_cause, "bundle_cause": bundle_cause,
            "bootstrap_module": bootstrap_module, "bootstrap_error": bootstrap_error,
            "bootstrap_winerror": bootstrap_winerror, "bootstrap_extension": bootstrap_extension,
            "bootstrap_extension_cause": _extension_load_cause(sample),
            "bootstrap_site": bootstrap_site, "bootstrap_missing": bootstrap_missing,
            "bootstrap_operation": _bootstrap_operation(sample),
            "bootstrap_reason": bootstrap_reason, "bootstrap_target": bootstrap_target,
            "bootstrap_importer_line": bootstrap_importer_line,
            "bootstrap_probe_marker": _bootstrap_probe_marker(sample),
            "bootstrap_probe_target": probe_target, "bootstrap_probe_reason": probe_reason,
            "bootstrap_probe_winerror": _bootstrap_probe_winerror(sample, probe_target),
            "bootstrap_capture": "at_limit" if len(stderr) >= _MAX_CAPTURE else "below_limit",
            "stderr_bytes": min(len(stderr), _MAX_CAPTURE), "stdout_bytes": min(len(stdout), _MAX_CAPTURE),
            "stderr_at_capture_limit": len(stderr) >= _MAX_CAPTURE,
            "exit_hex": f"0x{exit_code & 0xFFFFFFFF:08x}"}
