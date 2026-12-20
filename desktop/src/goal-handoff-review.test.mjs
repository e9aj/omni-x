import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";
const source = readFileSync(new URL("./goal-handoff-review.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { goalHandoffRows } = module.exports;
const steps = [{ id: "a", title: "First" }, { id: "b", title: "Next" }];
const sourceRow = { step_id: "a", milestone: 1, relation: "direct", excerpt_chars: 20, observation_chars: 15,
  excerpt_truncated: true, observation_truncated: false };
const review = { goal_id: "goal", step_id: "b", step_index: 1, status: "ready", handoff_chars: 400,
  handoff_sha256: "a".repeat(64), sources: [sourceRow] };
assert.equal(goalHandoffRows(review, "goal", 1, steps)[0].title, "First");
assert.throws(() => goalHandoffRows(review, "other", 1, steps));
assert.throws(() => goalHandoffRows({ ...review, sources: [{ ...sourceRow, step_id: "b" }] }, "goal", 1, steps));
assert.throws(() => goalHandoffRows({ ...review, handoff_chars: 10001 }, "goal", 1, steps));
assert.deepEqual(goalHandoffRows({ ...review, status: "unavailable", sources: [], handoff_chars: null, handoff_sha256: null }, "goal", 1, steps), []);
console.log("Goal handoff preview checks passed");
