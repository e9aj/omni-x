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
const monitorModule = load("workforce-applied-monitor");
const { renderWorkforceMonitorReport: render } = load("workforce-monitor-report", (name) => {
  if (name === "./workforce-applied-monitor") return monitorModule;
  throw new Error("Unexpected dependency");
});
const hash = "a".repeat(64), id = "12345678-1234-1234-1234-123456789abc", at = "2026-12-19T12:00:00.000Z";
const metrics = { settled_tasks: 3, failed_tasks: 1, rating_count: 3, average_user_rating: 4,
  duration_samples: 3, average_duration_seconds: 2, provider_reported_token_samples: 3, average_provider_reported_tokens: 25,
  secret: "private task text" };
const monitor = { status: "observational", revision: hash, source_revision: "b".repeat(64),
  provenance: "exact_applied_definition_matched_observations_no_execution", matched: {
    status: "matched", matched_per_side: 3, baseline_excluded: 1, candidate_excluded: 2,
    baseline: metrics, candidate: metrics, sample_sha256: hash,
    deltas: { failure_rate: 0, owner_rating: 0, duration_seconds: 0, provider_tokens: 0 } } };
const text = render(id, monitor, at), report = JSON.parse(text);
assert.equal(report.format, "omnix-workforce-matched-monitor-v1");
assert.equal(report.source_revision, monitor.source_revision);
assert.equal(report.applied_revision, hash);
assert.equal(report.matched_per_side, 3);
assert.ok(!text.includes("private task text"));
assert.equal(render(id, monitor, at), text);
assert.throws(() => render("../escape", monitor, at));
assert.throws(() => render(id, monitor, "2026-02-31T12:00:00.000Z"));
assert.throws(() => render(id, { ...monitor, source_revision: hash }, at));
assert.throws(() => render(id, { ...monitor, matched: { ...monitor.matched, status: "insufficient" } }, at));
console.log("workforce monitoring report checks passed");
