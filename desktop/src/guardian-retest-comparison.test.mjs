import { strict as assert } from "node:assert";
import { buildSync } from "esbuild";
import { fileURLToPath } from "node:url";

const code = buildSync({ entryPoints: [fileURLToPath(new URL("./guardian-retest-comparison.ts", import.meta.url))],
  bundle: true, platform: "node", format: "cjs", write: false }).outputFiles[0].text;
const module = { exports: {} };
new Function("module", "exports", code)(module, module.exports);
const { compareRetests, retestChoices } = module.exports;
const identity = { assessmentId: "a", findingId: "f", updated: 50 };
const first = { id: 2, kind: "finding_retest_recorded", created: 20, outcome: "fail" };
const second = { id: 4, kind: "finding_retest_recorded", created: 40, outcome: "pass" };
const saved = (event, plan = 10) => ({
  assessment_id: "a", finding_id: "f", updated: 50, event_id: event.id, created: event.created,
  provenance: "owner_attested_unverified", outcome: event.outcome, expected_plan_updated: plan,
  method: "local fixture", reference: "case 1", observation: "Owner observation",
});
assert.deepEqual(retestChoices([second, { id: 3, kind: "finding_recorded" }, first]), [second, first]);
const comparison = compareRetests(saved(first), saved(second, 30), identity, first, second);
assert.equal(comparison.samePlan, false);
assert.equal(comparison.sameMethod, true);
assert.equal(comparison.sameReference, true);
assert.throws(() => compareRetests(saved(second), saved(first), identity, second, first));
for (const change of [{ finding_id: "other" }, { updated: 51 }, { event_id: 5 }, { created: 39 },
  { outcome: "fail" }, { expected_plan_updated: 41 }, { provenance: "verified" }]) {
  assert.throws(() => compareRetests(saved(first), { ...saved(second), ...change }, identity, first, second));
}
console.log("Guardian retest comparison checks passed");
