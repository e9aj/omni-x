"""Run exact worker checks against a disposable copy with an experimental core."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def validate_core_abi(original: Path, experimental: Path) -> dict[str, int | bool]:
    """Check static ABI prerequisites before loading a disposable source build."""
    try:
        from .check_lpac_python_pe import inspect_python_pe
    except ImportError:
        from check_lpac_python_pe import inspect_python_pe
    before = inspect_python_pe(original, include_imports=True, include_exports=True)
    after = inspect_python_pe(experimental, include_imports=True, include_exports=True)
    required = {"Py_Initialize", "Py_GetVersion", "Py_FinalizeEx", "PyImport_ImportModule",
                "PyObject_CallObject", "PyErr_Occurred", "PyLong_FromLong"}
    for image in (before, after):
        if (image["machine"] != 0x8664 or not image["pe32_plus"] or not image["dll"]
                or not required.issubset(image["exports"])):
            raise ValueError("Python core architecture or required exports could not be verified")
    if after["embedded_manifest_present"] or after["external_manifest_present"]:
        raise ValueError("experimental Python core still has a manifest")
    old_exports, new_exports = set(before["exports"]), set(after["exports"])
    old_imports, new_imports = set(before["imports"]), set(after["imports"])
    # Counts are evidence of structural differences, not ABI compatibility or
    # signature verification. Source-built files are never distributed.
    return {"original_exports": len(old_exports), "experimental_exports": len(new_exports),
            "missing_exports": len(old_exports - new_exports), "added_exports": len(new_exports - old_exports),
            "missing_imports": len(old_imports - new_imports), "added_imports": len(new_imports - old_imports),
            "original_certificate_table": bool(before["certificate_table_present"]),
            "experimental_certificate_table": bool(after["certificate_table_present"])}


def validate_socket_abi(original: Path, experimental: Path) -> None:
    """Check the fixed extension's architecture, entry point and manifest state."""
    try:
        from .check_lpac_python_pe import inspect_python_pe
    except ImportError:
        from check_lpac_python_pe import inspect_python_pe
    before = inspect_python_pe(original, include_exports=True)
    after = inspect_python_pe(experimental, include_exports=True)
    for image in (before, after):
        if (image["machine"] != 0x8664 or not image["pe32_plus"] or not image["dll"]
                or "PyInit__socket" not in image["exports"]):
            raise ValueError("socket extension architecture or entry point could not be verified")
    if after["embedded_manifest_present"] or after["external_manifest_present"]:
        raise ValueError("experimental socket extension still has a manifest")


def install_experimental_socket(destination: Path, original: Path, socket: Path) -> None:
    """Replace only the fixed extension in the owned diagnostic copy."""
    try:
        from .cleanup_lpac_cpython_experiment import _checked
    except ImportError:
        from cleanup_lpac_cpython_experiment import _checked
    target = destination / "_internal" / "_socket.pyd"
    for path in (destination, target.parent, target, original, socket):
        _checked(path)
        if path.resolve(strict=True) != path.absolute():
            raise ValueError("redirected experimental socket path")
    if target == original or not 0 < socket.stat().st_size <= 64 * 1024 * 1024:
        raise ValueError("experimental socket copy could not be verified")
    validate_socket_abi(original, socket)
    original_hash, source_hash = digest(original), digest(socket)
    if digest(target) != original_hash or source_hash == original_hash:
        raise ValueError("experimental socket copy could not be verified")
    target.unlink()
    with socket.open("rb") as source, target.open("xb") as output:
        shutil.copyfileobj(source, output)
    if digest(target) != source_hash or digest(original) != original_hash:
        raise ValueError("experimental socket integrity verification failed")


def check_core_manifest(path: Path) -> None:
    """Require no PE manifest resource, reading the image as data only."""
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.LoadLibraryExW.argtypes = [wintypes.LPCWSTR, wintypes.HANDLE, wintypes.DWORD]
    kernel.LoadLibraryExW.restype = wintypes.HMODULE
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMODULE, ctypes.c_void_p,
                                      ctypes.c_void_p, ctypes.c_ssize_t)
    kernel.EnumResourceNamesW.argtypes = [wintypes.HMODULE, ctypes.c_void_p, callback_type, ctypes.c_ssize_t]
    kernel.EnumResourceNamesW.restype = wintypes.BOOL
    kernel.FreeLibrary.argtypes = [wintypes.HMODULE]
    handle = kernel.LoadLibraryExW(str(path), None, 0x22)  # data file / image resource
    if not handle:
        raise ValueError("experimental core resource unavailable")
    try:
        found = []
        @callback_type
        def record(_module, _type, _name, _parameter):
            found.append(True)
            return False
        ctypes.set_last_error(0)
        enumerated = kernel.EnumResourceNamesW(handle, 24, record, 0)  # RT_MANIFEST
        error = ctypes.get_last_error()
        if found or enumerated or error != 1813:  # ERROR_RESOURCE_TYPE_NOT_FOUND
            raise ValueError("experimental core manifest absence is unverified")
    finally:
        kernel.FreeLibrary(handle)


