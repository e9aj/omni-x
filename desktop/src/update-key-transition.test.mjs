import assert from "node:assert/strict";
import { createHash, webcrypto } from "node:crypto";
import { readFileSync } from "node:fs";
import test from "node:test";
import ts from "typescript";

function load(name, dependencies = {}) {
  const source = readFileSync(new URL(name, import.meta.url), "utf8");
  const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", script)(module, module.exports, key => {
    if (!(key in dependencies)) throw new Error("Unexpected dependency");
    return dependencies[key];
  });
  return module.exports;
}
const review = load("./secure-update-review.ts");
const { verifyUpdateKeyTransition } = load("./update-key-transition.ts", { "./secure-update-review": review });
const subtle = webcrypto.subtle;
const hash = bytes => createHash("sha256").update(bytes).digest("hex");
const file = bytes => new Blob([bytes]);

async function fixture() {
  const pair = await Promise.all([1, 2].map(() => subtle.generateKey("Ed25519", true, ["sign", "verify"])));
  const keys = await Promise.all(pair.map(async key => {
    const der = Buffer.from(await subtle.exportKey("spki", key.publicKey));
    return { fingerprint: hash(der), file: file("-----BEGIN PUBLIC KEY-----\n" + der.toString("base64") + "\n-----END PUBLIC KEY-----\n") };
  }));
  const statement = { schema: 1, product: "OMNI-X", previous_sha256: keys[0].fingerprint, next_sha256: keys[1].fingerprint };
  const json = JSON.stringify(statement);
  const signed = Buffer.concat([Buffer.from("OMNI-X-UPDATE-KEY-TRANSITION-V1\0"), Buffer.from(json)]);
  const signatures = await Promise.all(pair.map(key => subtle.sign("Ed25519", key.privateKey, signed)));
  return { statement, inputs: { statement: file(json), previousKey: keys[0].file, nextKey: keys[1].file,
    previousSignature: file(signatures[0]), nextSignature: file(signatures[1]),
    previousFingerprint: keys[0].fingerprint, nextFingerprint: keys[1].fingerprint } };
}

test("verifies a canonical transition signed by both pinned keys", async () => {
  const { inputs, statement } = await fixture();
  assert.deepEqual(await verifyUpdateKeyTransition(inputs, subtle), statement);
});

test("rejects swapped keys, altered statements and either invalid signature", async () => {
  const { inputs, statement } = await fixture();
  await assert.rejects(verifyUpdateKeyTransition({ ...inputs, nextFingerprint: inputs.previousFingerprint }, subtle), /differ/);
  await assert.rejects(verifyUpdateKeyTransition({ ...inputs, previousKey: inputs.nextKey }, subtle), /fingerprint/);
  await assert.rejects(verifyUpdateKeyTransition({ ...inputs, statement: file(JSON.stringify(statement) + "\n") }, subtle), /canonical/);
  for (const field of ["previousSignature", "nextSignature"]) {
    await assert.rejects(verifyUpdateKeyTransition({ ...inputs, [field]: file(Buffer.alloc(64)) }, subtle), /signature/);
  }
});

test("rejects oversized or changing input without reading other files", async () => {
  const { inputs } = await fixture();
  let read = false;
  const oversized = { size: 1025, arrayBuffer: async () => { read = true; return new ArrayBuffer(1025); } };
  await assert.rejects(verifyUpdateKeyTransition({ ...inputs, statement: oversized }, subtle), /size/);
  assert.equal(read, false);
  await assert.rejects(verifyUpdateKeyTransition({ ...inputs, statement: { size: 3, arrayBuffer: async () => new ArrayBuffer(2) } }, subtle), /changed/);
});
