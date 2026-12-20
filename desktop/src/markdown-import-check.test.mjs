import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import { webcrypto, createHash } from "node:crypto";
import ts from "typescript";
if (!globalThis.crypto) globalThis.crypto = webcrypto;
function load(name, deps = {}) {
  const source = readFileSync(new URL(`./${name}.ts`, import.meta.url), "utf8");
  const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", script)(module, module.exports, key => {
    if (!(key in deps)) throw new Error("Unexpected dependency"); return deps[key];
  });
  return module.exports;
}
const recovery = load("markdown-migration-recovery");
const destinations = load("migration-destination-preflight");
const { checkMarkdownImport: check } = load("markdown-import-check", {
  "./markdown-migration-recovery": recovery, "./migration-destination-preflight": destinations,
});
const content = "Reviewed note\n";
const fingerprint = { source_sha256: "a".repeat(64), note_sha256: createHash("sha256").update(content).digest("hex"),
  note_bytes: Buffer.byteLength(content), characters: 10 };
const full = { kind: "full" };
const pages = { kind: "pages", first: 1, last: 3, pages: [1, 3] };
const inspect = async (path, sha, scope) => {
  assert.equal(path, "exports/note.md"); assert.equal(sha, fingerprint.source_sha256);
  return scope.kind === "full" ? fingerprint : { ...fingerprint, first_page: 1, last_page: 3, pages: [1, 3], content };
};
const read = async path => ({ path, content });
const run = (scope = full, i = inspect, r = read, current = () => true) =>
  check("exports/note.md", fingerprint, scope, "imports/note.md", i, r, current);
assert.equal(await run(), "exact");
assert.equal(await run(pages), "exact");
assert.equal(await run(full, inspect, async path => ({ path, content: "Changed" })), "different");
assert.equal(await run(full, inspect, async () => { throw new Error("Brain note not found"); }), "missing");
assert.equal(await run(full, inspect, async () => { throw new Error("offline"); }), "unavailable");
assert.equal(await run(full, inspect, async () => ({ path: "other.md", content })), "unavailable");
let reads = 0;
await assert.rejects(run(full, async () => ({ ...fingerprint, source_sha256: "b".repeat(64) }), async () => { reads++; }), /changed/);
await assert.rejects(run(pages, async () => ({ ...fingerprint, first_page: 1, last_page: 3, pages: [1, 3], content: "tampered" }), async () => { reads++; }), /verified/);
assert.equal(reads, 0);
await assert.rejects(run({ kind: "pages", first: 3, last: 1 }), /invalid/);
await assert.rejects(check("../outside.md", fingerprint, full, "imports/note.md", inspect, read), /invalid/);
await assert.rejects(check("exports/note.md", fingerprint, full, "../outside.md", inspect, read));
await assert.rejects(run(full, inspect, read, () => false), /changed/);
console.log("Markdown import verification checks passed");
