"""Create a diagnostic-only PE copy with its entry point disabled.

The output is never used for product execution or distributed. Comparing it
with a byte-identical renamed control isolates entry-point initialisation.
"""
import struct
from xml.parsers import expat
import xml.etree.ElementTree as ET


def without_entry_point(data: bytes) -> bytes:
    if not 0x100 <= len(data) <= 64 * 1024 * 1024 or data[:2] != b"MZ":
        raise ValueError("invalid bounded PE image")
    pe = struct.unpack_from("<I", data, 0x3C)[0]
    optional = pe + 24
    if (pe < 0x40 or optional + 20 > len(data) or data[pe:pe + 4] != b"PE\0\0"
            or struct.unpack_from("<H", data, pe + 20)[0] < 20
            or struct.unpack_from("<H", data, optional)[0] not in (0x10B, 0x20B)):
        raise ValueError("invalid PE optional header")
    entry = optional + 16
    if not struct.unpack_from("<I", data, entry)[0]:
        raise ValueError("PE image has no entry point")
    result = bytearray(data)
    struct.pack_into("<I", result, entry, 0)
    return bytes(result)


def without_manifest_resource(data: bytes) -> bytes:
    """Remove only RT_MANIFEST from a disposable PE resource index.

    Resource payloads, executable code, imports and the original file remain
    untouched. This diagnostic copy must never be distributed or executed as
    a product runtime.
    """
    if not 0x100 <= len(data) <= 64 * 1024 * 1024 or data[:2] != b"MZ":
        raise ValueError("invalid bounded PE image")

    def read(fmt: str, offset: int) -> int:
        if offset < 0 or offset + struct.calcsize(fmt) > len(data):
            raise ValueError("invalid PE resource structure")
        return struct.unpack_from(fmt, data, offset)[0]

    pe = read("<I", 0x3C)
    if pe < 0x40 or data[pe:pe + 4] != b"PE\0\0":
        raise ValueError("invalid PE signature")
    count, optional_size = read("<H", pe + 6), read("<H", pe + 20)
    optional = pe + 24
    magic = read("<H", optional)
    directory = 112 if magic == 0x20B else 96 if magic == 0x10B else 0
    if not directory or not 1 <= count <= 96 or optional_size < directory + 24:
        raise ValueError("invalid PE optional header")
    if read("<I", optional + directory - 4) < 3:
        raise ValueError("missing PE resource directory")
    rva, size = read("<I", optional + directory + 16), read("<I", optional + directory + 20)
    if not rva or not 24 <= size <= 1024 * 1024:
        raise ValueError("invalid PE resource directory")
    root = None
    for index in range(count):
        section = optional + optional_size + index * 40
        start, raw_size, raw = read("<I", section + 12), read("<I", section + 16), read("<I", section + 20)
        relative = rva - start
        if 0 <= relative and relative + size <= raw_size and raw + relative + size <= len(data):
            root = raw + relative
            break
    if root is None:
        raise ValueError("PE resources outside file sections")
    named, ids = read("<H", root + 12), read("<H", root + 14)
    total = named + ids
    if not 1 <= total <= 128 or 16 + total * 8 > size:
        raise ValueError("invalid PE resource index")
    matches = [i for i in range(named, total) if read("<I", root + 16 + 8 * i) == 24]
    if len(matches) != 1:
        raise ValueError("expected exactly one manifest resource type")
    entry = root + 16 + 8 * matches[0]
    end = root + 16 + 8 * total
    result = bytearray(data)
    result[entry:end - 8] = data[entry + 8:end]
    result[end - 8:end] = bytes(8)
    struct.pack_into("<H", result, root + 14, ids - 1)
    return bytes(result)