def host_load_control(path: Path) -> None:
    """Load the exact disposable core in a separate host process, then exit."""
    code = ("import ctypes,os,sys; "
            "library=ctypes.WinDLL(sys.argv[1],winmode=0x1100); "
            "kernel=ctypes.WinDLL('kernel32',use_last_error=True); "
            "kernel.GetModuleFileNameW.argtypes=[ctypes.c_void_p,ctypes.c_wchar_p,ctypes.c_uint32]; "
            "kernel.GetModuleFileNameW.restype=ctypes.c_uint32; "
            "buffer=ctypes.create_unicode_buffer(32768); "
            "length=kernel.GetModuleFileNameW(library._handle,buffer,len(buffer)); "
            "sys.exit(0 if 0<length<len(buffer) and os.path.samefile(buffer.value,sys.argv[1]) else 1)")
    result = subprocess.run([sys.executable, "-I", "-c", code, str(path)],
                            capture_output=True, timeout=20, check=False)
    if result.returncode != 0:
        raise ValueError("experimental core host positive control failed")


def reject_reparse_points(bundle: Path) -> None:
    for directory, dirs, files in os.walk(bundle, followlinks=False):
        for name in dirs + files:
            item = Path(directory) / name
            info = item.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
                raise ValueError("bundle contains a link or reparse point")


def make_experimental_copy(bundle: Path, core: Path, destination: Path) -> tuple[str, str]:
    """Never open the product DLL for writing or replace an existing file."""
    bundle = bundle.resolve(strict=True)
    core = core.resolve(strict=True)
    destination = destination.resolve()
    if destination.exists() or destination.is_relative_to(bundle):
        raise ValueError("destination must be a new directory outside the bundle")
    original = bundle / "_internal" / "python313.dll"
    if (not (bundle / "omnix-backend.exe").is_file() or not original.is_file() or
            not core.is_file() or not 0 < core.stat().st_size <= 64 * 1024 * 1024):
        raise ValueError("required bundle or core unavailable")
    reject_reparse_points(bundle)
    before = digest(original)
    experimental = digest(core)
    if before == experimental:
        raise ValueError("experimental core must differ from the product core")
    def ignore(directory: str, names: list[str]) -> set[str]:
        if Path(directory) == original.parent:
            return {name for name in names if name.casefold() == original.name.casefold()}
        return set()
    shutil.copytree(bundle, destination, ignore=ignore)
    target = destination / "_internal" / original.name
    with core.open("rb") as source, target.open("xb") as output:
        shutil.copyfileobj(source, output)
    if digest(target) != experimental or digest(original) != before:
        raise ValueError("core integrity verification failed")
    return before, experimental


def diagnostic_category(output: bytes) -> str:
    """Expose only the existing checks' fixed diagnostic categories."""
    match = re.search(rb'"stderr_category": "(python_runtime_load|bundle_or_archive|python_import|access_denied|dependency_load|pyinstaller_bootloader|unclassified)"', output)
    return match.group(1).decode("ascii") if match else "unavailable"


def diagnostic_bundle_cause(output: bytes) -> str:
    """Extract only a fixed bundle classification from the worker diagnostic."""
    if diagnostic_category(output) != "bundle_or_archive":
        return "unavailable"
    match = re.search(rb'"bundle_cause": "(archive_open|archive_extract|python_bootstrap|unavailable)"', output[:16384])
    return match.group(1).decode("ascii") if match else "unavailable"


def diagnostic_load_cause(output: bytes) -> str:
    """Return only a recognised loader category from bounded diagnostic output."""
    match = re.search(rb'"loadlibrary_cause": "(access_denied|module_not_found|dll_initialisation_failed|bad_image_format|unclassified|unavailable)"', output[:16384])
    return match.group(1).decode("ascii") if match else "unavailable"


