import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import ts from "typescript";

const modules = {};
function load(name) {
  if (modules[name]) return modules[name].exports;
  const source = readFileSync(new URL(`./${name}.ts`, import.meta.url), "utf8");
  const code = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
  const module = { exports: {} };
  modules[name] = module;
  new Function("module", "exports", "require", code)(module, module.exports, path => load(path.replace("./", "")));
  return module.exports;
}
const { trialMonitorAlignment } = load("workforce-trial-monitor-alignment");
const hash = "a".repeat(64), revision = "b".repeat(64), trialId = "12345678-1234-1234-1234-123456789abc";
const trial = { proposal_id: "proposal", trial_id: trialId, applied_revision: revision, snapshot_sha256: hash,
  approval_review_sha256: hash, comparison_sha256: hash,
  provenance: "one_controlled_case_owner_ratings_job_elapsed_provider_reported_usage",
  metrics: { baseline: { quality: 3, duration_seconds: 4, reported_tokens: 8 },
    candidate: { quality: 4, duration_seconds: 2, reported_tokens: 14 } },
  candidate_minus_source: { quality: 1, duration_seconds: -2, reported_tokens: 6 } };
const metrics = { settled_tasks: 3, failed_tasks: 0, rating_count: 3, average_user_rating: 3,
  duration_samples: 3, average_duration_seconds: 4, provider_reported_token_samples: 3, average_provider_reported_tokens: 8 };
const monitor = { status: "observational", revision, source_revision: hash,
  provenance: "exact_applied_definition_matched_observations_no_execution",
  matched: { status: "matched", matched_per_side: 3, baseline_excluded: 0, candidate_excluded: 0,
    baseline: metrics, candidate: { ...metrics, average_user_rating: 2, average_duration_seconds: 2, average_provider_reported_tokens: 7 },
    sample_sha256: hash, review_sha256: hash, deltas: { failure_rate: 0, owner_rating: -1, duration_seconds: -2, provider_tokens: -1 } } };
test("compares directions without treating matching evidence as causal", () => {
  const rows = trialMonitorAlignment(trial, monitor, "proposal", revision);
  assert.deepEqual(rows.map(r => r.relationship), ["different directions", "same direction", "different directions"]);
  assert.deepEqual(rows.map(r => r.observed), ["worsened", "improved", "improved"]);
});
test("rejects wrong revisions and inconsistent measurements; missing samples stay unavailable", () => {
  assert.throws(() => trialMonitorAlignment(trial, monitor, "other", revision));
  assert.throws(() => trialMonitorAlignment(trial, monitor, "proposal", hash));
  assert.throws(() => trialMonitorAlignment(trial, { ...monitor, matched: { ...monitor.matched,
    deltas: { ...monitor.matched.deltas, owner_rating: 2 } } }, "proposal", revision));
  const incomplete = { ...monitor, matched: { ...monitor.matched, candidate: { ...monitor.matched.candidate, rating_count: 2 },
    deltas: { ...monitor.matched.deltas, owner_rating: null } } };
  assert.equal(trialMonitorAlignment(trial, incomplete, "proposal", revision)[0].relationship, "unavailable");
  const insufficient = { ...monitor, matched: { ...monitor.matched, status: "insufficient", matched_per_side: 2,
    baseline: null, candidate: null, sample_sha256: null, deltas: null } };
  assert.equal(trialMonitorAlignment(trial, insufficient, "proposal", revision), null);
});