def _manifest_payload(data: bytes) -> tuple[int, bytes]:
    """Locate the single bounded UTF-8 PE manifest without loading the image."""
    if not 0x100 <= len(data) <= 64 * 1024 * 1024 or data[:2] != b"MZ":
        raise ValueError("invalid bounded PE image")

    def read(fmt: str, offset: int) -> int:
        if offset < 0 or offset + struct.calcsize(fmt) > len(data):
            raise ValueError("invalid PE manifest structure")
        return struct.unpack_from(fmt, data, offset)[0]

    pe = read("<I", 0x3C)
    if pe < 0x40 or data[pe:pe + 4] != b"PE\0\0":
        raise ValueError("invalid PE signature")
    count, optional_size = read("<H", pe + 6), read("<H", pe + 20)
    optional = pe + 24
    magic = read("<H", optional)
    directory = 112 if magic == 0x20B else 96 if magic == 0x10B else 0
    if (not directory or not 1 <= count <= 96 or optional_size < directory + 24
            or read("<I", optional + directory - 4) < 3):
        raise ValueError("invalid PE optional header")

    def offset_for(rva: int, length: int) -> int:
        matches = []
        for index in range(count):
            section = optional + optional_size + index * 40
            start, raw_size, raw = read("<I", section + 12), read("<I", section + 16), read("<I", section + 20)
            relative = rva - start
            if 0 <= relative and relative + length <= raw_size and raw + relative + length <= len(data):
                matches.append(raw + relative)
        if len(matches) != 1:
            raise ValueError("ambiguous PE resource mapping")
        return matches[0]

    resource_rva, resource_size = read("<I", optional + directory + 16), read("<I", optional + directory + 20)
    if not resource_rva or not 24 <= resource_size <= 1024 * 1024:
        raise ValueError("invalid PE resource directory")
    root = offset_for(resource_rva, resource_size)

    def resource_entries(relative: int) -> list[tuple[int, int]]:
        if relative < 0 or relative + 16 > resource_size:
            raise ValueError("invalid PE resource index")
        entries = read("<H", root + relative + 12) + read("<H", root + relative + 14)
        if entries > 128 or relative + 16 + entries * 8 > resource_size:
            raise ValueError("invalid PE resource index")
        return [(read("<I", root + relative + 16 + i * 8), read("<I", root + relative + 20 + i * 8))
                for i in range(entries)]

    def directory_children(pointer: int) -> list[tuple[int, int]]:
        if not pointer & 0x80000000:
            raise ValueError("invalid PE manifest directory")
        return resource_entries(pointer & 0x7FFFFFFF)

    manifests = [pointer for name, pointer in resource_entries(0) if name == 24]
    if len(manifests) != 1:
        raise ValueError("expected one PE manifest type")
    leaves = [pointer for _, name_pointer in directory_children(manifests[0])
              for _, pointer in directory_children(name_pointer)]
    if len(leaves) != 1 or leaves[0] & 0x80000000 or leaves[0] + 16 > resource_size:
        raise ValueError("expected one PE manifest language")
    entry = root + leaves[0]
    payload_rva, payload_size = read("<I", entry), read("<I", entry + 4)
    if not 1 <= payload_size <= 1024 * 1024:
        raise ValueError("invalid PE manifest size")
    payload_offset = offset_for(payload_rva, payload_size)
    payload = data[payload_offset:payload_offset + payload_size]
    try:
        payload.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("only UTF-8 manifests are supported") from exc
    if b"\x00" in payload:
        raise ValueError("only UTF-8 manifests are supported")
    return payload_offset, payload


