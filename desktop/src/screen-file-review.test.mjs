import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";

function load(name, deps = {}) {
  const source = readFileSync(new URL(`./${name}.ts`, import.meta.url), "utf8");
  const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", script)(module, module.exports, key => {
    if (!(key in deps)) throw new Error("Unexpected dependency"); return deps[key];
  });
  return module.exports;
}
const limits = load("screen-image-limits");
const input = load("screen-image-input", { "./screen-image-limits": limits });
const { prepareScreenFile, matchesScreenFileReview } = load("screen-file-review", { "./screen-image-input": input });
const header = new Uint8Array(24);
header.set([137, 80, 78, 71, 13, 10, 26, 10]);
header.set([73, 72, 68, 82], 12);
const view = new DataView(header.buffer);
view.setUint32(16, 20); view.setUint32(20, 10);
const file = new Blob([header], { type: "image/png" });
const png = new Blob(["synthetic encoded pixels"], { type: "image/png" });
let encodes = 0;
const encode = async original => { assert.equal(original, file); encodes++; return { blob: png, width: 20, height: 10 }; };
assert.deepEqual(await prepareScreenFile(file, encode), { blob: png, width: 20, height: 10 });
await assert.rejects(prepareScreenFile(new Blob([], { type: "image/png" }), encode));
await assert.rejects(prepareScreenFile(new Blob([header], { type: "image/jpeg" }), encode));
await assert.rejects(prepareScreenFile(new Blob([new Uint8Array(8_000_001)], { type: "image/png" }), encode));
const oversized = header.slice(); new DataView(oversized.buffer).setUint32(16, 300_000);
await assert.rejects(prepareScreenFile(new Blob([oversized], { type: "image/png" }), encode));
assert.equal(encodes, 1);
await assert.rejects(prepareScreenFile(file, async () => ({ blob: new Blob(["bad"]), width: 20, height: 10 })));
await assert.rejects(prepareScreenFile(file, async () => ({ blob: png, width: 2_000_001, height: 1 })));
const context = { revision: 3, text: "Reviewed text" };
assert.equal(matchesScreenFileReview(context, context), true);
assert.equal(matchesScreenFileReview(context, { ...context, revision: 4 }), false);
assert.equal(matchesScreenFileReview(context, { ...context, text: "Edited" }), false);
assert.equal(matchesScreenFileReview({ ...context, revision: -1 }, { ...context, revision: -1 }), false);
console.log("Local screenshot file review checks passed");
