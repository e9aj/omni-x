"""Read-only execute-right diagnostic for the actual packaged LPAC bundle.

The native fixture is compiled into the disposable build directory, copied by
the existing LPAC launcher with the same _internal bundle as the real workers,
and removed after use. It never loads Python or contacts a target.
"""
from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
import struct
import subprocess

from omnix.windows_lpac_worker import LpacWorker
if __package__:
    from .lpac_import_symbols import import_symbols
    from .lpac_loader_images import (manifest_differential_images, validated_manifest_bytes, without_common_controls_dependency,
                                     without_entry_point, without_manifest_resource)
else:
    from lpac_import_symbols import import_symbols
    from lpac_loader_images import (manifest_differential_images, validated_manifest_bytes, without_common_controls_dependency,
                                    without_entry_point, without_manifest_resource)

# Fixed categories from the hosted native diagnostic. Unknown codes must never
# be interpreted as a successful load or printed as raw operating-system data.
DIAGNOSTIC_LOAD_LABELS = {
    0: "loaded", 80: "access denied", 81: "module missing",
    82: "initialisation failed", 83: "other failure",
    84: "side-by-side configuration failed", 85: "invalid image format",
    86: "invalid parameter", 87: "image hash verification failed",
}
ACTIVATION_LABELS = {0: "created", 71: "access denied", 72: "resource missing",
                     73: "side-by-side configuration failed", 74: "manifest configuration failed",
                     75: "other failure"}
# A fixed, dependency-free assembly identity distinguishes a general activation
# context denial from one caused by declarations in the Python manifest.
MINIMAL_CONTROL_MANIFEST = (
    b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    b'<assembly xmlns="urn:schemas-microsoft-com:asm.v1" manifestVersion="1.0">'
    b'<assemblyIdentity type="win32" name="OmniX.Diagnostic.Control" version="1.0.0.0"/>'
    b'</assembly>'
)


def manifest_file_context_label(code: int) -> str:
    """Decode only fixed native results; unexpected codes are inconclusive."""
    read_errors = {76: "read_denied", 77: "read_failed", 78: "read_invalid"}
    if code in read_errors:
        return read_errors[code]
    labels = ("created", "access_denied", "resource_missing", "sxs_configuration",
              "manifest_configuration", "other_failure")
    value = code - 1000
    if not 0 <= value <= 55 or value // 10 >= len(labels) or value % 10 >= len(labels):
        raise ValueError("unrecognised manifest file context result")
    return f"read_allowed default={labels[value // 10]} explicit_directory={labels[value % 10]}"


def check_manifest_file_context(probe: Path, host_env: dict[str, str]) -> str:
    """Separate file access from context construction for the fixed minimal manifest."""
    arguments = ("runtime-actctx-file-control", "minimal")
    host = subprocess.run([str(probe), *arguments], env=host_env, timeout=20, capture_output=True)
    if host.returncode != 1000:
        raise ValueError("manifest file context host control unavailable")
    with LpacWorker(probe, arguments, stage_bundle=True) as worker:
        code = worker.wait(20_000)
    return "minimal manifest file/context: host=created lpac=" + manifest_file_context_label(code)


