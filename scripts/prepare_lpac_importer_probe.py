"""Prepare an instrumented copy of pinned PyInstaller for hosted diagnostics only."""
from __future__ import annotations

import ast
import hashlib
import importlib.metadata
import importlib.util
import os
from pathlib import Path
import shutil
import stat
import textwrap

try:
    from .cleanup_lpac_cpython_experiment import _checked
except ImportError:
    from cleanup_lpac_cpython_experiment import _checked

PIN = "6.22.3"
SOURCE_SHA256 = "33e786adc20d247cc5acf02eaa021f8629f30b8d3d5bf8a1e651088cca132eef"
MARKERS = frozenset(("import_os", "import_io", "import_frozen", "import_thread", "import_archive",
                     "finder_lookup", "loader_execute", "loader_code", "entrypoint_code", "install",
                     "top_path", "top_state", "top_condition", "top_definition",
                     "class_finder", "class_loader", "class_resource", "class_entrypoint"))
_IMPORTS = {"os": "import_os", "io": "import_io", "_frozen_importlib": "import_frozen",
            "_thread": "import_thread", "pyimod01_archive": "import_archive"}
_METHODS = {("PyiFrozenFinder", "find_spec"): "finder_lookup",
            ("PyiFrozenLoader", "exec_module"): "loader_execute",
            ("PyiFrozenLoader", "get_code"): "loader_code",
            ("PyiFrozenEntryPointLoader", "get_code"): "entrypoint_code",
            ("", "install"): "install"}

# This code runs before the normal Python application imports. It deliberately
# uses only sys and built-ins, and emits a fixed vocabulary without paths.
_PROBE_HELPERS = '''
def _omnix_probe_mark(label):
    try:
        if sys.stderr is not None:
            sys.stderr.write("OMNIX_LPAC_IMPORTER_PROBE:" + label + "\\n")
            sys.stderr.flush()
    except Exception:
        pass

def _omnix_probe_error(error):
    try:
        names = ("_socket", "_ctypes", "_ssl", "_hashlib", "_struct", "zlib", "_sqlite3", "_cffi_backend", "_winapi", "select",
                 "os", "io", "ntpath", "stat", "importlib", "pathlib", "collections", "encodings", "types",
                 "enum", "typing", "warnings", "functools", "zipimport", "tokenize", "pyimod01_archive")
        name = getattr(error, "name", None)
        message = str(error).lower()
        target = next((item for item in names if name == item or ("while importing " + item + ":") in message), "unavailable")
        reason = ("dll_load" if "dll load failed" in message else
                  "missing_module" if isinstance(error, ModuleNotFoundError) else
                  "missing_symbol" if "cannot import name" in message else "unclassified")
        if sys.stderr is not None:
            sys.stderr.write("OMNIX_LPAC_IMPORTER_ERROR:" + target + ":" + reason + "\\n")
            # CPython often exposes only formatted text. Report a number only
            # when the exception or its explicit error-code format supplies it.
            code = getattr(error, "winerror", None)
            allowed = (2, 3, 5, 32, 80, 126, 127, 193, 577, 1114, 14000, 14001)
            if type(code) is not int or code not in allowed:
                prefix = "dll load failed with error code "
                digits = message[len(prefix):].split(" ", 1)[0] if message.startswith(prefix) else ""
                code = int(digits) if digits.isascii() and digits.isdigit() and len(digits) <= 5 else None
            if code in allowed:
                sys.stderr.write("OMNIX_LPAC_IMPORTER_WINERROR:" + target + ":" + str(code) + "\\n")
            sys.stderr.flush()
    except Exception:
        pass

def _omnix_probe_wrap(label):
    def decorate(function):
        def wrapped(*args, **kwargs):
            try:
                return function(*args, **kwargs)
            except ImportError as error:
                _omnix_probe_error(error)
                _omnix_probe_mark(label)
                raise
        return wrapped
    return decorate

'''


