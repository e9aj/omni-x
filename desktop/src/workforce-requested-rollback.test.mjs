import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import ts from "typescript";

const source = readFileSync(new URL("./workforce-requested-rollback.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { parseRequestedRollback } = module.exports;

test("only exact current requested rollback bindings are accepted", () => {
  const id = "1".repeat(36), revision = "a".repeat(64);
  const valid = { proposal_id: id, workforce_id: "2".repeat(36), source_revision: "b".repeat(64),
    applied_revision: revision, decision_id: 3, decision_reason: "quality_concern",
    matched_review_sha256: "c".repeat(64), review_sha256: "d".repeat(64) };
  assert.deepEqual(parseRequestedRollback(valid, id, revision), valid);
  for (const bad of [null, [], { ...valid, extra: "private" }, { ...valid, proposal_id: "other" },
    { ...valid, source_revision: revision }, { ...valid, decision_id: 0 }, { ...valid, decision_reason: "unknown" },
    { ...valid, review_sha256: "bad" }]) assert.equal(parseRequestedRollback(bad, id, revision), undefined);
  assert.equal(parseRequestedRollback(valid, id, "e".repeat(64)), undefined);
});