def diagnostic_bootstrap_details(output: bytes) -> dict[str, str]:
    """Read only fixed labels produced by the worker diagnostic."""
    allowed = {
        "bootstrap_module": rb"pyimod01_archive|pyimod02_importers|pyimod03_ctypes|pyimod04_pywin32",
        "bootstrap_error": rb"permissionerror|modulenotfounderror|importerror|oserror|runtimeerror|valueerror|systemerror|filenotfounderror|keyerror|attributeerror|typeerror|indexerror|nameerror|unboundlocalerror|assertionerror|recursionerror|eoferror|unicodedecodeerror|unicodeencodeerror|syntaxerror|memoryerror",
        "bootstrap_winerror": rb"2|3|5|32|126|127|193|1114|14000|14001",
        "bootstrap_extension": rb"_ctypes|_socket|_ssl|zlib|_struct|_hashlib",
        "bootstrap_extension_cause": rb"access_denied|module_not_found|procedure_not_found|dll_initialisation_failed|bad_image_format|unclassified",
        "bootstrap_site": rb"archive|importer|ctypes_hook|win32_hook|boot_script|backend_entry|provider_worker|guardian_worker|importlib_bootstrap|importlib_external|zipimport|other",
        "bootstrap_operation": rb"module|init|install|find_spec|find_and_load|find_and_load_unlocked|load_unlocked|exec_module|create_module|get_code|get_data|get_spec|path_isfile|path_stat|compile_bytecode|call_with_frames_removed|setup",
        "bootstrap_capture": rb"at_limit|below_limit",
        "bootstrap_reason": rb"relative_path|directory_only|pyz_unmarshal|pyz_magic|python_magic|missing_pyz|pyz_reader_setup|missing_bytecode|relative_import|dll_load|circular_import|missing_symbol|missing_module|loader_name_mismatch|unclassified",
        "bootstrap_target": rb"sys|os|io|_thread|_frozen_importlib|pyimod01_archive|importlib|collections|encodings|types|enum|pathlib|typing|marshal|zlib|struct|ctypes|hashlib|json|re|_socket|_ctypes",
        "bootstrap_importer_line": rb"20|21|22|24|25|27|78|169|175|382|448|631|646|651",
        "bootstrap_probe_marker": rb"import_os|import_io|import_frozen|import_thread|import_archive|finder_lookup|loader_execute|loader_code|entrypoint_code|install|top_path|top_state|top_condition|top_definition|class_finder|class_loader|class_resource|class_entrypoint",
        "bootstrap_missing": rb"_ctypes|_socket|_ssl|zlib|_struct|_hashlib|_cffi_backend|_sqlite3|cryptography|cryptography\.hazmat\.bindings\._rust",
    }
    result = {}
    for field, values in allowed.items():
        match = re.search(rb'"' + field.encode("ascii") + rb'": "(' + values + rb')"', output[:16384])
        result[field] = match.group(1).decode("ascii") if match else "unavailable"
    return result


def check_protected_workers(destination: Path, environment: dict[str, str]) -> str:
    """Exercise the same protected staging and native checks as the product experiment."""
    env = environment | {"OMNIX_LPAC_ONEDIR": str(destination), "OMNIX_LPAC_IMMUTABLE_DIAGNOSTIC": "1"}
    try:
        result = subprocess.run([sys.executable, "scripts/check_packaged_lpac_immutable.py"],
                                env=env, capture_output=True, timeout=180, check=False)
    except subprocess.TimeoutExpired:
        return "timeout"
    # Report only exact, fixed-format check outcomes. Never forward raw output.
    checks = protected_worker_summary(result.stdout)
    for name, state, category in checks:
        print(f"Experimental protected worker check: kind={name} result={state} category={category}")
    for name, details in protected_boot_summary(result.stdout):
        print(f"Experimental protected boot: kind={name} " + " ".join(f"{key}={value}" for key, value in details.items()))
    required = {"native-access", "provider", "guardian", "protocol"}
    complete = (len(checks) == len(required) and {name for name, _, _ in checks} == required
                and all(state == "passed" and category == "none" for _, state, category in checks))
    return "passed" if result.returncode == 0 and complete else "failed"