def direct_runtime_imports(runtime: Path) -> tuple[str, ...]:
    """Read only bounded PE import names; no dependency content or path leaves CI."""
    if runtime.stat().st_size > 64 * 1024 * 1024:
        raise RuntimeError("packaged Python runtime exceeds diagnostic size limit")
    data = runtime.read_bytes()

    def word(offset: int) -> int:
        if offset < 0 or offset + 2 > len(data):
            raise RuntimeError("packaged Python import table is malformed")
        return struct.unpack_from("<H", data, offset)[0]

    def dword(offset: int) -> int:
        if offset < 0 or offset + 4 > len(data):
            raise RuntimeError("packaged Python import table is malformed")
        return struct.unpack_from("<I", data, offset)[0]

    if len(data) < 0x40 or data[:2] != b"MZ":
        raise RuntimeError("packaged Python runtime is not a PE image")
    pe = dword(0x3C)
    if pe + 24 > len(data) or data[pe:pe + 4] != b"PE\x00\x00":
        raise RuntimeError("packaged Python runtime PE signature is invalid")
    section_count, optional_size = word(pe + 6), word(pe + 20)
    if not 1 <= section_count <= 96 or optional_size < 120:
        raise RuntimeError("packaged Python runtime PE headers are invalid")
    optional = pe + 24
    magic = word(optional)
    if magic == 0x20B:
        directory_count, import_entry = dword(optional + 108), optional + 112 + 8
    elif magic == 0x10B:
        directory_count, import_entry = dword(optional + 92), optional + 96 + 8
    else:
        raise RuntimeError("packaged Python runtime PE format is unsupported")
    if directory_count < 2 or import_entry + 8 > optional + optional_size:
        raise RuntimeError("packaged Python import directory is missing")
    import_rva = dword(import_entry)
    section_table = optional + optional_size
    if section_table + section_count * 40 > len(data):
        raise RuntimeError("packaged Python section table is malformed")

    def file_offset(rva: int) -> int:
        for index in range(section_count):
            section = section_table + index * 40
            virtual_size, virtual_address = dword(section + 8), dword(section + 12)
            raw_size, raw_start = dword(section + 16), dword(section + 20)
            if virtual_address <= rva < virtual_address + max(virtual_size, raw_size):
                relative = rva - virtual_address
                if relative < raw_size and raw_start + relative < len(data):
                    return raw_start + relative
        raise RuntimeError("packaged Python import RVA is outside file sections")

    if import_rva == 0:
        raise RuntimeError("packaged Python import directory is empty")
    names: list[str] = []
    for index in range(32):
        descriptor = file_offset(import_rva + index * 20)
        if descriptor + 20 > len(data):
            raise RuntimeError("packaged Python import descriptor is truncated")
        if data[descriptor:descriptor + 20] == b"\x00" * 20:
            break
        name_offset = file_offset(dword(descriptor + 12))
        end = data.find(b"\x00", name_offset, min(len(data), name_offset + 81))
        if end < 0:
            raise RuntimeError("packaged Python import name is malformed")
        try:
            name = data[name_offset:end].decode("ascii")
        except UnicodeDecodeError as exc:
            raise RuntimeError("packaged Python import name is malformed") from exc
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,76}\.dll", name, re.IGNORECASE):
            raise RuntimeError("packaged Python import name is invalid")
        if name.lower() not in {item.lower() for item in names}:
            names.append(name)
    else:
        raise RuntimeError("packaged Python direct import count exceeds diagnostic limit")
    if not names:
        raise RuntimeError("packaged Python direct import table is empty")
    return tuple(names)


def classify_loader_context(mode: str, host_code: int, lpac_code: int) -> str:
    """Reduce a bounded native probe to fixed labels without logging paths."""
    outcomes = {
        "runtime-current-directory": {
            0: "current-directory reopen allowed inside LPAC",
            70: "inherited current directory unavailable inside LPAC",
            71: "inherited current-directory reopen denied inside LPAC",
            72: "inherited current-directory reopen failed for another reason inside LPAC",
        },
        "runtime-known-dlls": {
            0: "KnownDlls query/traverse allowed inside LPAC",
            73: "KnownDlls query/traverse denied inside LPAC",
            74: "KnownDlls query/traverse failed for another reason inside LPAC",
        },
    }
    if mode not in outcomes:
        raise ValueError("unknown loader-context diagnostic")
    if host_code != 0:
        return f"{mode} host positive control inconclusive"
    if lpac_code not in outcomes[mode]:
        raise RuntimeError("LPAC loader-context probe returned an unrecognised category")
    return outcomes[mode][lpac_code]


