import assert from "node:assert/strict";
import { createHash, webcrypto } from "node:crypto";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import ts from "typescript";

const source = readFileSync(new URL("./secure-update-review.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { verifyLocalUpdate, parseUpdateManifest, normaliseUpdateFingerprint, MAX_UPDATE_ARTIFACT_BYTES } = module.exports;
const hash = (bytes) => createHash("sha256").update(bytes).digest("hex");
const file = (name, bytes) => Object.assign(new Blob([bytes]), { name });
const subtle = webcrypto.subtle;

async function fixture() {
  const keys = await subtle.generateKey("Ed25519", true, ["sign", "verify"]);
  const spki = Buffer.from(await subtle.exportKey("spki", keys.publicKey));
  const pem = "-----BEGIN PUBLIC KEY-----\n" + spki.toString("base64") + "\n-----END PUBLIC KEY-----\n";
  const artifact = Buffer.from("synthetic update artifact");
  const manifest = {
    schema: 1, product: "OMNI-X", platform: "windows-x86_64", version: "1.2.3",
    artifact_name: "omnix-1.2.3.exe", artifact_size: artifact.length, sha256: hash(artifact),
  };
  const json = Buffer.from(JSON.stringify(manifest));
  const signed = Buffer.concat([Buffer.from("OMNI-X-UPDATE-MANIFEST-V1\0"), json]);
  const signature = await subtle.sign("Ed25519", keys.privateKey, signed);
  const inputs = {
    manifest: file("manifest.json", json), signature: file("manifest.sig", signature),
    publicKey: file("key.pem", pem), artifact: file(manifest.artifact_name, artifact),
    expectedFingerprint: hash(spki),
  };
  return { inputs, manifest, json, artifact, pem };
}

test("verifies a synthetic signature, pinned key and artifact locally", async () => {
  const { inputs, manifest } = await fixture();
  assert.deepEqual(await verifyLocalUpdate(inputs, subtle), manifest);
  const colon = inputs.expectedFingerprint.match(/../g).join(":").toUpperCase();
  assert.equal(normaliseUpdateFingerprint(colon), inputs.expectedFingerprint);
});

test("rejects wrong keys, signatures, names and changed artifact bytes", async () => {
  const { inputs, artifact } = await fixture();
  await assert.rejects(verifyLocalUpdate({ ...inputs, expectedFingerprint: "0".repeat(64) }, subtle), /fingerprint/);
  await assert.rejects(verifyLocalUpdate({ ...inputs, signature: file("bad.sig", Buffer.alloc(64)) }, subtle), /signature/);
  await assert.rejects(verifyLocalUpdate({ ...inputs, artifact: file("other.exe", artifact) }, subtle), /name or size/);
  await assert.rejects(verifyLocalUpdate({ ...inputs, artifact: file(inputs.artifact.name, Buffer.alloc(artifact.length)) }, subtle), /digest/);
  await assert.rejects(verifyLocalUpdate({ ...inputs, publicKey: file("key.pem", "not a key") }, subtle), /public key/);
});

test("rejects ambiguous encodings and oversized inputs before reading the artifact", async () => {
  const { inputs, json } = await fixture();
  const bytes = (text) => new TextEncoder().encode(text).buffer;
  assert.throws(() => parseUpdateManifest(bytes(json.toString() + "\n")), /canonical/);
  assert.throws(() => parseUpdateManifest(bytes(json.toString().replace('"schema":1', '"schema":0,"schema":1'))), /canonical/);
  let read = false;
  const artifact = { name: "large.exe", size: MAX_UPDATE_ARTIFACT_BYTES + 1, arrayBuffer: async () => { read = true; return new ArrayBuffer(0); } };
  await assert.rejects(verifyLocalUpdate({ ...inputs, artifact }, subtle), /size/);
  assert.equal(read, false);
});
