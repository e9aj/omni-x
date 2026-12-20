import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";

const source = readFileSync(new URL("./workforce-trial-comparison.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { trialComparisonRows } = module.exports;
const hash = "a".repeat(64);
const trial = "12345678-1234-1234-1234-123456789abc";
const fixture = { proposal_id: "proposal", trial_id: trial, snapshot_sha256: hash, approval_review_sha256: hash,
  comparison_sha256: hash, provenance: "one_controlled_case_owner_ratings_job_elapsed_provider_reported_usage",
  metrics: { baseline: { quality: 3, duration_seconds: 4, reported_tokens: 8 },
    candidate: { quality: 4, duration_seconds: 2, reported_tokens: 14 } },
  candidate_minus_source: { quality: 1, duration_seconds: -2, reported_tokens: 6 } };
assert.deepEqual(trialComparisonRows(fixture, "proposal", trial).map(r => r.delta), ["+1/5", "-2 s", "+6"]);
assert.throws(() => trialComparisonRows(fixture, "other", trial));
assert.throws(() => trialComparisonRows({ ...fixture, candidate_minus_source: { ...fixture.candidate_minus_source, quality: 0 } }, "proposal", trial));
assert.throws(() => trialComparisonRows(fixture, "proposal", trial, "b".repeat(64)));
assert.equal(trialComparisonRows({ ...fixture, applied_revision: hash }, "proposal", trial, hash).length, 3);
const unknown = { ...fixture, metrics: { ...fixture.metrics, candidate: { ...fixture.metrics.candidate, duration_seconds: null } },
  candidate_minus_source: { ...fixture.candidate_minus_source, duration_seconds: null } };
assert.equal(trialComparisonRows(unknown, "proposal", trial)[1].delta, "Unavailable");
const split = { baseline: { input: 5, output: 3 }, candidate: { input: 11, output: 3 } };
assert.equal(trialComparisonRows({ ...fixture, token_breakdown: split }, "proposal", trial).length, 3);
assert.throws(() => trialComparisonRows({ ...fixture, token_breakdown: { ...split, candidate: { input: 12, output: 3 } } }, "proposal", trial));
console.log("Workforce controlled comparison checks passed");
