"""Prepare the pinned CPython source in a disposable hosted experiment checkout."""
from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path
import re
import subprocess
import xml.etree.ElementTree as ET

CPYTHON_COMMIT = "64e080d38154391ff2d2caa1161c298bb7cd8f30"


def without_common_controls_manifest(original: bytes) -> bytes:
    """Remove only the pinned Common Controls dependency from a source manifest."""
    if not 1 <= len(original) <= 65536 or b"<!DOCTYPE" in original.upper() or b"<!ENTITY" in original.upper():
        raise ValueError("invalid Python source manifest")
    ns = "{urn:schemas-microsoft-com:asm.v1}"
    root = ET.fromstring(original)
    dependencies = root.findall(ns + "dependency")
    if root.tag != ns + "assembly" or root.attrib != {"manifestVersion": "1.0"} or len(dependencies) != 1:
        raise ValueError("unexpected Python source manifest")
    dependency = dependencies[0]
    identities = dependency.findall(f"{ns}dependentAssembly/{ns}assemblyIdentity")
    if (dependency.attrib or len(dependency) != 1 or dependency[0].attrib
            or len(list(dependency.iter())) != 3 or len(identities) != 1 or identities[0].attrib != {
            "type": "win32", "name": "Microsoft.Windows.Common-Controls", "version": "6.0.0.0",
            "processorArchitecture": "*", "publicKeyToken": "6595b64144ccf1df", "language": "*"}):
        raise ValueError("unexpected Python Common Controls dependency")
    pattern = (rb"<dependency>\s*<dependentAssembly>\s*<assemblyIdentity type=\"win32\" "
               rb"name=\"Microsoft\.Windows\.Common-Controls\"\s+version=\"6\.0\.0\.0\" "
               rb"processorArchitecture=\"\*\" publicKeyToken=\"6595b64144ccf1df\" language=\"\*\"\s*/>"
               rb"\s*</dependentAssembly>\s*</dependency>")
    updated, count = re.subn(pattern, b"", original)
    if count != 1 or ET.fromstring(updated).find(ns + "dependency") is not None:
        raise ValueError("unexpected Python source manifest encoding")
    return updated


def use_dll_manifest_resource_id_3(original: bytes) -> bytes:
    """Preserve the exact manifest while changing its DLL resource ID."""
    without_core_manifest_resource(original)  # Validate the pinned resource layout.
    updated, count = re.subn(rb'(?m)^2(?= RT_MANIFEST "python\.manifest"\r?$)', b"3", original)
    if count != 1:
        raise ValueError("unexpected Python core manifest resource")
    return updated
def without_core_manifest_resource(original: bytes) -> bytes:
    """Remove exactly the DLL's explicit manifest resource from the pinned RC file."""
    if (b"// Resource script for Python core DLL." not in original
            or b"VS_VERSION_INFO VERSIONINFO" not in original):
        raise ValueError("unexpected Python core resource script")
    updated, count = re.subn(rb'(?m)^2 RT_MANIFEST "python\.manifest"\r?\n', b"", original)
    if count != 1 or b"RT_MANIFEST \"python.manifest\"" in updated:
        raise ValueError("unexpected Python core manifest resource")
    return updated


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, required=True)
    source = parser.parse_args().source.resolve(strict=True)
    if (os.environ.get("GITHUB_ACTIONS") != "true" or
            os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted" or
            os.environ.get("OMNIX_LPAC_CPYTHON_EXPERIMENT") != "1"):
        raise SystemExit("hosted experiment required")
    variants = ("OMNIX_LPAC_MANIFEST_ID3", "OMNIX_LPAC_NO_DLL_MANIFEST", "OMNIX_LPAC_COMMON_CONTROLS_EXPERIMENT")
    if sum(os.environ.get(key) == "1" for key in variants) > 1:
        raise SystemExit("select only one manifest experiment")
    temp = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    if not source.is_relative_to(temp) or source == temp:
        raise SystemExit("source must be inside runner temporary storage")
    def git(*args: str) -> str:
        return subprocess.check_output(["git", "-C", str(source), *args], text=True).strip()
    if git("rev-parse", "HEAD") != CPYTHON_COMMIT:
        raise SystemExit("unexpected CPython source revision")
    if git("status", "--porcelain", "--untracked-files=no"):
        raise SystemExit("CPython tracked source must be clean")
    common_controls = os.environ.get("OMNIX_LPAC_COMMON_CONTROLS_EXPERIMENT") == "1"
    resource = source / "PC" / ("python.manifest" if common_controls else "python_nt.rc")
    original = resource.read_bytes()
    id3 = os.environ.get("OMNIX_LPAC_MANIFEST_ID3") == "1"
    updated = (without_common_controls_manifest(original) if common_controls else
               use_dll_manifest_resource_id_3(original) if id3 else without_core_manifest_resource(original))
    resource.write_bytes(updated)
    if git("diff", "--name-only") != "PC/" + resource.name:
        raise SystemExit("unexpected CPython source changes")
    print("Core resource script SHA-256 original=" + hashlib.sha256(original).hexdigest() +
          " experiment=" + hashlib.sha256(updated).hexdigest())


if __name__ == "__main__":
    main()
