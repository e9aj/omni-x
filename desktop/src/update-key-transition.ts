import { normaliseUpdateFingerprint, parsePublicKey } from "./secure-update-review";

type LocalFile = Pick<File, "size" | "arrayBuffer">;
export type KeyTransitionInputs = {
  statement: LocalFile; previousKey: LocalFile; nextKey: LocalFile;
  previousSignature: LocalFile; nextSignature: LocalFile;
  previousFingerprint: string; nextFingerprint: string;
};
export type KeyTransition = {
  schema: 1; product: "OMNI-X"; previous_sha256: string; next_sha256: string;
};

const DOMAIN = "OMNI-X-UPDATE-KEY-TRANSITION-V1\0";
const digestHex = (bytes: ArrayBuffer) => Array.from(new Uint8Array(bytes), byte => byte.toString(16).padStart(2, "0")).join("");

async function readExact(file: LocalFile): Promise<ArrayBuffer> {
  const bytes = await file.arrayBuffer();
  if (bytes.byteLength !== file.size) throw new Error("A selected file changed while reading.");
  return bytes;
}

/** Verify possession of both independently pinned keys. This never changes trust settings. */
export async function verifyUpdateKeyTransition(inputs: KeyTransitionInputs, suppliedSubtle?: SubtleCrypto): Promise<KeyTransition> {
  const previous = normaliseUpdateFingerprint(inputs.previousFingerprint);
  const next = normaliseUpdateFingerprint(inputs.nextFingerprint);
  if (previous === next) throw new Error("The previous and next fingerprints must differ.");
  const subtle = suppliedSubtle ?? globalThis.crypto?.subtle;
  if (!subtle) throw new Error("Local cryptographic verification is unavailable.");
  if (inputs.statement.size < 2 || inputs.statement.size > 1024 ||
      [inputs.previousKey, inputs.nextKey].some(key => key.size < 1 || key.size > 1024) ||
      inputs.previousSignature.size !== 64 || inputs.nextSignature.size !== 64) {
    throw new Error("A selected file exceeds the supported size or signature format.");
  }
  const statementBytes = await readExact(inputs.statement);
  const statement: KeyTransition = { schema: 1, product: "OMNI-X", previous_sha256: previous, next_sha256: next };
  const canonical = new TextEncoder().encode(JSON.stringify(statement));
  const supplied = new Uint8Array(statementBytes);
  if (supplied.length !== canonical.length || supplied.some((byte, index) => byte !== canonical[index])) {
    throw new Error("The transition statement does not match the independently supplied fingerprints and canonical format.");
  }
  const domain = new TextEncoder().encode(DOMAIN);
  const signed = new Uint8Array(domain.length + canonical.length);
  signed.set(domain); signed.set(canonical, domain.length);
  for (const [file, signature, fingerprint] of [
    [inputs.previousKey, inputs.previousSignature, previous],
    [inputs.nextKey, inputs.nextSignature, next],
  ] as const) {
    const keyBytes = parsePublicKey(await readExact(file));
    if (digestHex(await subtle.digest("SHA-256", keyBytes)) !== fingerprint) {
      throw new Error("A public key does not match its independently supplied fingerprint.");
    }
    let key: CryptoKey;
    try { key = await subtle.importKey("spki", keyBytes, "Ed25519", false, ["verify"]); }
    catch { throw new Error("Ed25519 verification is unavailable or the public key is invalid."); }
    const signatureBytes = await readExact(signature);
    if (!await subtle.verify("Ed25519", key, signatureBytes, signed)) {
      throw new Error("A transition signature is invalid.");
    }
  }
  return statement;
}
