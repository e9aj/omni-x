import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import ts from "typescript";

const source = readFileSync(new URL("./studio-matrix-recovery.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { MATRIX_RECOVERY_KEY, matrixDestinationAvailable, readMatrixRecovery, replaceMatrixRecovery, writeMatrixRecovery } = module.exports;
const note = (path, digit = "a") => ({ path, content_sha256: digit.repeat(64) });
function storage() {
  const data = new Map();
  return { getItem: (key) => data.get(key) ?? null, setItem: (key, value) => data.set(key, value), removeItem: (key) => data.delete(key) };
}

test("persists only bounded path and digest, and protects equivalent destinations", () => {
  const store = storage(), first = note("Studio/Review.md");
  writeMatrixRecovery(store, [{ ...first, content: "private" }]);
  assert.deepEqual(readMatrixRecovery(store), [first]);
  assert.doesNotMatch(store.getItem(MATRIX_RECOVERY_KEY), /private/);
  assert.equal(matrixDestinationAvailable("studio\\review.md", [first]), false);
  assert.equal(matrixDestinationAvailable("STUDIO/review.md", [], first.path), false);
  assert.equal(matrixDestinationAvailable("../outside.md", []), false);
  assert.equal(matrixDestinationAvailable("other.md", Array.from({ length: 5 }, (_, i) => note(i + ".md"))), false);
});

test("rejects corrupt, duplicate and stale recovery records without overwriting", () => {
  const store = storage(), first = note("studio/a.md"), other = note("studio/b.md");
  replaceMatrixRecovery(store, [], [first]);
  assert.throws(() => replaceMatrixRecovery(store, [], [other]), /another window/);
  assert.deepEqual(readMatrixRecovery(store), [first]);
  assert.throws(() => writeMatrixRecovery(store, [first, note("STUDIO/a.md")]));
  assert.deepEqual(readMatrixRecovery(store), [first]);
  store.setItem(MATRIX_RECOVERY_KEY, '{"version":1,"notes":[{"path":"../x","content_sha256":"bad"}]}');
  assert.throws(() => readMatrixRecovery(store));
  assert.throws(() => replaceMatrixRecovery(store, [first], []));
});

test("storage failure propagates and a resolved entry can be cleared", () => {
  const store = storage(), first = note("studio/a.md");
  replaceMatrixRecovery(store, [], [first]);
  assert.throws(() => replaceMatrixRecovery({ ...store, removeItem: () => { throw new Error("storage unavailable"); } }, [first], []));
  assert.deepEqual(readMatrixRecovery(store), [first]);
  replaceMatrixRecovery(store, [first], []);
  assert.deepEqual(readMatrixRecovery(store), []);
});