def check_import_symbols(bundle: Path, probe: Path, host_env: dict[str, str]) -> str:
    """Compare exact imported exports without invoking them or changing permissions."""
    symbols = import_symbols(bundle / "_internal" / "python313.dll")
    if not symbols:
        return "import symbol table empty; comparison inconclusive"
    manifest = bundle / "_internal" / "omnix-lpac-import-symbols.txt"
    # Exclusive creation and cleanup keep any pre-existing bundle file intact.
    created = False
    try:
        with manifest.open("x", encoding="ascii", newline="\n") as output:
            created = True
            for module, symbol in symbols:
                output.write(f"{module}|{symbol}\n")
        arguments = ("runtime-probe-symbols", "python313.dll")
        host = subprocess.run([str(probe), *arguments], env=host_env, timeout=20, capture_output=True)
        if host.returncode != 0:
            return "import symbol host positive control inconclusive"
        with LpacWorker(probe, arguments, stage_bundle=True) as worker:
            code = worker.wait(20_000)
        if code == 0:
            return f"all {len(symbols)} imported symbols resolved inside LPAC"
        if 0x10000000 <= code < 0x10000000 + 4 * len(symbols):
            index, category = divmod(code - 0x10000000, 4)
            module, symbol = symbols[index]
            cause = {0: "missing", 1: "access denied", 2: "other resolution failure"}.get(category, "unclassified")
            return f"import {module} export {symbol}: {cause} inside LPAC"
        if 0x20000000 <= code < 0x20000000 + len(symbols):
            return f"import {symbols[code - 0x20000000][0]} module load failed during symbol comparison"
        return "import symbol comparison returned an unclassified result"
    finally:
        if created:
            manifest.unlink()


def check_entry_point(bundle: Path, probe: Path, host_env: dict[str, str]) -> str:
    """Compare disposable copies only. Never modify or execute the product image."""
    internal = bundle / "_internal"
    original = internal / "python313.dll"
    if original.stat().st_size > 64 * 1024 * 1024:
        raise ValueError("Python image exceeds diagnostic limit")
    data = original.read_bytes()
    modified = without_entry_point(data)
    created: list[Path] = []
    results = []
    try:
        for name, content in (("omnix-python-control.dll", data), ("omnix-python-no-entry.dll", modified)):
            path = internal / name
            with path.open("xb") as output:
                created.append(path)
                output.write(content)
        for path in created:
            arguments = ("runtime-load-diagnostic-copy", path.name)
            host = subprocess.run([str(probe), *arguments], env=host_env, timeout=20, capture_output=True)
            if host.returncode != 0:
                return "entry-point comparison host positive control inconclusive"
            with LpacWorker(probe, arguments, stage_bundle=True) as worker:
                results.append(worker.wait(20_000))
        labels = DIAGNOSTIC_LOAD_LABELS
        if any(code not in labels for code in results):
            return "entry-point comparison returned an unclassified result"
        return f"renamed control {labels[results[0]]}, entry-point-removed copy {labels[results[1]]} inside LPAC"
    finally:
        for path in reversed(created):
            path.unlink()


def check_manifest_resource(bundle: Path, probe: Path, host_env: dict[str, str]) -> str:
    """Test the manifest hypothesis with a disposable resource-index copy."""
    internal = bundle / "_internal"
    original = internal / "python313.dll"
    if original.stat().st_size > 64 * 1024 * 1024:
        raise ValueError("Python image exceeds diagnostic limit")
    modified = without_manifest_resource(original.read_bytes())
    path = internal / "omnix-python-no-manifest.dll"
    created = False
    try:
        with path.open("xb") as output:
            created = True
            output.write(modified)
        arguments = ("runtime-load-diagnostic-copy", path.name)
        host = subprocess.run([str(probe), *arguments], env=host_env, timeout=20, capture_output=True)
        if host.returncode != 0:
            return "manifest-removed copy host positive control inconclusive"
        with LpacWorker(probe, arguments, stage_bundle=True) as worker:
            code = worker.wait(20_000)
        label = DIAGNOSTIC_LOAD_LABELS.get(code, "unclassified failure")
        return f"manifest-removed copy {label} inside LPAC"
    finally:
        if created:
            path.unlink()


def check_common_controls_dependency(bundle: Path, probe: Path, host_env: dict[str, str]) -> str:
    """Compare a disposable image with only the Common Controls dependency removed."""
    internal = bundle / "_internal"
    original = internal / "python313.dll"
    if original.stat().st_size > 64 * 1024 * 1024:
        raise ValueError("Python image exceeds diagnostic limit")
    modified = without_common_controls_dependency(original.read_bytes())
    path = internal / "omnix-python-no-common-controls.dll"
    created = False
    try:
        with path.open("xb") as output:
            created = True
            output.write(modified)
        arguments = ("runtime-load-diagnostic-copy", path.name)
        host = subprocess.run([str(probe), *arguments], env=host_env, timeout=20, capture_output=True)
        if host.returncode != 0:
            return "Common Controls comparison host positive control inconclusive"
        with LpacWorker(probe, arguments, stage_bundle=True) as worker:
            code = worker.wait(20_000)
        label = DIAGNOSTIC_LOAD_LABELS.get(code, "unclassified failure")
        return f"Common Controls dependency-removed copy {label} inside LPAC"
    finally:
        if created:
            path.unlink()


