import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import ts from "typescript";

function load(name, dependencies = {}) {
  const source = readFileSync(new URL(`./${name}.ts`, import.meta.url), "utf8");
  const code = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", code)(module, module.exports, id => {
    if (!(id in dependencies)) throw new Error(`Unexpected import ${id}`);
    return dependencies[id];
  });
  return module.exports;
}
const preview = load("backup-note-preview");
const paths = load("migration-destination-preflight");
const { exportBackupPlan: save, importBackupPlan: reopen } = load("backup-batch-plan-file", {
  "./backup-note-preview": preview, "./migration-destination-preflight": paths,
});
const listing = [
  { path: "notes/one.md", sha256: "a".repeat(64), bytes: 12 },
  { path: "notes/two.md", sha256: "b".repeat(64), bytes: 14 },
];
const items = listing.map((note, index) => ({ note, destination: `recovered/${index}.md` }));
const text = save(items, listing);
assert.deepEqual(reopen(text, listing), items);
assert.deepEqual(reopen(text.replace(/\n/g, "\r\n"), listing), items);
assert.throws(() => reopen(text, listing.slice(0, 1)));
assert.throws(() => reopen(text, [{ ...listing[0], sha256: "c".repeat(64) }, listing[1]]));
assert.throws(() => save([{ ...items[0], destination: "../outside.md" }], listing));
assert.throws(() => save([{ ...items[0], destination: "hidden\u202ename.md" }], listing));
assert.throws(() => reopen(text, [...listing, listing[0]]));
assert.throws(() => save([items[0], { ...items[1], destination: "RECOVERED/0.md" }], listing));
assert.throws(() => save([items[0], items[0]], listing));
assert.throws(() => reopen(text.replace('"format":', '"format": "other",\n  "format":'), listing));
const extra = JSON.parse(text);
extra.items[0].note.content = "private";
assert.throws(() => reopen(JSON.stringify(extra, null, 2), listing));
assert.throws(() => reopen("x".repeat(16_385), listing));
console.log("Backup batch plan round-trip and rejection checks passed");
