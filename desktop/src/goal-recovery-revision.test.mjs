import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";

const source = readFileSync(new URL("./goal-recovery-revision.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { goalRecoveryRevision: draft } = module.exports;
const expected = { goalId: "goal", stepId: "step", jobId: "job", index: 1, criterion: "Produce the report", replanCount: 0 };
const proposal = { goal_id: "goal", step_id: "step", job_id: "job", step_index: 1, attempts: 1,
  failure_category: "deadline", proposal_sha256: "a".repeat(64) };
assert.match(draft(proposal, expected), /^Produce the report\nRecovery check: Verify the first unresolved check/);
for (const category of ["cancelled", "duplicate_criterion", "deadline", "interrupted_restart", "not_recorded_started", "execution_failed"]) {
  assert.match(draft({ ...proposal, failure_category: category }, expected), /Recovery check:/);
}
for (const changes of [{ job_id: "other" }, { step_index: 2 }, { attempts: 3 }, { proposal_sha256: "bad" }, { failure_category: "unknown" }]) {
  assert.throws(() => draft({ ...proposal, ...changes }, expected));
}
for (const changes of [{ replanCount: 3 }, { criterion: "" }, { criterion: "x".repeat(500) }, { criterion: "password=secret" }]) {
  assert.throws(() => draft(proposal, { ...expected, ...changes }));
}
const first = draft(proposal, expected);
assert.throws(() => draft(proposal, { ...expected, criterion: first }));
console.log("Goal recovery revision checks passed");