def check_activation_context(probe: Path, host_env: dict[str, str]) -> str:
    """Compare creation of fixed embedded contexts without activating them."""
    labels = ACTIVATION_LABELS
    observations = []
    for resource in (1, 2, 3):
        arguments = (f"runtime-actctx-{resource}", "python313.dll")
        host = subprocess.run([str(probe), *arguments], env=host_env, timeout=20, capture_output=True)
        if host.returncode not in labels:
            raise ValueError("unrecognised activation context control result")
        if host.returncode != 0:
            observations.append(f"resource {resource} host {labels[host.returncode]}")
            continue
        with LpacWorker(probe, arguments, stage_bundle=True) as worker:
            code = worker.wait(20_000)
        if code not in labels:
            raise ValueError("unrecognised activation context result")
        observations.append(f"resource {resource} host created, LPAC {labels[code]}")
    return "activation contexts: " + ", ".join(observations)


def check_external_activation_context(bundle: Path, probe: Path, host_env: dict[str, str]) -> str:
    """Compare identical manifest bytes as files, without activating either context."""
    internal = bundle / "_internal"
    original = internal / "python313.dll"
    if original.stat().st_size > 64 * 1024 * 1024:
        raise ValueError("Python image exceeds diagnostic limit")
    original_manifest, stripped_manifest = validated_manifest_bytes(original.read_bytes())
    observations = []
    for name, manifest in (
        ("omnix-lpac-original.manifest", original_manifest),
        ("omnix-lpac-no-controls.manifest", stripped_manifest),
        ("omnix-lpac-minimal.manifest", MINIMAL_CONTROL_MANIFEST),
    ):
        path = internal / name
        created = False
        try:
            with path.open("xb") as output:
                created = True
                output.write(manifest)
            arguments = ("runtime-actctx-external", name)
            host = subprocess.run([str(probe), *arguments], env=host_env, timeout=20, capture_output=True)
            if host.returncode not in ACTIVATION_LABELS:
                raise ValueError("unrecognised external activation control")
            if host.returncode != 0:
                observations.append(f"{name} host {ACTIVATION_LABELS[host.returncode]}")
                continue
            with LpacWorker(probe, arguments, stage_bundle=True) as worker:
                code = worker.wait(20_000)
            if code not in ACTIVATION_LABELS:
                raise ValueError("unrecognised external activation result")
            observations.append(f"{name} host created, LPAC {ACTIVATION_LABELS[code]}")
            if name == "omnix-lpac-minimal.manifest":
                observations.append(check_manifest_file_context(probe, host_env))
        finally:
            if created:
                path.unlink()
    return "external activation contexts: " + ", ".join(observations)


def check_manifest_differentials(bundle: Path, probe: Path, host_env: dict[str, str]) -> str:
    """Compare fixed disposable copies after full-manifest removal loads."""
    internal = bundle / "_internal"
    original = internal / "python313.dll"
    if original.stat().st_size > 64 * 1024 * 1024:
        raise ValueError("Python image exceeds diagnostic limit")
    images = manifest_differential_images(original.read_bytes())
    labels = DIAGNOSTIC_LOAD_LABELS
    observations = []
    for label in ("no-trust", "no-compat", "no-settings", "no-trust-compat",
                  "no-trust-settings", "no-compat-settings", "minimal"):
        path = internal / f"omnix-python-{label}.dll"
        created = False
        try:
            with path.open("xb") as output:
                created = True
                output.write(images[label])
            arguments = ("runtime-load-diagnostic-copy", path.name)
            host = subprocess.run([str(probe), *arguments], env=host_env, timeout=20, capture_output=True)
            if host.returncode != 0:
                cause = labels.get(host.returncode, "unclassified failure")
                observations.append(f"{label} host positive control inconclusive ({cause})")
                continue
            with LpacWorker(probe, arguments, stage_bundle=True) as worker:
                code = worker.wait(20_000)
            if code not in labels:
                raise ValueError("unrecognised manifest differential result")
            observations.append(f"{label} {labels[code]} inside LPAC")
        finally:
            if created:
                path.unlink()
    return "manifest differentials: " + ", ".join(observations)