def protected_boot_summary(output: bytes) -> list[tuple[str, dict[str, str]]]:
    """Project fixed labels from bounded diagnostic JSON, never raw worker output."""
    allowed = {
        "fatal_traceback": {"absent", "at_limit", "unhandled", "unconfirmed"},
        "fatal_error": {"importerror", "modulenotfounderror", "permissionerror", "oserror", "filenotfounderror",
                        "runtimeerror", "valueerror", "systemerror", "keyerror", "attributeerror", "typeerror",
                        "indexerror", "nameerror", "unboundlocalerror", "assertionerror", "recursionerror",
                        "eoferror", "unicodedecodeerror", "unicodeencodeerror", "syntaxerror", "memoryerror", "unavailable"},
        "fatal_site": {"archive", "importer", "ctypes_hook", "boot_script", "backend_entry", "provider_worker",
                       "guardian_worker", "parent_watch", "process_identity", "importlib_bootstrap", "importlib_external",
                       "stdlib_ctypes", "stdlib_socket", "stdlib_ssl", "stdlib_hashlib", "other", "unavailable"},
        "fatal_operation": {"module", "install", "exec_module", "create_module", "find_and_load", "find_and_load_unlocked",
                            "load_unlocked", "worker_main", "watch_parent", "unavailable"},
        "fatal_target": {"_ctypes", "_socket", "_ssl", "_hashlib", "_struct", "zlib", "unavailable"},
        "fatal_import_reason": {"circular_import", "missing_symbol", "missing_module", "dll_load", "winsock_initialisation_failed", "unclassified", "unavailable"},
        "fatal_wsa_error": {"10013", "10014", "10022", "10036", "10067", "10091", "10092", "10093",
                            "10104", "10105", "10106", "10107", "unavailable"},
        "fatal_wsa_status": {"network_not_ready", "version_unsupported", "error_code", "unrecognised_code",
                             "other_failure", "unavailable"},
        "fatal_extension_cause": {"access_denied", "module_not_found", "procedure_not_found", "dll_initialisation_failed",
                                  "bad_image_format", "unclassified", "unavailable"},
        "fatal_winerror": {"2", "3", "5", "32", "80", "126", "127", "193", "577", "1114", "14000", "14001", "unavailable"},
        "fatal_probe_correlation": {"same_target", "different_target", "unavailable"},
        "stage": {"bootloader", "pre_protocol", "worker_protocol", "unexpected_stdout"},
        "stderr_category": {"python_runtime_load", "bundle_or_archive", "python_import", "access_denied",
                            "dependency_load", "pyinstaller_bootloader", "unclassified"},
        "loadlibrary_cause": {"access_denied", "module_not_found", "dll_initialisation_failed", "bad_image_format", "unclassified", "unavailable"},
        "bundle_cause": {"archive_extract", "archive_open", "python_bootstrap", "unavailable"},
        "bootstrap_module": {"pyimod01_archive", "pyimod02_importers", "pyimod03_ctypes", "pyimod04_pywin32", "unavailable"},
        "bootstrap_error": {"permissionerror", "modulenotfounderror", "importerror", "oserror",
                            "runtimeerror", "valueerror", "systemerror", "filenotfounderror",
                            "keyerror", "attributeerror", "typeerror", "indexerror", "nameerror",
                            "unboundlocalerror", "assertionerror", "recursionerror", "eoferror",
                            "unicodedecodeerror", "unicodeencodeerror", "syntaxerror", "memoryerror", "unavailable"},
        "bootstrap_winerror": {"2", "3", "5", "32", "126", "127", "193", "1114", "14000", "14001", "unavailable"},
        "bootstrap_extension": {"_ctypes", "_socket", "_ssl", "zlib", "_struct", "_hashlib", "unavailable"},
        "bootstrap_extension_cause": {"access_denied", "module_not_found", "procedure_not_found", "dll_initialisation_failed", "bad_image_format", "unclassified", "unavailable"},
        "bootstrap_site": {"archive", "importer", "ctypes_hook", "win32_hook", "boot_script", "backend_entry", "provider_worker", "guardian_worker", "importlib_bootstrap", "importlib_external", "zipimport", "other", "unavailable"},
        "bootstrap_operation": {"module", "init", "install", "find_spec", "find_and_load", "find_and_load_unlocked",
                                "load_unlocked", "exec_module", "create_module", "get_code", "get_data", "get_spec",
                                "path_isfile", "path_stat", "compile_bytecode", "call_with_frames_removed", "setup", "unavailable"},
        "bootstrap_capture": {"at_limit", "below_limit"},
        "bootstrap_reason": {"relative_path", "directory_only", "pyz_unmarshal", "pyz_magic", "python_magic", "missing_pyz", "pyz_reader_setup", "missing_bytecode", "relative_import", "dll_load", "circular_import", "missing_symbol", "missing_module", "loader_name_mismatch", "unclassified", "unavailable"},
        "bootstrap_target": {"sys", "os", "io", "_thread", "_frozen_importlib", "pyimod01_archive", "importlib", "collections", "encodings", "types", "enum", "pathlib", "typing", "marshal", "zlib", "struct", "ctypes", "hashlib", "json", "re", "_socket", "_ctypes", "unavailable"},
        "bootstrap_importer_line": {"20", "21", "22", "24", "25", "27", "78", "169", "175", "382", "448", "631", "646", "651", "unavailable"},
        "bootstrap_probe_marker": {"import_os", "import_io", "import_frozen", "import_thread", "import_archive", "finder_lookup", "loader_execute", "loader_code", "entrypoint_code", "install", "top_path", "top_state", "top_condition", "top_definition", "class_finder", "class_loader", "class_resource", "class_entrypoint", "unavailable"},
        "bootstrap_probe_target": {"_socket", "_ctypes", "_ssl", "_hashlib", "_struct", "zlib", "_sqlite3", "_cffi_backend", "_winapi", "select", "os", "io", "ntpath", "stat", "importlib", "pathlib", "collections", "encodings", "types", "enum", "typing", "warnings", "functools", "zipimport", "tokenize", "pyimod01_archive", "unavailable"},
        "bootstrap_probe_reason": {"dll_load", "missing_module", "missing_symbol", "unclassified", "unavailable"},
        "bootstrap_probe_winerror": {"2", "3", "5", "32", "80", "126", "127", "193", "577", "1114", "14000", "14001", "unavailable"},
        "bootstrap_missing": {"_ctypes", "_socket", "_ssl", "zlib", "_struct", "_hashlib", "_cffi_backend", "_sqlite3", "cryptography", "cryptography.hazmat.bindings._rust", "unavailable"},
    }
    prefixes = {b"Immutable provider boot categories: ": "provider", b"Immutable Guardian boot categories: ": "guardian"}
    rows = {}
    for line in output[:16384].splitlines():
        for prefix, name in prefixes.items():
            if not line.startswith(prefix):
                continue
            if name in rows or len(line) > 4096:
                return []
            try:
                value = json.loads(line[len(prefix):])
            except (ValueError, UnicodeError, RecursionError):
                return []
            if not isinstance(value, dict) or any(not isinstance(value.get(key), str) or value[key] not in options
                                                   for key, options in allowed.items()):
                return []
            rows[name] = {key: value[key] for key in allowed}
    return list(rows.items())