def without_common_controls_dependency(data: bytes) -> bytes:
    """Blank one Common Controls dependency in a disposable PE manifest.

    Preserve resource size, all other XML bytes, code and imports. This changes
    the image signature and must only be used for an isolated diagnostic copy.
    Ambiguous resources or unexpected XML formats fail closed.
    """
    payload_offset, payload = _manifest_payload(data)

    parser = expat.ParserCreate(namespace_separator="}")
    ns = "urn:schemas-microsoft-com:asm.v1}"
    stack: list[str] = []
    candidates: list[tuple[int, int]] = []
    dependency_start: int | None = None
    dependency_identities: list[str] = []
    dependency_unexpected = False

    def reject(*_args: object) -> None:
        raise ValueError("DTD and entities are unsupported in diagnostic manifests")

    def start(name: str, attrs: dict[str, str]) -> None:
        nonlocal dependency_start, dependency_identities, dependency_unexpected
        stack.append(name)
        if len(stack) == 2 and stack == [ns + "assembly", ns + "dependency"]:
            dependency_start = parser.CurrentByteIndex
            dependency_identities = []
            dependency_unexpected = False
        elif dependency_start is not None:
            if stack == [ns + "assembly", ns + "dependency", ns + "dependentAssembly"]:
                pass
            elif stack == [ns + "assembly", ns + "dependency", ns + "dependentAssembly", ns + "assemblyIdentity"]:
                dependency_identities.append(attrs.get("name", ""))
            else:
                dependency_unexpected = True

    def end(name: str) -> None:
        nonlocal dependency_start
        if stack == [ns + "assembly", ns + "dependency"] and dependency_start is not None:
            if "microsoft.windows.common-controls" in [item.casefold() for item in dependency_identities]:
                if dependency_unexpected or len(dependency_identities) != 1:
                    raise ValueError("ambiguous Common Controls dependency")
                close = parser.CurrentByteIndex
                close_end = payload.find(b">", close)
                if close_end < 0 or not payload[close:close + 2] == b"</":
                    raise ValueError("invalid dependency closing tag")
                candidates.append((dependency_start, close_end + 1))
            dependency_start = None
        stack.pop()

    parser.StartElementHandler = start
    parser.EndElementHandler = end
    parser.StartDoctypeDeclHandler = reject
    parser.EntityDeclHandler = reject
    parser.ExternalEntityRefHandler = reject
    try:
        parser.Parse(payload, True)
    except expat.ExpatError as exc:
        raise ValueError("invalid PE manifest XML") from exc
    if len(candidates) != 1:
        raise ValueError("expected exactly one Common Controls dependency")
    first, last = candidates[0]
    replacement = bytes(byte if byte in (10, 13) else 32 for byte in payload[first:last])
    result = bytearray(data)
    result[payload_offset + first:payload_offset + last] = replacement
    return bytes(result)


def validated_manifest_bytes(data: bytes) -> tuple[bytes, bytes]:
    """Return original and dependency-removed manifests for fixed hosted controls."""
    stripped = without_common_controls_dependency(data)  # validates XML and rejects DTDs
    return _manifest_payload(data)[1], _manifest_payload(stripped)[1]


