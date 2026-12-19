import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";

const source = readFileSync(new URL("./migration-coverage.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { parseMigrationCoverage } = module.exports;
const hash = "a".repeat(64);
const reasons = (invalid_row = 0, unsupported_structure = 0, ambiguous_branch = 0, no_visible_text = 0) =>
  ({ invalid_row, unsupported_structure, ambiguous_branch, no_visible_text });
const valid = { source_sha256: hash, rows: 201, supported: 2, skipped: 199, truncated: 1,
  pages: [{ offset: 0, rows: 200, supported: 1, truncated: 0, exclusions: reasons(198, 1) },
    { offset: 200, rows: 1, supported: 1, truncated: 1, exclusions: reasons() }] };
assert.deepEqual(parseMigrationCoverage(valid, hash), valid);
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
]) assert.throws(() => parseMigrationCoverage(invalid, hash));
console.log("Migration coverage checks passed");
