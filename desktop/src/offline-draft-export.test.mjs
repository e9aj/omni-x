import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";

const source = readFileSync(new URL("./offline-draft-export.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { validOfflineDraft: valid, matchesOfflineDraft: matches } = module.exports;
const text = "  Example α\r\nsecond\tline  ";
assert.equal(valid(text), true);
assert.equal(matches(text, text), true);
assert.equal(matches(text, text.trim()), false);
assert.equal(matches(undefined, text), false);
for (const bad of [null, "", " \n", "bad\0text", "bad\u0085text", "x".repeat(100_001), "😀".repeat(50_001)]) assert.equal(valid(bad), false);
console.log("Offline draft export checks passed");
