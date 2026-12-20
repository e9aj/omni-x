import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import ts from "typescript";

const source = readFileSync(new URL("./workforce-monitor-history.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { requireMonitorHistoryCursor: check } = module.exports;

test("history pages require descending exclusive IDs and an exact cursor", () => {
  const rows = Array.from({ length: 20 }, (_, i) => ({ id: 40 - i }));
  check(rows, true, 21);
  check([{ id: 20 }, { id: 3 }], false, null, 21);
  for (const args of [[rows, true, 22], [rows, false, 21], [rows, true, 21, 40],
    [[{ id: 4 }, { id: 4 }], false, null], [[], false, null, 5], [[], true, null],
    [[{ id: 1 }], false, null, 0]]) assert.throws(() => check(...args));
});
