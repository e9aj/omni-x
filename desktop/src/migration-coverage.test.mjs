import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";

const source = readFileSync(new URL("./migration-coverage.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { parseMigrationCoverage, migrationCoverageReport, truncatedMigrationConversation } = module.exports;
const hash = "a".repeat(64);
const reasons = (invalid_row = 0, unsupported_structure = 0, ambiguous_branch = 0, no_visible_text = 0, media_only = 0) =>
  ({ invalid_row, unsupported_structure, ambiguous_branch, no_visible_text, media_only });
const valid = { source_sha256: hash, rows: 201, supported: 2, skipped: 199, truncated: 1,
  pages: [{ offset: 0, rows: 200, supported: 1, truncated: 0, exclusions: reasons(198, 1),
    skipped_rows: [{ index: 1, reason: "unsupported_structure" }, ...Array.from({ length: 198 }, (_, index) => ({ index: index + 2, reason: "invalid_row" }))], truncated_rows: [] },
    { offset: 200, rows: 1, supported: 1, truncated: 1, exclusions: reasons(), skipped_rows: [], truncated_rows: [200] }] };
assert.deepEqual(parseMigrationCoverage(valid, hash), valid);
const mediaOnly = { source_sha256: hash, rows: 1, supported: 0, skipped: 1, truncated: 0,
  pages: [{ offset: 0, rows: 1, supported: 0, truncated: 0, exclusions: reasons(0, 0, 0, 0, 1),
    skipped_rows: [{ index: 0, reason: "media_only" }], truncated_rows: [] }] };
assert.deepEqual(parseMigrationCoverage(mediaOnly, hash), mediaOnly);
assert.deepEqual(JSON.parse(migrationCoverageReport(mediaOnly, "media_only")).rows,
  [{ source_row: 1, reason: "media_only" }]);
assert.deepEqual(parseMigrationCoverage({ source_sha256: hash, rows: 0, supported: 0, skipped: 0, truncated: 0, pages: [] }, hash).pages, []);
for (const invalid of [
  { ...valid, source_sha256: "b".repeat(64) }, { ...valid, skipped: 0 }, { ...valid, truncated: 3 },
  { ...valid, extra: "private" }, { ...valid, pages: [] },
  { ...valid, pages: [valid.pages[0], { ...valid.pages[1], offset: 0 }] },
  { ...valid, pages: [valid.pages[0], { ...valid.pages[1], supported: 0 }] },
  { ...valid, pages: [valid.pages[0], { ...valid.pages[1], title: "private" }] },
  { ...valid, pages: [valid.pages[0], { ...valid.pages[1], exclusions: reasons(1) }] },
  { ...valid, pages: [valid.pages[0], { ...valid.pages[1], exclusions: { ...reasons(), extra: 0 } }] },
  { ...valid, pages: [valid.pages[0], { ...valid.pages[1], exclusions: reasons(-1) }] },
  { ...valid, pages: [{ ...valid.pages[0], skipped_rows: valid.pages[0].skipped_rows.slice(1) }, valid.pages[1]] },
  { ...valid, pages: [{ ...valid.pages[0], skipped_rows: [{ index: 1, reason: "invalid_row" }, ...valid.pages[0].skipped_rows.slice(1)] }, valid.pages[1]] },
  { ...valid, pages: [{ ...valid.pages[0], skipped_rows: [{ index: 2, reason: "unsupported_structure" }, ...valid.pages[0].skipped_rows.slice(1)] }, valid.pages[1]] },
  { ...valid, pages: [{ ...valid.pages[0], skipped_rows: [{ index: 1, reason: "unsupported_structure", title: "private" }, ...valid.pages[0].skipped_rows.slice(1)] }, valid.pages[1]] },
  { ...valid, pages: [valid.pages[0], { ...valid.pages[1], truncated_rows: [] }] },
  { ...valid, pages: [valid.pages[0], { ...valid.pages[1], truncated_rows: [201] }] },
  { ...valid, pages: [{ ...valid.pages[0], truncated: 1, truncated_rows: [1] }, valid.pages[1]] },
]) assert.throws(() => parseMigrationCoverage(invalid, hash));
const report = JSON.parse(migrationCoverageReport(valid, "unsupported_structure"));
assert.deepEqual(report.rows, [{ source_row: 2, reason: "unsupported_structure" }]);
assert.equal(report.source_sha256, hash);
assert.equal(report.reason_filter, "unsupported_structure");
assert.equal(JSON.parse(migrationCoverageReport(valid, "all")).rows.length, 199);
assert.throws(() => migrationCoverageReport(valid, "private"));
assert.throws(() => migrationCoverageReport({ ...valid, pages: [] }, "all"));
const page = { source_sha256: hash, offset: 200, conversations: [{ id: "fixture@200", import_truncated: true }] };
assert.equal(truncatedMigrationConversation(page, hash, 200, 200), "fixture@200");
for (const [raw, source, offset, index] of [
  [page, "b".repeat(64), 200, 200], [page, hash, 0, 0], [page, hash, 200, 201],
  [{ ...page, conversations: [{ id: "fixture@200", import_truncated: false }] }, hash, 200, 200],
  [{ ...page, conversations: [...page.conversations, ...page.conversations] }, hash, 200, 200],
]) assert.throws(() => truncatedMigrationConversation(raw, source, offset, index));
console.log("Migration coverage checks passed");