def manifest_differential_images(data: bytes) -> dict[str, bytes]:
    """Make bounded diagnostic copies, preserving all non-manifest bytes.

    Start with the same Common Controls removal already tested. Each single
    removal changes one top-level declaration. The minimal copy retains the
    assembly identity or adds a fixed diagnostic identity if none was present.
    """
    base = without_common_controls_dependency(data)
    offset, payload = _manifest_payload(base)
    asm = "{urn:schemas-microsoft-com:asm.v1}"
    asm3 = "{urn:schemas-microsoft-com:asm.v3}"
    compat = "{urn:schemas-microsoft-com:compatibility.v1}"
    settings = "{http://schemas.microsoft.com/SMI/2016/WindowsSettings}"
    try:
        root = ET.fromstring(payload)
    except ET.ParseError as exc:
        raise ValueError("invalid diagnostic manifest") from exc
    expected = {asm3 + "trustInfo": "trust", compat + "compatibility": "compatibility",
                asm3 + "application": "settings"}
    children = list(root)
    identities = [child for child in children if child.tag == asm + "assemblyIdentity"]
    if (root.tag != asm + "assembly" or root.attrib != {"manifestVersion": "1.0"}
            or len(identities) > 1 or any(child.tag not in (*expected, asm + "assemblyIdentity") for child in children)
            or any(sum(child.tag == tag for child in children) != 1 for tag in expected)):
        raise ValueError("unexpected diagnostic manifest declarations")
    trust = next(child for child in children if child.tag == asm3 + "trustInfo")
    if ([node.tag for node in trust.iter()] != [asm3 + tag for tag in (
            "trustInfo", "security", "requestedPrivileges", "requestedExecutionLevel")]
            or list(trust.iter())[-1].attrib != {"level": "asInvoker", "uiAccess": "false"}):
        raise ValueError("unexpected diagnostic trust declaration")
    compatibility = next(child for child in children if child.tag == compat + "compatibility")
    compat_tags = [node.tag for node in compatibility.iter()]
    if (len(compat_tags) < 3 or compat_tags[:2] != [compat + "compatibility", compat + "application"]
            or any(tag != compat + "supportedOS" for tag in compat_tags[2:])):
        raise ValueError("unexpected diagnostic compatibility declaration")
    application = next(child for child in children if child.tag == asm3 + "application")
    nodes = list(application.iter())
    if ([node.tag for node in nodes] != [asm3 + "application", asm3 + "windowsSettings", settings + "longPathAware"]
            or (nodes[-1].text or "").strip().lower() != "true"):
        raise ValueError("unexpected diagnostic Windows settings")

    parser = expat.ParserCreate(namespace_separator="}")
    depth = 0
    starts: dict[str, int] = {}
    spans: dict[str, tuple[int, int]] = {}
    names = {tag[1:]: label for tag, label in expected.items()}

    def start(name, _attrs):
        nonlocal depth
        depth += 1
        if depth == 2 and name in names:
            label = names[name]
            if label in starts:
                raise ValueError("duplicate diagnostic declaration")
            starts[label] = parser.CurrentByteIndex

    def end(name):
        nonlocal depth
        if depth == 2 and name in names:
            label, close = names[name], parser.CurrentByteIndex
            close_end = payload.find(b">", close)
            if label not in starts or payload[close:close + 2] != b"</" or close_end < close:
                raise ValueError("unexpected diagnostic declaration encoding")
            spans[label] = (starts[label], close_end + 1)
        depth -= 1

    def reject(*_args):
        raise ValueError("DTD and entities are unsupported in diagnostic manifests")

    parser.StartElementHandler, parser.EndElementHandler = start, end
    parser.StartDoctypeDeclHandler = parser.EntityDeclHandler = parser.ExternalEntityRefHandler = reject
    try:
        parser.Parse(payload, True)
    except expat.ExpatError as exc:
        raise ValueError("invalid diagnostic manifest XML") from exc
    if set(spans) != {"trust", "compatibility", "settings"}:
        raise ValueError("incomplete diagnostic manifest declarations")

    def variant(remove: tuple[str, ...], minimal: bool = False) -> bytes:
        changed = bytearray(payload)
        for label in remove:
            first, last = spans[label]
            blank = bytes(byte if byte in (10, 13) else 32 for byte in payload[first:last])
            if minimal and not identities and label == "trust":
                identity = (b'<assemblyIdentity xmlns="urn:schemas-microsoft-com:asm.v1" '
                            b'type="win32" name="OmniX.Diagnostic.Python" version="1.0.0.0"/>')
                if len(identity) > len(blank):
                    raise ValueError("diagnostic identity exceeds manifest space")
                blank = identity + blank[len(identity):]
            changed[first:last] = blank
        try:
            ET.fromstring(changed)
        except ET.ParseError as exc:
            raise ValueError("invalid diagnostic manifest variant") from exc
        result = bytearray(base)
        result[offset:offset + len(payload)] = changed
        return bytes(result)

    return {"no-trust": variant(("trust",)), "no-compat": variant(("compatibility",)),
            "no-settings": variant(("settings",)),
            "no-trust-compat": variant(("trust", "compatibility")),
            "no-trust-settings": variant(("trust", "settings")),
            "no-compat-settings": variant(("compatibility", "settings")),
            "minimal": variant(("trust", "compatibility", "settings"), minimal=True)}
