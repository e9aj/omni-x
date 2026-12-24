import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";

const source = readFileSync(new URL("./writing-style.ts", import.meta.url), "utf8");
const code = ts.transpileModule(source, { compilerOptions: {
  module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022,
} }).outputText;
const module = { exports: {} };
new Function("module", "exports", code)(module, module.exports);
const { normaliseWritingStyleProfile: normalise } = module.exports;
const profile = { version: 1, sentenceLength: "short", formatting: "bullets", voice: "neutral", contractions: "some" };
assert.deepEqual(normalise(profile), profile);
for (const key of ["sentenceLength", "formatting", "voice", "contractions"]) {
  assert.equal(normalise({ ...profile, [key]: [profile[key]] }), undefined);
}
assert.equal(normalise({ ...profile, version: true }), undefined);
assert.equal(normalise({ ...profile, extra: "ignored" }), undefined);
