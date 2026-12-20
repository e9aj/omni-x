import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";

const source = readFileSync(new URL("./workforce-trial-result-difference.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { compareTrialResultLines: compare } = module.exports;

for (const [a, b] of [
  ["", ""], ["a\nb\n", "a\nc\n"], ["a\nb\na", "b\na\nb"],
  ["a\r\n  b", "a\n b"], ["one", "two"], ["😀\n😀", "😀"],
]) {
  const lines = compare(a, b);
  assert.deepEqual(lines.filter(x => x.sourceLine !== null).map(x => x.text), a.split("\n"));
  assert.deepEqual(lines.filter(x => x.proposedLine !== null).map(x => x.text), b.split("\n"));
  assert.deepEqual(lines.filter(x => x.sourceLine !== null).map(x => x.sourceLine), a.split("\n").map((_, i) => i + 1));
  assert.deepEqual(lines.filter(x => x.proposedLine !== null).map(x => x.proposedLine), b.split("\n").map((_, i) => i + 1));
  assert.deepEqual(compare(a, b), lines);
}
assert.deepEqual(compare("a\nb", "a\nc").map(x => x.kind), ["same", "source", "proposed"]);
assert.equal(compare("x".repeat(4001), "x"), null);
assert.equal(compare("\n".repeat(120), "x"), null);
assert.equal(compare(null, "x"), null);
console.log("Workforce trial result comparison checks passed");
