import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import ts from "typescript";

const source = readFileSync(new URL("./migration-recovery-differences.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { migrationRecoveryDifferences: diff, migrationDifferenceExcerpt: excerpt } = module.exports;
assert.deepEqual(diff("same\n", "same\n"), []);
assert.deepEqual(diff("a\nb\nc", "a\nchanged\nc"), [
  { originalStart: 1, originalEnd: 2, existingStart: 1, existingEnd: 2, coarse: false },
]);
assert.deepEqual(excerpt("a\nb\nc", 1, 2), { text: "b", truncated: false });
assert.equal(excerpt("x".repeat(4001), 0, 1).truncated, true);
assert.throws(() => excerpt("a", 0, 2));
assert.throws(() => diff("x".repeat(500_001), ""));
const large = diff(Array.from({ length: 600 }, (_, i) => "a" + i).join("\n"),
  Array.from({ length: 600 }, (_, i) => "b" + i).join("\n"));
assert.equal(large.length, 1);
assert.equal(large[0].coarse, true);
// Every returned range can reconstruct the exact second version, including
// repeated lines, insertions, deletions and trailing newlines.
let seed = 31;
function fixture() {
  seed = (seed * 1664525 + 1013904223) >>> 0;
  const length = (seed >>> 16) % 15;
  return Array.from({ length }, () => {
    seed = (seed * 1664525 + 1013904223) >>> 0;
    return ["a", "b", "", "c\r"][(seed >>> 16) % 4];
  }).join("\n");
}
for (let i = 0; i < 200; i++) {
  const before = fixture(), after = fixture(), a = before.split("\n"), b = after.split("\n");
  for (const hunk of [...diff(before, after)].reverse()) {
    a.splice(hunk.originalStart, hunk.originalEnd - hunk.originalStart, ...b.slice(hunk.existingStart, hunk.existingEnd));
  }
  assert.deepEqual(a, b);
}
console.log("Migration difference review checks passed");
