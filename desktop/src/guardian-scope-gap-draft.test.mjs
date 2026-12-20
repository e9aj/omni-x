import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import ts from "typescript";
function load(name, dependencies = {}) {
  const source = readFileSync(new URL(`./${name}.ts`, import.meta.url), "utf8");
  const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", script)(module, module.exports, id => {
    if (!(id in dependencies)) throw new Error(`Unexpected dependency ${id}`);
    return dependencies[id];
  });
  return module.exports;
}
const scope = load("guardian-scope-coverage");
const { guardianScopeGapDraft: draft, guardianScopeGapKey: key, guardianScopeGapRows: gaps } =
  load("guardian-scope-gap-draft", { "./guardian-scope-coverage": scope });
const assessment = { id: "11111111-1111-1111-1111-111111111111", updated: 12, state: "active",
  authorization_expires: 2000, targets: ["workspace://current", "https://example.test"], methods: ["source_review", "report_import"] };
const row = (target, method, recorded = 0, partial = 0, unverified_imports = 0) => ({ target, method, recorded, partial, unverified_imports });
const coverage = { assessment_id: assessment.id, updated: 12, provenance: "saved_activity_not_complete_or_independently_verified",
  rows: [row("workspace://current", "source_review", 2), row("workspace://current", "report_import", 1, 0, 1),
    row("https://example.test", "source_review", 1, 1), row("https://example.test", "report_import")] };
const selected = key("https://example.test", "report_import");
test("plans only selected missing, partial or unverified rows without free text or execution", () => {
  assert.equal(gaps(coverage).length, 3);
  const result = draft(assessment, coverage, [selected, key("workspace://current", "report_import")], 1000);
  assert.match(result.text, /https:\/\/example\.test · report_import · 0 saved activity/);
  assert.match(result.text, /workspace:\/\/current · report_import · 1 saved activity/);
  assert.ok(!result.text.includes("source_review"));
  assert.match(result.text, /Do not run scanners, contact targets/);
  assert.notEqual(result.revision, draft(assessment, { ...coverage, rows: coverage.rows.map((r, i) => i === 3 ? { ...r, recorded: 1, partial: 1 } : r) }, [selected], 1000).revision);
});
test("rejects stale, unauthorised, malformed, duplicate and fully recorded selections", () => {
  for (const keys of [[], [selected, selected], [key("workspace://current", "source_review")], [key("https://other.test", "report_import")]]) {
    assert.throws(() => draft(assessment, coverage, keys, 1000));
  }
  assert.throws(() => draft(assessment, { ...coverage, updated: 13 }, [selected], 1000));
  assert.throws(() => draft({ ...assessment, authorization_expires: 999 }, coverage, [selected], 1000));
  assert.throws(() => draft({ ...assessment, state: "closed" }, coverage, [selected], 1000));
  assert.throws(() => draft(assessment, { ...coverage, rows: [...coverage.rows.slice(0, 3), coverage.rows[0]] }, [selected], 1000));
  const unsafe = { ...assessment, targets: ["https://user:password@example.test"], methods: ["report_import"] };
  const unsafeCoverage = { ...coverage, rows: [row(unsafe.targets[0], "report_import")] };
  assert.throws(() => draft(unsafe, unsafeCoverage, [key(unsafe.targets[0], "report_import")], 1000));
});
