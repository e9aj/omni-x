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
const coverage = load("migration-coverage");
const { migrationCoverageWorklist } = load("migration-coverage-worklist", { "./migration-coverage": coverage });
test("worklist includes skipped and truncated rows in source order with no text", () => {
  const source = "a".repeat(64);
  const exclusions = { invalid_row: 1, unsupported_structure: 0, ambiguous_branch: 0, no_visible_text: 0, media_only: 0 };
  const input = { source_sha256: source, rows: 3, supported: 2, skipped: 1, truncated: 1,
    pages: [{ offset: 0, rows: 3, supported: 2, truncated: 1, exclusions,
      skipped_rows: [{ index: 1, reason: "invalid_row" }], truncated_rows: [0] }] };
  const report = JSON.parse(migrationCoverageWorklist(input, source));
  assert.deepEqual(report.rows, [{ source_row: 1, issue: "truncated" }, { source_row: 2, issue: "invalid_row" }]);
  assert.equal(report.issue_filter, "all");
  const filtered = JSON.parse(migrationCoverageWorklist(input, source, "invalid_row"));
  assert.equal(filtered.issue_filter, "invalid_row");
  assert.deepEqual(filtered.rows, [{ source_row: 2, issue: "invalid_row" }]);
  assert.deepEqual(JSON.parse(migrationCoverageWorklist(input, source, "truncated")).rows, [{ source_row: 1, issue: "truncated" }]);
  assert.throws(() => migrationCoverageWorklist(input, source, "unknown"));
  assert.throws(() => migrationCoverageWorklist(input, "b".repeat(64)));
  assert.throws(() => migrationCoverageWorklist({ ...input, pages: [{ ...input.pages[0], title: "private" }] }, source));
});
