export const MAX_UPDATE_ARTIFACT_BYTES = 128 * 1024 * 1024;
const DOMAIN = "OMNI-X-UPDATE-MANIFEST-V1\0";
const SPKI_PREFIX = [0x30, 0x2a, 0x30, 0x05, 0x06, 0x03, 0x2b, 0x65, 0x70, 0x03, 0x21, 0x00];

export type UpdateManifest = {
  schema: 1;
  product: "OMNI-X";
  platform: "windows-x86_64";
  version: string;
  artifact_name: string;
  artifact_size: number;
  sha256: string;
};

type LocalFile = Pick<File, "name" | "size" | "arrayBuffer">;
export type UpdateReviewInputs = {
  manifest: LocalFile;
  signature: LocalFile;
  publicKey: LocalFile;
  artifact: LocalFile;
  expectedFingerprint: string;
};

export function normaliseUpdateFingerprint(value: string): string {
  const text = value.trim();
  if (/^[a-f0-9]{64}$/i.test(text)) return text.toLowerCase();
  if (/^(?:[a-f0-9]{2}:){31}[a-f0-9]{2}$/i.test(text)) return text.replaceAll(":", "").toLowerCase();
  throw new Error("Enter the independently verified SHA-256 public-key fingerprint.");
}

function hex(bytes: ArrayBuffer): string {
  return Array.from(new Uint8Array(bytes), (byte) => byte.toString(16).padStart(2, "0")).join("");
}

export function parsePublicKey(bytes: ArrayBuffer): Uint8Array<ArrayBuffer> {
  let pem: string;
  try { pem = new TextDecoder("utf-8", { fatal: true }).decode(bytes); }
  catch { throw new Error("The public key must be an Ed25519 SPKI PEM file."); }
  const match = /^-----BEGIN PUBLIC KEY-----\r?\n([A-Za-z0-9+/=\r\n]+)\r?\n-----END PUBLIC KEY-----\r?\n?$/.exec(pem);
  if (!match) throw new Error("The public key must be an Ed25519 SPKI PEM file.");
  const encoded = match[1].replace(/[\r\n]/g, "");
  let der: Uint8Array<ArrayBuffer>;
  try {
    const binary = atob(encoded);
    if (btoa(binary) !== encoded) throw new Error("non-canonical");
    der = Uint8Array.from(binary, (char) => char.charCodeAt(0));
  } catch { throw new Error("The public key must be an Ed25519 SPKI PEM file."); }
  if (der.length !== 44 || !SPKI_PREFIX.every((value, index) => der[index] === value)) {
    throw new Error("The public key must be an Ed25519 SPKI PEM file.");
  }
  return der;
}

/** Require one exact UTF-8 encoding and field order. Duplicate keys and extra fields fail. */
export function parseUpdateManifest(bytes: ArrayBuffer): UpdateManifest {
  if (bytes.byteLength < 2 || bytes.byteLength > 16_384) throw new Error("The update manifest is outside the size limit.");
  let value: unknown;
  let text: string;
  try {
    text = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(bytes);
    value = JSON.parse(text);
  } catch { throw new Error("The update manifest is invalid."); }
  if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error("The update manifest is invalid.");
  const item = value as Record<string, unknown>;
  if (item.schema !== 1 || item.product !== "OMNI-X" || item.platform !== "windows-x86_64" ||
      typeof item.version !== "string" || !/^\d{1,9}\.\d{1,9}\.\d{1,9}(?:-[A-Za-z0-9][A-Za-z0-9.-]{0,63})?$/.test(item.version) ||
      typeof item.artifact_name !== "string" || !/^[A-Za-z0-9][A-Za-z0-9._-]{0,119}\.(?:exe|msi|zip)$/i.test(item.artifact_name) ||
      !Number.isSafeInteger(item.artifact_size) || (item.artifact_size as number) < 1 ||
      (item.artifact_size as number) > MAX_UPDATE_ARTIFACT_BYTES ||
      typeof item.sha256 !== "string" || !/^[a-f0-9]{64}$/.test(item.sha256)) {
    throw new Error("The update manifest is unsupported or outside the limits.");
  }
  const manifest: UpdateManifest = {
    schema: 1, product: "OMNI-X", platform: "windows-x86_64", version: item.version,
    artifact_name: item.artifact_name, artifact_size: item.artifact_size as number, sha256: item.sha256,
  };
  if (text !== JSON.stringify(manifest)) throw new Error("The update manifest must use the documented canonical encoding.");
  return manifest;
}

export async function verifyLocalUpdate(inputs: UpdateReviewInputs, suppliedSubtle?: SubtleCrypto): Promise<UpdateManifest> {
  const expected = normaliseUpdateFingerprint(inputs.expectedFingerprint);
  const subtle = suppliedSubtle ?? globalThis.crypto?.subtle;
  if (!subtle) throw new Error("Local cryptographic verification is unavailable.");
  if (inputs.publicKey.size < 1 || inputs.publicKey.size > 1024 ||
      inputs.manifest.size < 2 || inputs.manifest.size > 16_384 || inputs.signature.size !== 64 ||
      inputs.artifact.size < 1 || inputs.artifact.size > MAX_UPDATE_ARTIFACT_BYTES) {
    throw new Error("A selected file exceeds the supported size or signature format.");
  }
  const publicBytes = await inputs.publicKey.arrayBuffer();
  if (publicBytes.byteLength !== inputs.publicKey.size) throw new Error("A selected file changed while reading.");
  const keyBytes = parsePublicKey(publicBytes);
  const fingerprint = hex(await subtle.digest("SHA-256", keyBytes));
  if (fingerprint !== expected) throw new Error("The public key does not match the independently supplied fingerprint.");
  let key: CryptoKey;
  try { key = await subtle.importKey("spki", keyBytes, "Ed25519", false, ["verify"]); }
  catch { throw new Error("Ed25519 verification is unavailable or the public key is invalid."); }
  const manifestBytes = await inputs.manifest.arrayBuffer();
  const signature = await inputs.signature.arrayBuffer();
  if (manifestBytes.byteLength !== inputs.manifest.size || signature.byteLength !== 64) throw new Error("A selected file changed while reading.");
  const domain = new TextEncoder().encode(DOMAIN);
  const signed = new Uint8Array(domain.length + manifestBytes.byteLength);
  signed.set(domain); signed.set(new Uint8Array(manifestBytes), domain.length);
  if (!await subtle.verify("Ed25519", key, signature, signed)) throw new Error("The manifest signature is invalid.");
  const manifest = parseUpdateManifest(manifestBytes);
  if (manifest.artifact_name !== inputs.artifact.name || manifest.artifact_size !== inputs.artifact.size) {
    throw new Error("The selected artifact name or size does not match the signed manifest.");
  }
  const artifact = await inputs.artifact.arrayBuffer();
  if (artifact.byteLength !== manifest.artifact_size || hex(await subtle.digest("SHA-256", artifact)) !== manifest.sha256) {
    throw new Error("The selected artifact does not match the signed SHA-256 digest.");
  }
  return manifest;
}
