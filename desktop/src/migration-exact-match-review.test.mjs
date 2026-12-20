import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";

function load(name, dependencies = {}) {
  const code = readFileSync(new URL(name, import.meta.url), "utf8");
  const script = ts.transpileModule(code, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", script)(module, module.exports, (id) => {
    if (!(id in dependencies)) throw new Error(`Unexpected dependency ${id}`);
    return dependencies[id];
  });
  return module.exports;
}
const saved = load("./migration-saved-note-check.ts");
const { reviewMigrationExactMatch: review } = load("./migration-exact-match-review.ts", { "./migration-saved-note-check": saved });
const source = { conversation_id: "fixture@0", source_sha256: "a".repeat(64), content: "synthetic note" };
const path = "imports/note.md";
let reads = 0;
const read = async () => { reads++; return { path, content: source.content }; };
const inspect = async () => source;
assert.equal(await review(source, path, [path], inspect, read, () => true), source.content);
await assert.rejects(review(source, "other.md", [path], inspect, read, () => true));
await assert.rejects(review(source, path, [path], async () => ({ ...source, source_sha256: "b".repeat(64) }), read, () => true));
assert.equal(reads, 1, "invalid source must not read the note");
await assert.rejects(review(source, path, [path], inspect, async () => ({ path, content: "edited" }), () => true));
let current = true;
await assert.rejects(review(source, path, [path], async () => { current = false; return source; }, read, () => current));
assert.equal(reads, 1, "stale selection must not read the note");
current = true;
await assert.rejects(review(source, path, [path], inspect, async () => { current = false; return { path, content: source.content }; }, () => current));
console.log("migration exact match review checks passed");