def _instrument_top_level(source: str) -> str:
    """Attribute import failures in executable module-level statements."""
    lines = source.splitlines(keepends=True)
    edits = []
    classes = {"PyiFrozenFinder": "class_finder", "PyiFrozenLoader": "class_loader",
               "PyiFrozenResourceReader": "class_resource", "PyiFrozenEntryPointLoader": "class_entrypoint"}
    for node in ast.parse(source).body:
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            segment = "".join(lines[node.lineno - 1:node.end_lineno])
            label = "top_path" if "_TOP_LEVEL_DIRECTORY" in segment else "top_state"
        elif isinstance(node, ast.If):
            label = "top_condition"
        elif isinstance(node, ast.ClassDef):
            label = classes.get(node.name)
            if label is None:
                raise ValueError("unexpected pinned importer class")
        elif isinstance(node, ast.FunctionDef) and not node.name.startswith("_omnix_probe_"):
            label = "top_definition"
        else:
            continue
        first = min([node.lineno] + [d.lineno for d in getattr(node, "decorator_list", [])]) - 1
        body = "".join(lines[first:node.end_lineno])
        replacement = ("try:\n" + textwrap.indent(body, "    ") +
                       "\nexcept ImportError as _omnix_top_error:\n"
                       "    _omnix_probe_error(_omnix_top_error)\n"
                       f'    _omnix_probe_mark("{label}")\n    raise\n')
        edits.append((first, node.end_lineno, replacement))
    for first, last, replacement in reversed(edits):
        lines[first:last] = [replacement]
    result = "".join(lines)
    ast.parse(result)
    return result


def instrument_source(source: str) -> str:
    """Insert fixed markers around only the pinned importer's relevant operations."""
    tree = ast.parse(source)
    lines = source.splitlines(keepends=True)
    edits: list[tuple[int, int, str]] = []
    imports, methods = set(), set()
    for node in tree.body:
        if isinstance(node, ast.Import) and len(node.names) == 1:
            name = node.names[0].name
            if name == "sys":
                helper = _PROBE_HELPERS
                edits.append((node.end_lineno, node.end_lineno, helper))
            if name in _IMPORTS:
                imports.add(name)
                original = "".join(lines[node.lineno - 1:node.end_lineno])
                replacement = (f'try:\n    {original}except ImportError as _omnix_import_error:\n'
                               f'    _omnix_probe_error(_omnix_import_error)\n'
                               f'    _omnix_probe_mark("{_IMPORTS[name]}")\n    raise\n')
                edits.append((node.lineno - 1, node.end_lineno, replacement))
        candidates = [(node.name, child) for child in node.body if isinstance(child, ast.FunctionDef)] if isinstance(node, ast.ClassDef) else [("", node)]
        for owner, function in candidates:
            if not isinstance(function, ast.FunctionDef) or (owner, function.name) not in _METHODS:
                continue
            key = (owner, function.name)
            methods.add(key)
            indent = " " * function.col_offset
            edits.append((function.lineno - 1, function.lineno - 1, f'{indent}@_omnix_probe_wrap("{_METHODS[key]}")\n'))
    if imports != set(_IMPORTS) or methods != set(_METHODS) or not any("def _omnix_probe_mark" in item[2] for item in edits):
        raise ValueError("pinned importer structure mismatch")
    for first, last, replacement in sorted(edits, reverse=True):
        lines[first:last] = [replacement]
    result = "".join(lines)
    return _instrument_top_level(result)


def prepare_package(destination: Path) -> None:
    """Copy the installed pinned tool into a new disposable directory before editing."""
    if importlib.metadata.version("pyinstaller") != PIN:
        raise ValueError("pinned PyInstaller required")
    spec = importlib.util.find_spec("PyInstaller")
    if not spec or not spec.origin:
        raise ValueError("pinned PyInstaller unavailable")
    package = Path(spec.origin).parent
    if destination.exists() or package.resolve(strict=True) != package:
        raise ValueError("invalid diagnostic package destination")
    source = package / "loader" / "pyimod02_importers.py"
    _checked(source)
    raw = source.read_bytes()
    if len(raw) > 64_000 or hashlib.sha256(raw.replace(b"\r\n", b"\n")).hexdigest() != SOURCE_SHA256:
        raise ValueError("pinned importer checksum mismatch")
    # Validate the whole tool tree before copying. Cached bytecode is excluded
    # so the diagnostic build cannot silently use an uninstrumented importer.
    total, count = 0, 0
    for directory, dirs, files in os.walk(package, followlinks=False):
        if len(Path(directory).relative_to(package).parts) > 16:
            raise ValueError("tool package exceeds bounds")
        for name in dirs + files:
            info = _checked(Path(directory) / name)
            count += 1
            total += info.st_size if stat.S_ISREG(info.st_mode) else 0
            if count > 10_000 or total > 300_000_000:
                raise ValueError("tool package exceeds bounds")
    destination.mkdir()
    shutil.copytree(package, destination / "PyInstaller", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    target = destination / "PyInstaller" / "loader" / "pyimod02_importers.py"
    if target.read_bytes() != raw:
        raise ValueError("diagnostic copy changed")
    target.write_text(instrument_source(raw.decode("utf-8-sig")), encoding="utf-8", newline="\n")
    if source.read_bytes() != raw:
        raise ValueError("original tool package changed")
