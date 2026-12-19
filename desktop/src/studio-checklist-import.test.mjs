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
const checklist = load("studio-checklist");
const { readStudioChecklistImport: read, reviewedStudioChecklistImport: reviewed } =
  load("studio-checklist-import", { "./studio-checklist": checklist });
const original = { title: "Review & notes", items: [{ text: "Check [draft]", done: true }] };
const text = checklist.previewStudioChecklist(original.title, original.items).text;
function file(bytes, name = "checklist.md", size = bytes.byteLength) {
  return { name, size, arrayBuffer: async () => bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength) };
}
const bytes = new TextEncoder().encode(text);
const result = await read(file(bytes));
assert.deepEqual(reviewed(result), original);
assert.throws(() => reviewed({ ...result, items: [{ text: "Changed", done: true }] }), /changed/);
await assert.rejects(read(file(bytes, "checklist.txt")), /100 KB/);
await assert.rejects(read(file(bytes, "checklist.md", bytes.length + 1)), /size changed/);
await assert.rejects(read(file(new Uint8Array([0xff]))));
await assert.rejects(read(file(new TextEncoder().encode("\ufeff" + text))), /unchanged/);
await assert.rejects(read(file(bytes, "checklist.md", 100_001)), /100 KB/);
console.log("Studio checklist import checks passed");
