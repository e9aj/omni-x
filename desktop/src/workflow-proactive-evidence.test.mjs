import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";

const source = readFileSync(new URL("./workflow-proactive-evidence.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { requireWorkflowFailureEvidence: check, sameWorkflowFailureEvidence: same } = module.exports;
const binding = { run_id: "a".repeat(36), workflow_id: "b".repeat(36), revision: "c".repeat(64) };
const evidence = { ...binding, started: 100, finished: 120, planned_steps: 3, dependency_links: 2,
  actions: { agent: 1, external_agent: 0, integration: 0, approval: 1, text: 1 } };
assert.deepEqual(check(evidence, binding), evidence);
assert.equal(same(evidence, structuredClone(evidence)), true);
assert.equal(same(evidence, { ...evidence, finished: 121 }), false);
for (const bad of [null, { ...evidence, run_id: "other" }, { ...evidence, revision: "d".repeat(64) },
  { ...evidence, started: 0 }, { ...evidence, finished: 99 }, { ...evidence, planned_steps: 4 },
  { ...evidence, dependency_links: -1 }, { ...evidence, actions: { ...evidence.actions, agent: -1 } },
  { ...evidence, prompt: "private" }, { ...evidence, actions: { ...evidence.actions, unknown: 0 } }]) {
  assert.throws(() => check(bad, binding));
}
console.log("Workflow failure evidence checks passed");
