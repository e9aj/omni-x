import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import { createHash, webcrypto } from "node:crypto";
import ts from "typescript";
if (!globalThis.crypto) globalThis.crypto = webcrypto;
const source = readFileSync(new URL("./backup-note-preview.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { verifyBackupNotePreviews: verify } = module.exports;
function note(path, content) {
  return { path, content, bytes: Buffer.byteLength(content), sha256: createHash("sha256").update(content).digest("hex") };
}
const a = note("a.md", "Café"), b = note("b.md", "");
const selected = [a, b].map(({ path, sha256, bytes }) => ({ path, sha256, bytes }));
assert.deepEqual(await verify(selected, { notes: [a, b] }), [a, b]);
await assert.rejects(verify(selected, { notes: [b, a] }), /changed/);
await assert.rejects(verify(selected, { notes: [a, { ...b, content: "x" }] }), /size/);
await assert.rejects(verify(selected, { notes: [{ ...a, content: "Cafè" }, b] }), /content/);
await assert.rejects(verify([selected[0], selected[0]], { notes: [a, a] }), /selection/);
await assert.rejects(verify(selected, { notes: [a] }), /previews/);
console.log("Backup note preview checks passed");
