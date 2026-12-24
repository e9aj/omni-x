import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import test from "node:test";
import ts from "typescript";

const require = createRequire(import.meta.url), cache = new Map();
function load(name) {
  if (cache.has(name)) return cache.get(name);
  const source = readFileSync(new URL(`../src/${name}.ts`, import.meta.url), "utf8");
  const js = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", js)(module, module.exports, path => path.startsWith("./") ? load(path.slice(2)) : require(path));
  cache.set(name, module.exports); return module.exports;
}
const { migrationCoverageWorklist, verifyMigrationCoverageWorklist } = load("migration-coverage-worklist");
const source = "a".repeat(64);
const coverage = { source_sha256: source, rows: 3, supported: 2, skipped: 1, truncated: 1, pages: [{
  offset: 0, rows: 3, supported: 2, truncated: 1,
  exclusions: { invalid_row: 1, unsupported_structure: 0, ambiguous_branch: 0, no_visible_text: 0, media_only: 0 },
  skipped_rows: [{ index: 1, reason: "invalid_row" }], truncated_rows: [2],
}] };

test("reopens exact exported worklists and returns only verified truncated positions", () => {
  const exported = migrationCoverageWorklist(coverage, source);
  assert.deepEqual(verifyMigrationCoverageWorklist(exported, coverage, source), { filter: "all", rowCount: 2, truncatedRows: [2] });
  const filtered = migrationCoverageWorklist(coverage, source, "invalid_row");
  assert.deepEqual(verifyMigrationCoverageWorklist(filtered, coverage, source), { filter: "invalid_row", rowCount: 1, truncatedRows: [] });
});

test("rejects changed source, altered rows, extra content and malformed worklists", () => {
  const exported = migrationCoverageWorklist(coverage, source, "truncated");
  for (const mutate of [value => { value.rows[0].source_row = 1; }, value => { value.extra = "private"; },
    value => { value.issue_filter = "constructor"; }, value => { value.source_sha256 = "b".repeat(64); }]) {
    const value = JSON.parse(exported); mutate(value);
    assert.throws(() => verifyMigrationCoverageWorklist(JSON.stringify(value), coverage, source));
  }
  assert.throws(() => verifyMigrationCoverageWorklist("{", coverage, source));
  assert.throws(() => verifyMigrationCoverageWorklist(" ".repeat(1_000_001), coverage, source));
  const changed = structuredClone(coverage); changed.pages[0].truncated_rows = [0];
  assert.throws(() => verifyMigrationCoverageWorklist(exported, changed, source));
});
