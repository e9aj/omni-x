import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import ts from "typescript";

const source = readFileSync(new URL("./backup-archive-comparison.ts", import.meta.url), "utf8");
const code = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", code)(module, module.exports);
const { parseArchiveComparison: parse } = module.exports;
const result = {
  sha256_a: "a".repeat(64), sha256_b: "b".repeat(64), database_bytes_equal: true,
  counts: { only_a: 1, only_b: 1, different: 1, same: 2 },
  changes: [
    { path: "a.md", state: "only_a", bytes_a: 0, bytes_b: null },
    { path: "b.md", state: "only_b", bytes_a: null, bytes_b: 20 },
    { path: "c.md", state: "different", bytes_a: 2, bytes_b: 3 },
  ], offset: 0, next_offset: null, writes_performed: false,
};
assert.deepEqual(parse(result, 0), result);
for (const changed of [
  { writes_performed: true }, { sha256_a: "invalid" }, { offset: 50 }, { next_offset: 50 },
  { counts: { ...result.counts, only_a: -1 } }, { changes: result.changes.slice(1) },
  { changes: [result.changes[0], result.changes[0], result.changes[2]] },
  { changes: [{ ...result.changes[0], bytes_b: 1 }, ...result.changes.slice(1)] },
]) assert.throws(() => parse({ ...result, ...changed }, 0));
assert.throws(() => parse(result, 0, { sha256_a: "c".repeat(64), sha256_b: result.sha256_b }));
const page = { ...result, counts: { only_a: 51, only_b: 0, different: 0, same: 0 }, offset: 50,
  changes: [result.changes[0]], next_offset: null };
assert.deepEqual(parse(page, 50, result), page);
console.log("Archive comparison receipt checks passed");
