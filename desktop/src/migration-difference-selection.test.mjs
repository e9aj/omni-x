import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import ts from "typescript";
function load(name, deps = {}) {
  const src = readFileSync(new URL(`./${name}.ts`, import.meta.url), "utf8");
  const js = ts.transpileModule(src, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const mod = { exports: {} };
  new Function("module", "exports", "require", js)(mod, mod.exports, name => {
    if (!(name in deps)) throw new Error(`Unexpected dependency ${name}`);
    return deps[name];
  });
  return mod.exports;
}
const differences = load("migration-recovery-differences");
const { prepareMigrationReconciliation: reconcile } = load("migration-difference-selection", { "./migration-recovery-differences": differences });
test("select original ranges without changing other existing lines", () => {
  const original = "first\nold A\nseparator\nold B\nlast\n";
  const existing = "first\nnew A\nseparator\nnew B\nlast\n";
  assert.equal(reconcile(original, existing, [0]), "first\nold A\nseparator\nnew B\nlast\n");
  assert.equal(reconcile(original, existing, [1, 0]), original);
  assert.throws(() => reconcile(original, existing, [0, 0]));
  assert.throws(() => reconcile(original, existing, [99]));
});
test("restores inserted and deleted lines and preserves trailing newline", () => {
  for (const [original, existing] of [["a\nb\nc\n", "a\nc\n"], ["a\nc\n", "a\nb\nc\n"]]) {
    assert.equal(reconcile(original, existing, [0]), original);
  }
});
