import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";

function load(name, dependencies = {}) {
  const source = readFileSync(new URL(`./${name}.ts`, import.meta.url), "utf8");
  const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", script)(module, module.exports, (path) => {
    if (!(path in dependencies)) throw new Error("Unexpected dependency");
    return dependencies[path];
  });
  return module.exports;
}

const checklist = load("studio-checklist"), brain = load("studio-brain-note");
const { previewStudioChecklistBrain: preview, reopenReviewedStudioChecklist: reopen } =
  load("studio-checklist-brain", { "./studio-checklist": checklist, "./studio-brain-note": brain });
const original = { title: "Review [local]", items: [{ text: "Check <draft>", done: true }, { text: "Next item", done: false }] };
const text = checklist.previewStudioChecklist(original.title, original.items).text;
const path = "studio/checklist.md";
let reads = 0;
const read = async (selected) => { reads++; assert.equal(selected, path); return { path, content: text }; };
const snapshot = await preview(path, read);
assert.deepEqual(await reopen(snapshot, path, read), original);
assert.equal(reads, 2);
await assert.rejects(reopen(snapshot, path, async () => ({
  path, content: checklist.previewStudioChecklist("Changed", original.items).text,
})), /changed/);
await assert.rejects(reopen({ ...snapshot, title: "Tampered" }, path, read), /changed/);
await assert.rejects(reopen(snapshot, "studio/other.md", read), /changed/);
await assert.rejects(preview(path, async () => ({ path: "other.md", content: text })), /verified/);
await assert.rejects(preview(path, async () => ({ path, content: text + "\n" })), /unchanged/);
await assert.rejects(preview(path, async () => ({ path, content: "x".repeat(100_001) })), /verified/);
let current = true;
await assert.rejects(preview(path, async () => { current = false; return { path, content: text }; }, () => current), /changed/);
for (const invalid of ["../outside.md", "/outside.md", "C:/outside.md", "studio\\note.md", "studio/CON.md", "attachments/a.md", "note.txt"]) {
  const before = reads;
  await assert.rejects(preview(invalid, read), /valid relative/);
  assert.equal(reads, before);
}
console.log("Studio checklist Brain review checks passed");
