# Offline update signing-key transition review

This optional review checks possession of the previous and proposed Ed25519
private keys. It does not change trusted keys, install software, establish
revocation status or authorise a release. Obtain both public-key fingerprints
through independently trusted owner channels.

The statement is UTF-8 JSON without a BOM, whitespace or trailing newline.
Use this exact field order, with lowercase SHA-256 hex fingerprints of the
DER-encoded SubjectPublicKeyInfo public keys.

```json
{"schema":1,"product":"OMNI-X","previous_sha256":"<64 lowercase hex>","next_sha256":"<64 lowercase hex>"}
```

Each key signs the ASCII domain `OMNI-X-UPDATE-KEY-TRANSITION-V1` followed
by one NUL byte and the exact statement bytes. Supply each detached signature
as 64 raw bytes. Public keys must be Ed25519 SPKI PEM. The previous and next
fingerprints must differ.

Review the result alongside the owner's key custody and revocation records.
Even a valid transition cannot establish that either key remains trustworthy.
