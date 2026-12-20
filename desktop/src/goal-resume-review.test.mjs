import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";
const source = readFileSync(new URL("./goal-resume-review.ts", import.meta.url), "utf8");
const code = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
const module = { exports: {} };
new Function("module", "exports", code)(module, module.exports);
const { parseGoalResumeReview } = module.exports;
const review = { goal_id: "goal", step_index: 1, step_id: "step", operation: "resume", request_limit: 4, requests_used: 1,
  token_limit: 1000, tokens_reserved: 100, tokens_reported: 90, tokens_unreported: 0, runtime_mode: "FREE",
  tool_policy: "deny", provider: "local", model: "test", paid_use_enabled: false,
  dispatch_expires_at: null, dispatch_window_seconds: null,
  handoff_sha256: "a".repeat(64), review_sha256: "b".repeat(64) };
assert.deepEqual(parseGoalResumeReview(review, "goal", 1, "step"), review);
for (const changes of [{ goal_id: "other" }, { step_id: "other" }, { step_index: 2 }, { requests_used: 4 },
  { tokens_reserved: 1000 }, { tokens_unreported: -1 }, { runtime_mode: "unknown" }, { tool_policy: "unknown" },
  { model: "" }, { review_sha256: "invalid" }, { paid_use_enabled: null }, { dispatch_expires_at: -1 },
  { operation: "start" }, { dispatch_window_seconds: 1 }]) {
  assert.throws(() => parseGoalResumeReview({ ...review, ...changes }, "goal", 1, "step"));
}
assert.deepEqual(parseGoalResumeReview({ ...review, operation: "start", dispatch_window_seconds: 60 }, "goal", 1, "step", true),
  { ...review, operation: "start", dispatch_window_seconds: 60 });
console.log("Goal resume review checks passed");
