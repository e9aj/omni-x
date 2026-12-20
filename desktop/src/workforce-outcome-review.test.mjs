import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";

const source = readFileSync(new URL("./workforce-outcome-review.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const monitorSource = readFileSync(new URL("./workforce-applied-monitor.ts", import.meta.url), "utf8");
const monitorScript = ts.transpileModule(monitorSource, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const monitorModule = { exports: {} };
new Function("module", "exports", monitorScript)(monitorModule, monitorModule.exports);
const module = { exports: {} };
new Function("module", "exports", "require", script)(module, module.exports, (name) => {
  if (name === "./workforce-applied-monitor") return monitorModule.exports;
  throw new Error("Unexpected test dependency.");
});
const { requireWorkforceOutcomeReview: requireReview } = module.exports;
const id = "a".repeat(36), hash = "b".repeat(64);
const metrics = { settled_tasks: 3, failed_tasks: 1, rating_count: 3, average_user_rating: 4,
  duration_samples: 3, average_duration_seconds: 2, provider_reported_token_samples: 3, average_provider_reported_tokens: 25 };
const candidate = { status: "observational", candidate_revision: hash, baseline: metrics,
  candidate: { ...metrics, sample_sha256: hash, sample_truncated: false },
  matched: { status: "matched", matched_per_side: 3, baseline_excluded: 0, candidate_excluded: 0,
    baseline: metrics, candidate: metrics, sample_sha256: hash, review_sha256: hash,
    deltas: { failure_rate: 0, owner_rating: 0, duration_seconds: 0, provider_tokens: 0 } },
  deltas: { failure_rate: 0, owner_rating: 0, duration_seconds: 0, provider_tokens: null },
  token_route_comparable: false, provenance: "historical_equivalent_definition_except_revision_token_no_execution" };
const review = { proposal_id: id, baseline: null, follow_up: null, baseline_expected_sha256: null, applied_revision: null,
  provenance: "bounded_local_outcome_metadata_no_task_content_or_execution", candidate_comparison: candidate, applied_monitor: null, restored_monitor: null };
assert.equal(requireReview(review, null, id).candidate_comparison.status, "observational");
assert.throws(() => requireReview({ ...review, candidate_comparison: { ...candidate, token_route_comparable: false,
  deltas: { ...candidate.deltas, provider_tokens: -5 } } }, null, id));
assert.throws(() => requireReview({ ...review, candidate_comparison: { ...candidate,
  candidate: { ...candidate.candidate, settled_tasks: 101 } } }, null, id));
assert.throws(() => requireReview({ ...review, candidate_comparison: { ...candidate, candidate_revision: "unverified" } }, null, id));
assert.throws(() => requireReview({ ...review, candidate_comparison: { ...candidate, status: "no_historical_candidate" } }, null, id));
assert.throws(() => requireReview({ ...review, candidate_comparison: { ...candidate,
  matched: { ...candidate.matched, matched_per_side: 2 } } }, null, id));
assert.throws(() => requireReview({ ...review, candidate_comparison: { ...candidate,
  matched: { ...candidate.matched, review_sha256: null } } }, null, id));
const appliedMonitor = { status: "observational", revision: hash, source_revision: "c".repeat(64),
  provenance: "exact_applied_definition_matched_observations_no_execution", matched: candidate.matched };
assert.equal(requireReview({ ...review, applied_revision: hash, applied_monitor: appliedMonitor }, hash, id).applied_monitor.revision, hash);
assert.throws(() => requireReview({ ...review, applied_revision: hash, applied_monitor: null }, hash, id));
assert.throws(() => requireReview({ ...review, applied_revision: hash, applied_monitor: { ...appliedMonitor, revision: "a".repeat(64) } }, hash, id));
assert.throws(() => requireReview({ ...review, applied_revision: hash, applied_monitor: { ...appliedMonitor,
  matched: { ...candidate.matched, matched_per_side: 2 } } }, hash, id));
const restoredMonitor = { status: "observational", applied_revision: hash, restored_revision: "d".repeat(64),
  provenance: "exact_recorded_rollback_matched_observations_no_execution", matched: candidate.matched };
assert.equal(requireReview({ ...review, applied_revision: hash, applied_monitor: appliedMonitor,
  restored_monitor: restoredMonitor }, hash, id).restored_monitor.restored_revision, "d".repeat(64));
assert.throws(() => requireReview({ ...review, applied_revision: hash, applied_monitor: appliedMonitor,
  restored_monitor: { ...restoredMonitor, restored_revision: hash } }, hash, id));
assert.throws(() => requireReview({ ...review, applied_revision: hash, applied_monitor: appliedMonitor,
  restored_monitor: { ...restoredMonitor, matched: { ...candidate.matched, candidate_excluded: 101 } } }, hash, id));
console.log("workforce historical comparison checks passed");