def check_socket_extension(destination: Path, environment: dict[str, str]) -> bool:
    """Forward only a complete fixed-format hosted extension observation."""
    env = environment | {"OMNIX_LPAC_ONEDIR": str(destination), "OMNIX_LPAC_IMMUTABLE_DIAGNOSTIC": "1"}
    try:
        result = subprocess.run([sys.executable, "scripts/check_lpac_extension_load.py"],
                                env=env, capture_output=True, timeout=120, check=False)
    except subprocess.TimeoutExpired:
        print("LPAC socket extension observation: unavailable")
        return False
    try:
        from .check_lpac_extension_load import LOAD_CODES, PRELOAD_CODES
    except ImportError:  # Executed directly from the hosted workflow.
        from check_lpac_extension_load import LOAD_CODES, PRELOAD_CODES
    observations = []
    lines = result.stdout[:16384].splitlines()
    for label, codes in (("LPAC socket extension load", LOAD_CODES), ("LPAC socket after core load", PRELOAD_CODES)):
        prefix = f"{label}:".encode("ascii")
        matches = [line for line in lines if line.startswith(prefix)]
        allowed = {f"{label}: host=loaded host_code=0 lpac={name} lpac_code={code}".encode("ascii")
                   for code, name in codes.items()}
        if len(matches) != 1 or matches[0] not in allowed:
            print("LPAC socket extension observation: unavailable")
            return False
        observations.append(matches[0])
    if result.returncode != 0:
        print("LPAC socket extension observation: unavailable")
        return False
    for observation in observations:
        print(observation.decode("ascii"))
    return True


