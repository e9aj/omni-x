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
ASM = "{urn:schemas-microsoft-com:asm.v1}"
ASM3 = "{urn:schemas-microsoft-com:asm.v3}"


def remove_common_controls_dependency(original: bytes) -> bytes:
    """Remove only the named activation-context dependency from the pinned manifest."""
    root = ET.fromstring(original)
    dependencies = root.findall(f"{ASM}dependency")
    if len(dependencies) != 1:
        raise ValueError("unexpected manifest dependency count")
    identity = dependencies[0].find(f"{ASM}dependentAssembly/{ASM}assemblyIdentity")
    expected = {"type": "win32", "name": "Microsoft.Windows.Common-Controls",
                "version": "6.0.0.0", "processorArchitecture": "*",
                "publicKeyToken": "6595b64144ccf1df", "language": "*"}
    if identity is None or identity.attrib != expected:
        raise ValueError("unexpected manifest dependency identity")
    level = root.find(f".//{ASM3}requestedExecutionLevel")
    if level is None or level.attrib != {"level": "asInvoker", "uiAccess": "false"}:
        raise ValueError("manifest execution level changed")
    if not root.findall(".//{urn:schemas-microsoft-com:compatibility.v1}supportedOS"):
        raise ValueError("manifest compatibility declarations missing")
    if root.find(".//{http://schemas.microsoft.com/SMI/2016/WindowsSettings}longPathAware") is None:
        raise ValueError("manifest long-path declaration missing")
    updated, count = re.subn(rb"(?m)^[ \t]*<dependency>[\s\S]*?</dependency>[ \t]*(?:\r?\n|$)", b"", original)
    if count != 1:
        raise ValueError("unexpected manifest dependency formatting")
    root.remove(dependencies[0])
    def normalised(tree: ET.Element) -> bytes:
        for element in tree.iter():
            if element.text is not None and not element.text.strip():
                element.text = None
            if element.tail is not None and not element.tail.strip():
                element.tail = None
        return ET.tostring(tree)
    if normalised(ET.fromstring(updated)) != normalised(root):
        raise ValueError("unexpected manifest changes")
    return updated


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, required=True)
    source = parser.parse_args().source.resolve(strict=True)
    if (os.environ.get("GITHUB_ACTIONS") != "true" or
            os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted" or
            os.environ.get("OMNIX_LPAC_CPYTHON_EXPERIMENT") != "1"):
        raise SystemExit("hosted experiment required")
    temp = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    if not source.is_relative_to(temp) or source == temp:
        raise SystemExit("source must be inside runner temporary storage")
    def git(*args: str) -> str:
        return subprocess.check_output(["git", "-C", str(source), *args], text=True).strip()
    if git("rev-parse", "HEAD") != CPYTHON_COMMIT:
        raise SystemExit("unexpected CPython source revision")
    if git("status", "--porcelain", "--untracked-files=no"):
        raise SystemExit("CPython tracked source must be clean")
    manifest = source / "PC" / "python.manifest"
    original = manifest.read_bytes()
    updated = remove_common_controls_dependency(original)
    manifest.write_bytes(updated)
    print("Manifest SHA-256 original=" + hashlib.sha256(original).hexdigest() +
          " experiment=" + hashlib.sha256(updated).hexdigest())


if __name__ == "__main__":
    main()
