# Offline update verification

Settings → Diagnostics can verify a user-selected Windows artifact entirely in
the desktop window. It does not fetch, install, execute, save or approve the
artifact. No update signing key or release trust root is bundled.

## Trust and limits

Obtain the Ed25519 public-key SHA-256 fingerprint from the release owner through
an independently trusted channel. The fingerprint is the lowercase hex SHA-256
of the DER SubjectPublicKeyInfo bytes, not the PEM text. Enter that fingerprint
and select the public PEM, canonical manifest, raw detached signature and
artifact. A key and fingerprint obtained together from an untrusted download
cannot establish publisher identity.

Verification uses Web Crypto in the local WebView and fails closed when
Ed25519 is unavailable. The manifest is limited to 16 KiB, PEM to 1 KiB,
signature to exactly 64 bytes and artifact to 128 MiB. The artifact is read
into memory for SHA-256. Files and fingerprints are not persisted by this
review. A successful check establishes agreement with the supplied key and
pinned fingerprint only. It does not establish publisher identity, release
freshness, revocation status, Windows Authenticode status, safety or permission
to install. Replayed older signed manifests remain verifiable. The owner must
separately establish current release policy and Windows signing provenance.

## Manifest format

Use UTF-8 JSON with no BOM, whitespace or trailing newline. Fields must appear
in this order, with no extra or duplicate fields. The following is an
illustrative shape; replace the size and digest with the actual values.

```json
{"schema":1,"product":"OMNI-X","platform":"windows-x86_64","version":"1.2.3","artifact_name":"omnix-1.2.3.exe","artifact_size":123,"sha256":"0000000000000000000000000000000000000000000000000000000000000000"}
```

The artifact name must be a simple ASCII name ending in .exe, .msi or .zip and
must match the selected file name exactly. Sign the ASCII bytes
`OMNI-X-UPDATE-MANIFEST-V1`, followed by one NUL byte, followed by the exact
manifest bytes. The detached signature is the raw 64-byte Ed25519 signature.
Supply the public key as PEM-encoded Ed25519 SubjectPublicKeyInfo. Signing keys
must remain under the release owner's separate key-management controls.
This format does not provide an installer or a release process.

The desktop review also compares the signed version with the installed
application version using SemVer precedence. Unsupported versions are shown as
incomparable. A higher version does not prove the release is current, trusted
or unrevoked. The review never installs an artifact.
