import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";
const source = readFileSync(new URL("./guardian-scope-coverage.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { parseGuardianScopeCoverage: parse, filterGuardianCoverage: filter } = module.exports;
const assessment = { id: "fixture", updated: 42, targets: ["workspace://current"], methods: ["source_review", "secret_review"] };
const data = { assessment_id: "fixture", updated: 42, provenance: "saved_activity_not_complete_or_independently_verified",
  rows: assessment.methods.map((method) => ({ target: assessment.targets[0], method, recorded: 0, partial: 0, unverified_imports: 0 })) };
assert.deepEqual(parse(data, assessment), data);
const rows = [data.rows[0], { ...data.rows[1], recorded: 2, partial: 1, unverified_imports: 1 }];
assert.deepEqual(filter(rows, "missing", ""), [rows[0]]);
assert.deepEqual(filter(rows, "partial", " SECRET review "), [rows[1]]);
assert.deepEqual(filter(rows, "imports", "workspace://current"), [rows[1]]);
assert.deepEqual(filter(rows, "all", "absent"), []);
assert.equal(rows.length, 2);
const reason = { target: rows[1].target, method: rows[1].method, reason: "skipped_files", records: 1 };
const withReason = { ...data, rows, partial_reasons: [reason] };
assert.deepEqual(parse(withReason, assessment), withReason);
for (const partial_reasons of [[reason, reason], [{ ...reason, reason: "private" }],
  [{ ...reason, records: 2 }], [{ ...reason, target: "outside" }]]) {
  assert.throws(() => parse({ ...withReason, partial_reasons }, assessment));
}
for (const changed of [
  { updated: 43 }, { assessment_id: "other" }, { provenance: "verified" },
  { rows: [data.rows[0], data.rows[0]] },
  { rows: [{ ...data.rows[0], target: "https://outside.example" }, data.rows[1]] },
  { rows: [{ ...data.rows[0], partial: 1 }, data.rows[1]] },
]) assert.throws(() => parse({ ...data, ...changed }, assessment));
console.log("Guardian scope coverage checks passed");
