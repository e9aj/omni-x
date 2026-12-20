import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import ts from "typescript";

function load(name) {
  const source = readFileSync(new URL(name, import.meta.url), "utf8");
  const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", script)(module, module.exports);
  return module.exports;
}
const { prepareScreenOcrPreview: prepare, matchesScreenOcrPreview: matches, applyReviewedScreenOcr: apply } = load("./screen-ocr-preview.ts");
const result = { text: "Synthetic OCR text", characters: 18, truncated: false };
const preview = prepare(3, "Owner transcription", result);
assert.equal(matches(preview, 3, "Owner transcription"), true);
assert.equal(apply(preview, 3, "Owner transcription"), result.text);
assert.equal(prepare(3, "Owner transcription", { ...result, text: "  " }), null);
assert.equal(prepare(3, result.text, result), null);
assert.throws(() => apply(preview, 4, "Owner transcription"));
assert.throws(() => apply(preview, 3, "Changed by owner"));
assert.throws(() => apply(null, 3, "Owner transcription"));
assert.throws(() => prepare(0, "", result));
assert.throws(() => prepare(3, "", { ...result, text: "x".repeat(20_001) }));
console.log("Screen OCR preview checks passed");
