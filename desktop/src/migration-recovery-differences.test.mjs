import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import ts from "typescript";

const source = readFileSync(new URL("./migration-recovery-differences.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { migrationRecoveryDifferences: diff, migrationDifferenceExcerpt: excerpt, migrationDifferencePage: page } = module.exports;
assert.deepEqual(diff("same\n", "same\n"), []);
assert.deepEqual(diff("a\nb\nc", "a\nchanged\nc"), [
  { originalStart: 1, originalEnd: 2, existingStart: 1, existingEnd: 2, coarse: false },
]);
assert.deepEqual(excerpt("a\nb\nc", 1, 2), { text: "b", truncated: false });
assert.equal(excerpt("x".repeat(4001), 0, 1).truncated, true);
assert.throws(() => excerpt("a", 0, 2));
assert.throws(() => diff("x".repeat(500_001), ""));
// Long lines and grouped ranges remain fully inspectable without splitting emoji.
const long = "prefix\n" + "x".repeat(3999) + "😀" + "y".repeat(8500) + "\nlast\nsuffix";
const first = page(long, 1, 3, 0);
assert.equal(first.pages, 4);
assert.equal(first.text.length, 3999);
const pieces = Array.from({ length: first.pages }, (_, i) => page(long, 1, 3, i));
assert.equal(pieces.map(p => p.text).join(""), long.split("\n").slice(1, 3).join("\n"));
assert.ok(pieces.every(p => p.text.length <= 4000 && !/^[\uDC00-\uDFFF]|[\uD800-\uDBFF]$/u.test(p.text)));
assert.deepEqual(page("a", 0, 0, 0), { text: "", page: 0, pages: 1, start: 0, end: 0, characters: 0 });
assert.throws(() => page(long, 1, 3, first.pages));
assert.throws(() => page(long, 1, 99, 0));
assert.throws(() => page(long, 1, 3, -1));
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
