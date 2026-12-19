import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";

const load = (name, require = () => { throw new Error("Unexpected dependency"); }) => {
  const source = readFileSync(new URL(`./${name}.ts`, import.meta.url), "utf8");
  const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", script)(module, module.exports, require);
  return module.exports;
};
const monitor = load("workforce-applied-monitor");
const { compareMonitorSnapshots: compare } = load("workforce-monitor-drift", (name) => {
  if (name === "./workforce-applied-monitor") return monitor;
  throw new Error("Unexpected dependency");
});
const id = "12345678-1234-1234-1234-123456789abc", hash = "a".repeat(64), revision = "b".repeat(64);
const metrics = { settled_tasks: 3, failed_tasks: 1, rating_count: 3, average_user_rating: 4,
  duration_samples: 3, average_duration_seconds: 2, provider_reported_token_samples: 3, average_provider_reported_tokens: 25 };
const snapshot = { proposal_id: id, workforce_id: id, revision, source_revision: hash, snapshot_sha256: hash,
  last_decision_id: null, matched: { status: "matched", matched_per_side: 3, baseline_excluded: 0, candidate_excluded: 0,
    baseline: metrics, candidate: metrics, sample_sha256: hash, review_sha256: hash,
    deltas: { failure_rate: 0, owner_rating: 0, duration_seconds: 0, provider_tokens: 0 } } };
assert.deepEqual(compare(snapshot, snapshot, id, revision), { evidenceChanged: false, sampleChanged: false, changes: [] });
const corrected = { ...snapshot, matched: { ...snapshot.matched, review_sha256: "c".repeat(64) } };
assert.deepEqual(compare(snapshot, corrected, id, revision), { evidenceChanged: true, sampleChanged: false, changes: [] });
const changed = { ...corrected, matched: { ...corrected.matched, sample_sha256: "d".repeat(64),
  candidate: { ...metrics, failed_tasks: 2, average_user_rating: null } } };
assert.deepEqual(compare(snapshot, changed, id, revision), { evidenceChanged: true, sampleChanged: true, changes: [
  { measure: "candidate.failed_tasks", before: 1, after: 2 }, { measure: "candidate.average_user_rating", before: 4, after: null },
] });
for (const invalid of [{ ...snapshot, proposal_id: "other" }, { ...snapshot, revision: hash },
  { ...snapshot, workforce_id: "x".repeat(36) }, { ...snapshot, source_revision: "e".repeat(64) },
  { ...snapshot, matched: { ...snapshot.matched, review_sha256: null } },
  { ...snapshot, matched: { ...snapshot.matched, candidate: { ...metrics, failed_tasks: -1 } } }]) {
  assert.throws(() => compare(snapshot, invalid, id, revision));
}
console.log("workforce monitoring drift checks passed");
