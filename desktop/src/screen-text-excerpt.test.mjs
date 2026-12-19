import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";

const source = readFileSync(new URL("./screen-text-excerpt.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { screenExcerptLines, previewScreenTextExcerpt, screenTextExcerptMatches } = module.exports;

const original = "  Public λ  \nprivate synthetic value\n\nFinal 😀";
const preview = previewScreenTextExcerpt(original, [3, 0]);
assert.equal(preview.text, "  Public λ  \nFinal 😀");
assert.deepEqual(preview.indices, [0, 3]);
assert.equal(screenTextExcerptMatches(preview, original, [0, 3]), true);
assert.equal(screenTextExcerptMatches(preview, original.replace("Public", "Changed"), [0, 3]), false);
assert.equal(screenTextExcerptMatches(preview, original, [0, 1]), false);
assert.equal(screenTextExcerptMatches({ ...preview, text: "tampered" }, original, [0, 3]), false);
assert.throws(() => previewScreenTextExcerpt(original, [2]));
assert.throws(() => previewScreenTextExcerpt(original, [0, 0]));
assert.throws(() => previewScreenTextExcerpt(original, [-1]));
assert.throws(() => previewScreenTextExcerpt(original, [4]));
assert.throws(() => screenExcerptLines("x\n".repeat(200)));
assert.throws(() => screenExcerptLines("x".repeat(20_001)));
assert.equal(original.includes("private synthetic value"), true);
console.log("screen text excerpt checks passed");