def check_runtime_execute(bundle: Path) -> str:
    bundle = bundle.resolve(strict=True)
    runtime = bundle / "_internal" / "python313.dll"
    if os.name != "nt" or not runtime.is_file() or not (bundle / "omnix-backend.exe").is_file():
        raise RuntimeError("packaged LPAC execute diagnostic requires the actual Windows onedir build")
    rustc = shutil.which("rustc")
    if not rustc:
        raise RuntimeError("packaged LPAC execute diagnostic requires the existing Rust toolchain")
    probe = bundle / "omnix-lpac-runtime-execute-probe.exe"
    if probe.exists():
        raise RuntimeError("disposable LPAC execute probe path is already occupied")
    source = Path(__file__).with_name("windows_isolation_fixture.rs").resolve(strict=True)
    control_source = Path(__file__).with_name("lpac_loader_control.rs").resolve(strict=True)
    control = bundle / "_internal" / "omnix-lpac-loader-control.dll"
    if control.exists():
        raise RuntimeError("disposable LPAC loader control path is already occupied")
    try:
        # This is the trusted CI compiler, not the isolated worker. Use the
        # same runner toolchain environment as test_windows_lpac_boundary.ps1;
        # rustc's MSVC linker needs host SDK variables that vary by runner.
        # LpacWorker below still supplies its own narrow child environment.
        compiled = subprocess.run([rustc, "-O", "--edition=2021", str(source), "-o", str(probe)],
                                  timeout=60, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        if compiled.returncode != 0:
            # Never publish raw compiler output: it can include absolute runner
            # paths or environment details. Preserve only a fixed failure class.
            detail = compiled.stderr.lower()
            cause = ("linker" if b"linker" in detail or b"lnk" in detail else
                     "toolchain" if b"rustup" in detail or b"toolchain" in detail else
                     "filesystem" if b"access is denied" in detail or b"permission denied" in detail else
                     "source" if b"couldn't read" in detail or b"cannot read" in detail else "other")
            raise RuntimeError(f"trusted native LPAC diagnostic compilation failed: {cause}")
        system_root = os.environ.get("SystemRoot")
        if not system_root:
            raise RuntimeError("Windows system root is unavailable for the execute positive control")
        host_env = {"LOCALAPPDATA": str(bundle), "SystemRoot": system_root,
                    "WINDIR": system_root, "PATH": str(Path(system_root) / "System32")}
        host = subprocess.run([str(probe), "runtime-execute-bundle", "python313.dll"],
                              env=host_env, timeout=10, capture_output=True)
        if host.returncode != 0:
            raise RuntimeError("host positive control could not execute the staged Python DLL file")
        with LpacWorker(probe, ("runtime-execute-bundle", "python313.dll"), stage_bundle=True) as worker:
            code = worker.wait(15_000)
        if code == 25:
            return "staged Python DLL read allowed but FILE_EXECUTE denied for the actual LPAC token"
        if code == 20:
            return "staged Python DLL read denied for the actual LPAC token"
        if code == 26:
            return "staged Python DLL FILE_EXECUTE failed for an unclassified reason"
        if code != 0:
            raise RuntimeError("LPAC execute probe did not return a recognised diagnostic category")
        host_load = subprocess.run([str(probe), "runtime-load-bundle", "python313.dll"],
                                   env=host_env, timeout=10, capture_output=True)
        # The ordinary search may omit _internal in this standalone fixture.
        # Require at least one host load mode to succeed before interpreting
        # the LPAC comparison; 31/32 mean the scoped search succeeded.
        if host_load.returncode not in {0, 31, 32}:
            raise RuntimeError("host positive control could not resolve the staged Python DLL dependencies")
        with LpacWorker(probe, ("runtime-load-bundle", "python313.dll"), stage_bundle=True) as worker:
            load_code = worker.wait(15_000)
        outcomes = {
            0: "ordinary LoadLibrary succeeded inside LPAC; packaged boot failure needs bootloader-specific diagnosis",
            20: "staged Python DLL read failed during loader comparison",
            25: "staged Python DLL FILE_EXECUTE failed during loader comparison",
            27: "primary Python image mapping denied before dependency resolution inside LPAC",
            28: "primary Python image mapping failed for another redacted reason before dependency resolution inside LPAC",
            31: "ordinary LoadLibrary denied but scoped DLL dependency search succeeded inside LPAC",
            32: "ordinary LoadLibrary failed for another reason but scoped DLL dependency search succeeded inside LPAC",
            33: "ordinary and scoped DLL dependency loads both returned access denied inside LPAC",
            34: "ordinary load denied and scoped dependency load reported a missing module inside LPAC",
            35: "ordinary load denied and scoped dependency load reported DLL initialisation failure inside LPAC",
            36: "ordinary and scoped dependency loads both reported a missing module inside LPAC",
            37: "ordinary and scoped dependency loads failed with another redacted error combination inside LPAC",
        }
        if load_code not in outcomes:
            raise RuntimeError("LPAC loader comparison did not return a recognised diagnostic category")
        detail = "staged Python DLL read and FILE_EXECUTE allowed; " + outcomes[load_code]
        if load_code == 33:
            # Compare a tiny trusted DLL in the same staged bundle and LPAC
            # token without changing an ACL, capability or product setting.
            control_build = subprocess.run(
                [rustc, "-O", "--edition=2021", "--crate-type=cdylib", str(control_source), "-o", str(control)],
                timeout=60, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            if control_build.returncode != 0 or not control.is_file():
                raise RuntimeError("trusted native LPAC loader control compilation failed")
            control_args = ("runtime-load-control", control.name)
            host_control = subprocess.run([str(probe), *control_args], env=host_env,
                                          timeout=10, capture_output=True)
            if host_control.returncode != 0:
                raise RuntimeError("host positive control could not load the disposable DLL")
            with LpacWorker(probe, control_args, stage_bundle=True) as worker:
                control_code = worker.wait(15_000)
            control_outcomes = {
                0: "same-bundle native DLL loaded inside LPAC",
                80: "same-bundle native DLL load denied inside LPAC",
                81: "same-bundle native DLL dependency missing inside LPAC",
                82: "same-bundle native DLL initialisation failed inside LPAC",
                83: "same-bundle native DLL load failed for another redacted reason inside LPAC",
            }
            if control_code not in control_outcomes:
                raise RuntimeError("LPAC loader control returned an unrecognised category")
            detail += "; " + control_outcomes[control_code]
            names = direct_runtime_imports(runtime)
            arguments = ("runtime-probe-imports", ",".join(names))
            host_imports = subprocess.run([str(probe), *arguments], env=host_env,
                                          timeout=15, capture_output=True)
            if host_imports.returncode != 0:
                return detail + "; direct-import host positive control was inconclusive"
            with LpacWorker(probe, arguments, stage_bundle=True) as worker:
                import_code = worker.wait(15_000)
            for base, category in ((100, "access denied"), (150, "missing"),
                                   (200, "initialisation failed"), (250, "other load failure")):
                index = import_code - base
                if 0 <= index < len(names):
                    return detail + f"; direct import {names[index]}: {category} inside LPAC"
            if import_code == 0:
                return detail + "; preloading all direct Python imports allowed the primary DLL to load inside LPAC"
            if import_code in {300, 301, 302, 303}:
                category = {300: "access denied", 301: "missing module", 302: "initialisation failed",
                            303: "another redacted load failure"}[import_code]
                detail += f"; all direct imports loaded, but primary DLL still reported {category}"
                if import_code == 300:
                    try:
                        symbols = check_import_symbols(bundle, probe, host_env)
                        detail += "; " + symbols
                        if symbols.startswith("all ") and symbols.endswith(" imported symbols resolved inside LPAC"):
                            entry = check_entry_point(bundle, probe, host_env)
                            detail += "; " + entry
                            if entry == "renamed control access denied, entry-point-removed copy access denied inside LPAC":
                                manifest = check_manifest_resource(bundle, probe, host_env)
                                detail += "; " + manifest
                                if manifest == "manifest-removed copy loaded inside LPAC":
                                    common = check_common_controls_dependency(bundle, probe, host_env)
                                    detail += "; " + common
                                    if common == "Common Controls dependency-removed copy access denied inside LPAC":
                                        detail += "; " + check_activation_context(probe, host_env)
                                        detail += "; " + check_external_activation_context(bundle, probe, host_env)
                                        detail += "; " + check_manifest_differentials(bundle, probe, host_env)
                    except (OSError, ValueError, subprocess.SubprocessError):
                        detail += "; additional image comparison unavailable"
                    # Compare per-call search strategies before inferring an
                    # LPAC resource denial. The 0x900 mode excludes the app
                    # directory and user paths; 0x8 alters only this load.
                    search_args = ("runtime-search-bundle", "python313.dll")
                    host_search = subprocess.run([str(probe), *search_args], env=host_env,
                                                 timeout=10, capture_output=True)
                    if host_search.returncode not in {0, 61, 62}:
                        return detail + "; host search-mode positive control was inconclusive"
                    with LpacWorker(probe, search_args, stage_bundle=True) as worker:
                        search_code = worker.wait(15_000)
                    search_outcomes = {
                        0: "narrow DLL-directory plus System32 search loaded Python inside LPAC",
                        61: "narrow search denied but altered per-call search loaded Python inside LPAC",
                        62: "narrow search failed but altered per-call search loaded Python inside LPAC",
                        63: "narrow and altered per-call searches both returned access denied inside LPAC",
                        64: "narrow search denied and altered per-call search reported a missing module inside LPAC",
                        65: "both per-call searches failed with another redacted combination inside LPAC",
                    }
                    if search_code not in search_outcomes:
                        raise RuntimeError("LPAC search-mode comparison returned an unrecognised category")
                    detail += "; " + search_outcomes[search_code]
                    # GetLastError=5 does not identify the underlying loader
                    # NTSTATUS. Re-run the same exact-bundle load in a separate
                    # LPAC process and return only that numeric status. The
                    # thread-local value may be stale, so never infer an ACL
                    # or capability from it alone.
                    native_args = ("runtime-last-status", "python313.dll")
                    host_native = subprocess.run([str(probe), *native_args], env=host_env,
                                                 timeout=10, capture_output=True)
                    if host_native.returncode != 0:
                        detail += "; thread NTSTATUS host control inconclusive"
                    else:
                        with LpacWorker(probe, native_args, stage_bundle=True) as worker:
                            native_code = worker.wait(15_000)
                        if native_code < 0:
                            detail += f"; thread NTSTATUS after load=0x{native_code & 0xffffffff:08x}"
                        else:
                            detail += "; thread NTSTATUS unavailable or load succeeded on repeat"
                    # The File I/O trace found no denied DLL file. Check two
                    # non-file loader resources without changing any host or
                    # child policy. These results narrow candidates only;
                    # access denial here is not proof of the LoadLibrary cause.
                    for context_mode in ("runtime-current-directory", "runtime-known-dlls"):
                        context_args = (context_mode, "python313.dll")
                        host_context = subprocess.run([str(probe), *context_args], env=host_env,
                                                      cwd=bundle, timeout=10, capture_output=True)
                        with LpacWorker(probe, context_args, stage_bundle=True) as worker:
                            context_code = worker.wait(15_000)
                        detail += "; " + classify_loader_context(context_mode, host_context.returncode,
                                                                  context_code)
                return detail
            raise RuntimeError("LPAC direct-import probe did not return a recognised diagnostic category")
        return detail
    finally:
        probe.unlink(missing_ok=True)
        control.unlink(missing_ok=True)


if __name__ == "__main__":
    selected = os.environ.get("OMNIX_LPAC_ONEDIR")
    if not selected:
        raise SystemExit("OMNIX_LPAC_ONEDIR must name the built onedir backend")
    print("LPAC runtime execute diagnostic: " + check_runtime_execute(Path(selected)))
