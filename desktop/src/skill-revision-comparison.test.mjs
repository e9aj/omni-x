import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";
const source = readFileSync(new URL("./skill-revision-comparison.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { compareSkillRevision: compare } = module.exports;
assert.deepEqual(compare("one\ntwo\nthree", "one\nchanged\nthree\nfour"), [
  { kind: "same", text: "one", oldLine: 1, newLine: 1 },
  { kind: "removed", text: "two", oldLine: 2 },
  { kind: "added", text: "changed", newLine: 2 },
  { kind: "same", text: "three", oldLine: 3, newLine: 3 },
  { kind: "added", text: "four", newLine: 4 },
]);
assert.deepEqual(compare("a\r\nb", "a\nb").map((line) => line.kind), ["same", "same"]);
assert.deepEqual(compare("", ""), []);
assert.deepEqual(compare("a\na", "a").map((line) => line.kind), ["same", "removed"]);
assert.equal(compare(Array(251).fill("x").join("\n"), "x"), null);
assert.throws(() => compare("x".repeat(15001), ""));
assert.throws(() => compare(null, ""));
console.log("skill revision comparison checks passed");
