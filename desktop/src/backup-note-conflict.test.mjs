import { strict as assert } from "node:assert";
import { createHash, webcrypto } from "node:crypto";
import { readFileSync } from "node:fs";
import ts from "typescript";

if (!globalThis.crypto) globalThis.crypto = webcrypto;
const modules = new Map();
function load(name) {
  if (modules.has(name)) return modules.get(name).exports;
  const source = readFileSync(new URL(`./${name}.ts`, import.meta.url), "utf8");
  const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const module = { exports: {} };
  modules.set(name, module);
  new Function("module", "exports", "require", script)(module, module.exports, path => load(path.slice(2)));
  return module.exports;
}
const { compareBackupNoteConflict: compare } = load("backup-note-conflict");
const content = "Café archived";
const note = { path: "old/note.md", bytes: Buffer.byteLength(content), sha256: createHash("sha256").update(content).digest("hex") };
const archive = async () => ({ ...note, content });
const current = async path => ({ path, content: "Current note" });
const result = await compare(note, "new/note.md", archive, current);
assert.equal(result.identical, false);
assert.equal(result.archived.content, content);
assert.equal(result.current.content, "Current note");
assert.equal(result.current.sha256, createHash("sha256").update("Current note").digest("hex"));
assert.equal((await compare(note, "new/note.md", archive, async path => ({ path, content }))).identical, true);
await assert.rejects(compare(note, "../outside.md", () => assert.fail("unexpected archive read"), current), /valid/);
await assert.rejects(compare(note, "new/note.md", async () => ({ ...note, content: "Changed" }),
  () => assert.fail("unexpected current read")), /changed/);
await assert.rejects(compare(note, "new/note.md", archive, async () => ({ path: "other.md", content })), /verified/);
await assert.rejects(compare(note, "new/note.md", archive, async path => ({ path, content: "é".repeat(250001) })), /limit/);
await assert.rejects(compare(note, "new/note.md", archive, async () => { throw new Error("Brain note not found"); }));
console.log("Backup conflict comparison checks passed");
