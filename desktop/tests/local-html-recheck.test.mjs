import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import ts from "typescript";

function load(name, require = () => { throw Error("Unexpected import"); }) {
  const source = readFileSync(new URL(`../src/${name}.ts`, import.meta.url), "utf8");
  const code = ts.transpileModule(source, { compilerOptions: {
    module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022,
  } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", code)(module, module.exports, require);
  return module.exports;
}
const review = load("local-html-review");
const { compareLocalHtmlSnapshots: compare } = load("local-html-recheck", () => review);
const snapshot = { source_sha256: "a".repeat(64), source_bytes: 10, text: "Reviewed",
  text_limited: false, outline: [], outline_limited: false, forms: [], forms_limited: false };

test("matching reads confirm the exact bounded snapshot", () => {
  assert.deepEqual(compare(snapshot, structuredClone(snapshot)), { status: "unchanged" });
  assert.throws(() => compare(snapshot, { ...snapshot, text: "Different" }));
  assert.throws(() => compare(snapshot, { ...snapshot, source_bytes: 11 }));
});
test("changed files require a new review even if visible text is unchanged", () => {
  const latest = { ...snapshot, source_sha256: "b".repeat(64) };
  assert.deepEqual(compare(snapshot, latest), { status: "changed", latest });
  assert.equal(snapshot.source_sha256, "a".repeat(64));
  assert.throws(() => compare(snapshot, { ...latest, source_sha256: "invalid" }));
  assert.throws(() => compare(snapshot, null));
});
