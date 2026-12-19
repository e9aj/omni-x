import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";

function load(name, dependencies = {}) {
  const source = readFileSync(new URL(`./${name}.ts`, import.meta.url), "utf8");
  const output = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", output)(module, module.exports, (path) => {
    if (!(path in dependencies)) throw new Error(`Unexpected dependency ${path}`);
    return dependencies[path];
  });
  return module.exports;
}
const matrix = load("studio-matrix");
const { readStudioMatrixImport: read, reviewedStudioMatrixImport: review } = load("studio-matrix-import", { "./studio-matrix": matrix });
const source = { title: "Review", options: ["A", "B"], criteria: [{ label: "Cost", weight: 2, scores: [3, 4], note: "Local only" }] };
const text = matrix.renderStudioMatrixMarkdown(source);
const file = (content, name = "matrix.md") => {
  const bytes = new TextEncoder().encode(content);
  return { name, size: bytes.length, arrayBuffer: async () => bytes.buffer };
};
const preview = await read(file(text));
assert.deepEqual(review(preview), source);
assert.throws(() => review({ ...preview, matrix: { ...source, title: "Changed" } }), /changed/);
await assert.rejects(read(file(text, "matrix.exe")), /Choose/);
await assert.rejects(read(file(text + "\n")), /snapshot/);
await assert.rejects(read({ name: "large.md", size: 200001, arrayBuffer: async () => { throw new Error("must not read"); } }), /Choose/);
await assert.rejects(read({ name: "changed.md", size: 2, arrayBuffer: async () => new ArrayBuffer(1) }), /size changed/);
await assert.rejects(read({ name: "invalid.md", size: 1, arrayBuffer: async () => Uint8Array.of(255).buffer }));
console.log("Studio matrix import checks passed");
