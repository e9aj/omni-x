import assert from "node:assert/strict";
import test from "node:test";
import { createHash, webcrypto } from "node:crypto";
import { readFileSync } from "node:fs";
import ts from "typescript";

globalThis.crypto ??= webcrypto;
const source = readFileSync(new URL("./guardian-local-report-review.ts", import.meta.url), "utf8");
const js = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const mod = { exports: {} };
new Function("module", "exports", js)(mod, mod.exports);
const { reviewLocalReport } = mod.exports;
function fixture(value) {
  const bytes = new TextEncoder().encode(JSON.stringify(value));
  return { file: { size: bytes.length, arrayBuffer: async () => bytes.buffer }, digest: createHash("sha256").update(bytes).digest("hex") };
}

test("Bandit review retains only bounded rule, severity and line metadata", async () => {
  const { file, digest } = fixture({ results: [{ test_id: "B101", issue_severity: "LOW", line_number: 4, code: "private", filename: "private" }] });
  assert.deepEqual(await reviewLocalReport(file, "bandit", digest, 1), [{ rule: "B101", severity: "low", line: 4 }]);
  await assert.rejects(reviewLocalReport(file, "bandit", "0".repeat(64), 1));
  await assert.rejects(reviewLocalReport(file, "bandit", digest, 0));
});

test("SARIF rule indices resolve without exposing messages or locations", async () => {
  const { file, digest } = fixture({ version: "2.1.0", runs: [{ tool: { driver: { rules: [{ id: "test/rule" }] } },
    results: [{ ruleIndex: 0, level: "warning", message: { text: "private" }, locations: [{ private: true }] }] }] });
  assert.deepEqual(await reviewLocalReport(file, "sarif", digest, 1), [{ rule: "test/rule", severity: "medium" }]);
  const invalid = fixture({ version: "2.1.0", runs: [{ results: [{ ruleId: "<script>", level: "error" }] }] });
  await assert.rejects(reviewLocalReport(invalid.file, "sarif", invalid.digest, 1));
});
