import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";
const source = readFileSync(new URL("./guardian-assessment-timeline.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { parseAssessmentTimeline } = module.exports;
const page = { assessment_id: "a", updated: 42, provenance: "saved_activity_not_independent_verification",
  events: [{ id: 3, kind: "created", created: 1 }], next_before: null };
assert.deepEqual(parseAssessmentTimeline(page, "a", 42, null), page);
for (const change of [{ updated: 43 }, { next_before: 3 }, { events: [{ ...page.events[0], detail: "private" }] },
  { events: [{ ...page.events[0], kind: "private" }] }, { events: [page.events[0], page.events[0]] }]) {
  assert.throws(() => parseAssessmentTimeline({ ...page, ...change }, "a", 42, null));
}
assert.throws(() => parseAssessmentTimeline(page, "a", 42, 3));
const filtered = { ...page, category: "reviews", events: [{ id: 3, kind: "source_review_completed", created: 1 }] };
assert.deepEqual(parseAssessmentTimeline(filtered, "a", 42, null, "reviews"), filtered);
assert.throws(() => parseAssessmentTimeline(filtered, "a", 42, null, "decisions"));
assert.throws(() => parseAssessmentTimeline({ ...filtered, events: page.events }, "a", 42, null, "reviews"));
assert.throws(() => parseAssessmentTimeline(page, "a", 42, null, "all"));
console.log("Guardian assessment timeline checks passed");
