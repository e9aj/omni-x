import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import ts from "typescript";
const source = readFileSync(new URL("./browser-page-find.ts", import.meta.url), "utf8");
const js = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const mod = { exports: {} };
new Function("module", "exports", js)(mod, mod.exports);
const { findBrowserPageText: find } = mod.exports;
test("literal matches use editor offsets after newline normalisation", () => {
  assert.deepEqual(find("a\r\n[a] and [A]", "[a]").matches, [{ start: 2, end: 5 }, { start: 10, end: 13 }]);
  assert.deepEqual(find("a+b aab", "a+b").matches, [{ start: 0, end: 3 }]);
});
test("bounds results and rejects oversized input", () => {
  assert.equal(find("x".repeat(1001), "x").limited, true);
  assert.equal(find("x", " ").matches.length, 0);
  assert.throws(() => find("x", "x".repeat(201)));
});