def check_socket_dependencies(destination: Path, environment: dict[str, str]) -> bool:
    """Forward fixed dependency observations only, never raw process output."""
    try:
        from .check_lpac_socket_dependencies import DEPENDENCIES, MAX_PROBES, STAGED_CODES
        from .check_lpac_extension_load import LOAD_CODES
    except ImportError:
        from check_lpac_socket_dependencies import DEPENDENCIES, MAX_PROBES, STAGED_CODES
        from check_lpac_extension_load import LOAD_CODES
    env = environment | {"OMNIX_LPAC_ONEDIR": str(destination), "OMNIX_LPAC_IMMUTABLE_DIAGNOSTIC": "1"}
    try:
        result = subprocess.run([sys.executable, "scripts/check_lpac_socket_dependencies.py"], env=env,
                                capture_output=True, timeout=480, check=False)
    except subprocess.TimeoutExpired:
        print("LPAC dependency observation: unavailable")
        return False
    lines = result.stdout[:16384].splitlines()
    allowed = {f"LPAC dependency: name={name} origin={origin} host={host} lpac={lpac}".encode("ascii")
               for name in DEPENDENCIES for origin in ("core", "socket", "both")
               for host, lpac in (("loaded", category) for category in LOAD_CODES.values())}
    allowed.update(f"LPAC dependency: name={name} origin={origin} host={host} lpac=not_run".encode("ascii")
                   for name in DEPENDENCIES for origin in ("core", "socket", "both")
                   for host in LOAD_CODES.values() if host != "loaded")
    observations = [line for line in lines if line.startswith(b"LPAC dependency:")]
    counts = [line for line in lines if line.startswith(b"LPAC dependency unprobed count=")]
    staged = [line for line in lines if line.startswith(b"LPAC staged vcruntime:")]
    staged_allowed = {f"LPAC staged vcruntime: host={host} lpac={lpac}".encode("ascii")
                      for host in STAGED_CODES.values()
                      for lpac in (STAGED_CODES.values() if host == "loaded" else ("not_run",))}
    names = [line.split(b" ")[2] for line in observations if line in allowed]
    if (result.returncode != 0 or not 1 <= len(observations) <= MAX_PROBES
            or any(line not in allowed for line in observations) or len(set(names)) != len(observations)
            or len(staged) != 1 or staged[0] not in staged_allowed
            or len(counts) != 1 or counts[0] not in {f"LPAC dependency unprobed count={n}".encode("ascii") for n in range(257)}):
        print("LPAC dependency observation: unavailable")
        return False
    for line in [*observations, *staged, *counts]:
        print(line.decode("ascii"))
    return True


def protected_worker_summary(output: bytes) -> list[tuple[str, str, str]]:
    """Extract only allowlisted categories from the bounded diagnostic output."""
    pattern = re.compile(rb"Immutable LPAC actual worker: kind=(native-access|provider|guardian|protocol) "
                         rb"result=(passed|failed)(?: category=(profile|directory|staging|launch|access|cleanup|"
                         rb"worker_boot|native_compile|host_control|native_boundary))?")
    result = []
    for line in output[:16384].splitlines():
        match = pattern.fullmatch(line)
        if match and len(result) < 4:
            name, state, category = match.groups()
            result.append((name.decode("ascii"), state.decode("ascii"), (category or b"none").decode("ascii")))
    return result


def worker_matrix_summary(output: bytes) -> list[tuple[str, str, str, str]]:
    """Accept exactly one fixed observation per synthetic protocol case."""
    try:
        from .check_lpac_worker_matrix import CASES, RESULTS, STAGES, CATEGORIES
    except ImportError:
        from check_lpac_worker_matrix import CASES, RESULTS, STAGES, CATEGORIES
    pattern = re.compile(rb"LPAC worker matrix: case=([a-z-]+) result=([a-z_]+) stage=([a-z_]+) category=([a-z_]+)")
    rows = []
    for line in output[:16384].splitlines():
        if not line.startswith(b"LPAC worker matrix:"):
            continue
        match = pattern.fullmatch(line)
        if not match:
            return []
        row = tuple(part.decode("ascii") for part in match.groups())
        label, result, stage, category = row
        if (label not in CASES or result not in RESULTS or stage not in STAGES or category not in CATEGORIES
                or (result == "passed" and (stage, category) != ("none", "none"))):
            return []
        rows.append(row)
    return rows if tuple(row[0] for row in rows) == CASES else []


