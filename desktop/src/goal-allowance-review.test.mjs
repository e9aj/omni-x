import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";
const source = readFileSync(new URL("./goal-allowance-review.ts", import.meta.url), "utf8");
const code = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
const module = { exports: {} };
new Function("module", "exports", code)(module, module.exports);
const { parseGoalAllowanceReview: parse } = module.exports;
const reason = "Additional review is needed for this milestone";
const review = { goal_id: "goal", step_index: 2, step_id: "step", settled_tasks: { total: 3, completed: 1, failed: 2, cancelled: 0 },
  current: { request: { limit_count: 4, used: 4 }, token: { limit_count: 1000, reserved: 900, reported: 800, unreported: 0 } },
  proposed: { request_limit: 6, token_limit: 2000 }, reason, review_sha256: "a".repeat(64) };
assert.deepEqual(parse(review, "goal", 6, 2000, ` ${reason} `), review);
for (const change of [{ goal_id: "other" }, { step_index: -1 }, { step_id: "" }, { reason: "different" },
  { settled_tasks: { ...review.settled_tasks, total: 4 } }, { current: null },
  { current: { ...review.current, token: { ...review.current.token, reserved: 2000 } } },
  { proposed: { request_limit: 5, token_limit: 2000 } }, { review_sha256: "bad" }]) {
  assert.throws(() => parse({ ...review, ...change }, "goal", 6, 2000, reason));
}
assert.throws(() => parse(review, "goal", 6, 2000, "different"));
console.log("Goal allowance review checks passed");
