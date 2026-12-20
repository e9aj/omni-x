import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import ts from "typescript";

function load(name, dependencies = {}) {
  const source = readFileSync(new URL(`./${name}.ts`, import.meta.url), "utf8");
  const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", script)(module, module.exports, key => {
    if (!(key in dependencies)) throw new Error("Unexpected dependency");
    return dependencies[key];
  });
  return module.exports;
}
const checklist = load("studio-checklist");
const imports = load("studio-checklist-import", { "./studio-checklist": checklist });
const { reviewChecklistChanges: review, reviewedChecklistChanges: apply } =
  load("studio-checklist-changes", { "./studio-checklist": checklist, "./studio-checklist-import": imports });
const old = { title: "Release", items: [{ text: "Finish", done: false }, { text: "Review", done: true },
  { text: "Remove", done: true }, { text: "Keep", done: false }] };
const next = { title: "Release", items: [{ text: "Finish", done: true }, { text: "Review", done: false },
  { text: "Add <item>", done: false }, { text: "Keep", done: false }] };
const encode = text => new TextEncoder().encode(text);
const makeFile = text => {
  const bytes = encode(text);
  return { name: "previous.md", size: bytes.length, arrayBuffer: async () => bytes.buffer };
};
const file = makeFile(checklist.previewStudioChecklist(old.title, old.items).text);
const source = await imports.readStudioChecklistImport(file);
const result = review(source, next);
assert.deepEqual(result.changes.map(item => item.kind), ["completed", "reopened", "added", "removed"]);
assert.equal(result.unchanged, 1);
assert.match(result.report, /Added: 1 · Removed: 1 · Completed: 1 · Reopened: 1 · Unchanged: 1/);
assert.match(result.report, /Add &lt;item&gt;/);
assert.equal(await apply(result, file, () => next, () => true), result.report);
await assert.rejects(apply(result, file, () => ({ ...next, title: "Changed" }), () => true), /titles/);
await assert.rejects(apply(result, makeFile(checklist.previewStudioChecklist(old.title, [{ text: "Other", done: false }]).text),
  () => next, () => true), /changed/);
await assert.rejects(apply(result, file, () => next, () => false), /active/);
assert.throws(() => review(source, { ...next, items: [...next.items, next.items[0]] }), /Duplicate/);
assert.throws(() => review(source, { ...next, items: [{ text: "Hidden\u202e", done: false }] }), /Hidden/);
console.log("Studio checklist change review checks passed");
