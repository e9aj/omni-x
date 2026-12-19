import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";

const source = readFileSync(new URL("./screen-redaction.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { previewAllScreenTextRedactions, screenTextRedactionPreviewMatches } = module.exports;

const text = "Private λ appears here. Private λ appears again. private λ is a different exact value.";
const sourceUrl = "blob:synthetic-review";
const preview = previewAllScreenTextRedactions(text, 0, "Private λ".length, sourceUrl, 7);
assert.equal(preview.matches, 2);
assert.equal(preview.redactedText, "[REDACTED] appears here. [REDACTED] appears again. private λ is a different exact value.");
assert.equal(screenTextRedactionPreviewMatches(preview, text, sourceUrl, 7), true);
assert.equal(screenTextRedactionPreviewMatches(preview, text + " changed", sourceUrl, 7), false);
assert.equal(screenTextRedactionPreviewMatches(preview, text, "blob:replacement", 7), false);
assert.equal(screenTextRedactionPreviewMatches(preview, text, sourceUrl, 8), false);
assert.throws(() => previewAllScreenTextRedactions("a a", 0, 1, sourceUrl, 7), /2–1,000/);
assert.throws(() => previewAllScreenTextRedactions("ab ".repeat(101), 0, 2, sourceUrl, 7), /More than 100/);
assert.throws(() => previewAllScreenTextRedactions("😀 visible", 1, 3, sourceUrl, 7), /whole characters/);
assert.equal(text.includes("Private λ"), true); // preview did not mutate the source review
console.log("screen exact-match redaction checks passed");
