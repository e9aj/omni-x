import { strict as assert } from "node:assert";
import { buildSync } from "esbuild";
import { fileURLToPath } from "node:url";

const code = buildSync({ entryPoints: [fileURLToPath(new URL("./guardian-retest-followup.ts", import.meta.url))],
  bundle: true, platform: "node", format: "cjs", write: false }).outputFiles[0].text;
const module = { exports: {} };
new Function("module", "exports", code)(module, module.exports);
const { guardianRetestFollowup: draft } = module.exports;
const assessmentId = "11111111-1111-1111-1111-111111111111";
const findingId = "22222222-2222-2222-2222-222222222222";
const finding = { id: findingId, assessment_id: assessmentId, target: "workspace://current", severity: "high", updated: 50 };
const assessment = { id: assessmentId, state: "active", updated: 60, authorization_expires: 100,
  targets: [finding.target], findings: [finding] };
const observation = { assessment_id: assessmentId, finding_id: findingId, updated: 50, event_id: 2,
  outcome: "fail", method: "private method", reference: "private reference", observation: "private observation" };
const comparison = { baseline: observation, current: { ...observation, event_id: 4, outcome: "pass" },
  samePlan: false, sameMethod: true, sameReference: true };
const result = draft(assessment, findingId, comparison, 90);
assert.ok(result.text.includes("Baseline event 2: fail. Later event 4: pass."));
assert.ok(!result.text.includes("private") && !result.text.includes("workspace://"));
assert.notEqual(result.revision, draft(assessment, findingId, { ...comparison,
  current: { ...comparison.current, observation: "changed" } }, 90).revision);
assert.throws(() => draft(assessment, findingId, comparison, 100));
assert.throws(() => draft({ ...assessment, state: "closed" }, findingId, comparison, 90));
assert.throws(() => draft({ ...assessment, targets: [] }, findingId, comparison, 90));
assert.throws(() => draft({ ...assessment, findings: [finding, finding] }, findingId, comparison, 90));
for (const change of [{ finding_id: assessmentId }, { updated: 49 }, { event_id: 1 }, { outcome: "verified" }]) {
  assert.throws(() => draft(assessment, findingId, { ...comparison, current: { ...comparison.current, ...change } }, 90));
}
console.log("Guardian retest follow-up checks passed");
