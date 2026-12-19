import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";

const source = readFileSync(new URL("./guardian-coverage-comparison.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { compareGuardianCoverage: compare } = module.exports;
const row = (target, method, recorded = 0) => ({ target, method, recorded, partial: 0, unverified_imports: 0 });
const first = { assessment_id: "first", rows: [row("workspace://current", "source_review", 2), row("example.org", "report_import")] };
const second = { assessment_id: "second", rows: [row("workspace://current", "source_review"), row("example.org", "secret_review", 1)] };
const result = compare(first, second);
assert.equal(result.length, 3);
assert.deepEqual(result.find((r) => r.method === "source_review"), {
  target: "workspace://current", method: "source_review", before: first.rows[0], after: second.rows[0],
});
assert.equal(result.find((r) => r.method === "report_import").after, null);
assert.equal(result.find((r) => r.method === "secret_review").before, null);
assert.throws(() => compare(first, first));
assert.throws(() => compare({ ...first, rows: [first.rows[0], first.rows[0]] }, second));
console.log("Guardian coverage comparison checks passed");
