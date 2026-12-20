import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import ts from "typescript";

function load(name) {
  const source = readFileSync(new URL(name, import.meta.url), "utf8");
  const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", script)(module, module.exports, (dependency) => {
    if (dependency === "./screen-recovered-merge") return load("./screen-recovered-merge.ts");
    throw new Error("Unexpected dependency");
  });
  return module.exports;
}
const { prepareScreenOcrPreview: prepare, matchesScreenOcrPreview: matches, applyReviewedScreenOcr: apply,
  applySelectedScreenOcr: applySelected } = load("./screen-ocr-preview.ts");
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
const edited = "[REDACTED]\nOld heading\nStable\nOld footer";
const ocr = "private@example.org\nNew heading\nStable\nNew footer";
const proposed = prepare(8, edited, { text: ocr, characters: ocr.length, truncated: false });
// The first block combines the private line and heading, so only the footer can safely be retained here.
const merged = "[REDACTED]\nOld heading\nStable\nNew footer";
assert.equal(applySelected(proposed, 8, edited, { indices: [1], text: merged }), merged);
assert.throws(() => applySelected(proposed, 9, edited, { indices: [1], text: merged }));
assert.throws(() => applySelected(proposed, 8, edited + " changed", { indices: [1], text: merged }));
assert.throws(() => applySelected(proposed, 8, edited, { indices: [1], text: ocr }));
assert.throws(() => applySelected(proposed, 8, edited, { indices: [1, 1], text: merged }));
console.log("Screen OCR preview checks passed");