def check_worker_matrix(destination: Path, environment: dict[str, str]) -> bool:
    env = environment | {"OMNIX_LPAC_ONEDIR": str(destination), "OMNIX_LPAC_IMMUTABLE_DIAGNOSTIC": "1"}
    try:
        result = subprocess.run([sys.executable, "scripts/check_lpac_worker_matrix.py"], env=env,
                                capture_output=True, timeout=480, check=False)
    except subprocess.TimeoutExpired:
        print("LPAC worker matrix observation: unavailable")
        return False
    rows = worker_matrix_summary(result.stdout)
    if not rows:
        print("LPAC worker matrix observation: unavailable")
        return False
    for label, state, stage, category in rows:
        print(f"LPAC worker matrix: case={label} result={state} stage={stage} category={category}")
    return result.returncode == 0 and all(state == "passed" for _, state, _, _ in rows)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--core", type=Path, required=True)
    parser.add_argument("--socket", type=Path)
    parser.add_argument("--destination", type=Path, required=True)
    args = parser.parse_args()
    if (os.name != "nt" or os.environ.get("GITHUB_ACTIONS") != "true" or
            os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted" or
            os.environ.get("OMNIX_LPAC_CPYTHON_EXPERIMENT") != "1"):
        raise SystemExit("hosted Windows experiment required")
    temp = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    for path in (args.core, args.destination, *([args.socket] if args.socket else [])):
        if not path.resolve().is_relative_to(temp) or path.resolve() == temp:
            raise SystemExit("experiment files must be inside runner temporary storage")
    check_core_manifest(args.core.resolve(strict=True))
    abi = validate_core_abi(args.bundle / "_internal" / "python313.dll", args.core.resolve(strict=True))
    print("Experimental core static ABI: " + " ".join(f"{key}={value}" for key, value in abi.items()))
    original, experimental = make_experimental_copy(args.bundle, args.core, args.destination)
    if args.socket:
        install_experimental_socket(args.destination.resolve(strict=True),
                                    (args.bundle / "_internal" / "_socket.pyd").resolve(strict=True),
                                    args.socket.resolve(strict=True))
        print("Experimental socket extension verified in disposable copy")
    host_load_control(args.destination / "_internal" / "python313.dll")
    print(f"Original core SHA-256={original}; experimental core SHA-256={experimental}")
    env = os.environ.copy()
    env["OMNIX_LPAC_ONEDIR"] = str(args.destination)
    env.pop("OMNIX_LPAC_TRACE_ACTIVE", None)
    env.pop("OMNIX_LPAC_IMMUTABLE_DIAGNOSTIC", None)
    failed = not check_socket_extension(args.destination, env)
    failed |= not check_socket_dependencies(args.destination, env)
    for kind, script in (("provider", "scripts/check_packaged_lpac_worker.py"),
                         ("guardian", "scripts/check_packaged_lpac_guardian.py"),
                         ("protocol-boundaries", "scripts/check_packaged_lpac_protocol_boundaries.py")):
        try:
            result = subprocess.run([sys.executable, script], env=env, capture_output=True, timeout=60)
            passed = result.returncode == 0
            category = diagnostic_category(result.stderr) if not passed else "none"
            bundle_cause = diagnostic_bundle_cause(result.stderr) if not passed else "unavailable"
            load_cause = diagnostic_load_cause(result.stderr) if not passed else "unavailable"
            bootstrap = diagnostic_bootstrap_details(result.stderr) if not passed else diagnostic_bootstrap_details(b"")
        except subprocess.TimeoutExpired:
            passed = False
            category = "timeout"
            bundle_cause = "unavailable"
            load_cause = "unavailable"
            bootstrap = diagnostic_bootstrap_details(b"")
        print(f"Experimental actual LPAC worker: kind={kind} result={'passed' if passed else 'failed'} category={category} bundle_cause={bundle_cause} load_cause={load_cause} "
              + " ".join(f"{key}={value}" for key, value in bootstrap.items()))
        failed |= not passed
    protected = check_protected_workers(args.destination, env)
    print(f"Experimental protected LPAC actual workers: result={protected}")
    failed |= protected != "passed"
    failed |= not check_worker_matrix(args.destination, env)
    if failed:
        raise SystemExit("experimental actual worker checks failed")


if __name__ == "__main__":
    main()
