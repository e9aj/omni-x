import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import test from "node:test";
import ts from "typescript";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";

const require = createRequire(import.meta.url);
function load(name, dependencies = {}) {
  const extension = name === "workflow-proactive-evidence" ? "ts" : "tsx";
  const source = readFileSync(new URL(`../src/${name}.${extension}`, import.meta.url), "utf8");
  const js = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS,
    target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX, esModuleInterop: true } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", js)(module, module.exports, (path) => {
    if (path === "@tauri-apps/api/core") return { invoke: () => { throw Error("Unexpected request"); } };
    return path in dependencies ? dependencies[path] : require(path);
  });
  return module.exports;
}
const evidence = load("workflow-proactive-evidence");
const workflow = load("WorkflowProactiveAssistance", { "./workflow-proactive-evidence": evidence });
const assistance = load("ProactiveAssistance", { "./WorkflowProactiveAssistance": workflow,
  "./workflow-proactive-evidence": evidence });
const suggestion = { event_id: 5, workflow_id: "a".repeat(36), run_id: "b".repeat(36),
  revision: "c".repeat(64), kind: "workflow_failure", draft: "Review the saved workflow." };

test("workflow suggestions validate revision, identity, ordering and consent", () => {
  const state = { enabled: true, suggestions: [suggestion], next_before: null };
  assert.equal(workflow.validWorkflowState(state), true);
  assert.equal(workflow.validWorkflowState({ ...state, enabled: false }), false);
  assert.equal(workflow.validWorkflowState({ ...state, suggestions: [suggestion, suggestion] }), false);
  assert.equal(workflow.validWorkflowSuggestion({ ...suggestion, revision: "invalid" }), false);
  assert.equal(workflow.sameWorkflowSuggestion(suggestion, { ...suggestion, revision: "d".repeat(64) }), false);
  assert.equal(workflow.sameWorkflowSuggestion(suggestion, { ...suggestion, draft: "Changed" }), false);
});

test("the existing assistance view includes a separate workflow consent panel", () => {
  const html = renderToStaticMarkup(React.createElement(assistance.default, { onOpen: () => {}, onStage: () => false }));
  assert.match(html, /Failed workflow suggestions/);
  assert.match(html, /future failed runs of unchanged saved workflows/);
  assert.match(html, /Nothing reruns automatically/);
});

test("saved workflow evidence must match the selected run and bounded plan counts", () => {
  const { run_id, workflow_id, revision } = suggestion;
  const identity = { run_id, workflow_id, revision };
  const saved = { ...identity, started: 1, finished: 2, planned_steps: 2, dependency_links: 1,
    actions: { agent: 1, external_agent: 0, integration: 0, approval: 0, text: 1 } };
  assert.equal(evidence.requireWorkflowFailureEvidence(saved, identity), saved);
  assert.throws(() => evidence.requireWorkflowFailureEvidence({ ...saved, revision: "d".repeat(64) }, identity));
  assert.throws(() => evidence.requireWorkflowFailureEvidence({ ...saved, planned_steps: 3 }, identity));
  assert.throws(() => evidence.requireWorkflowFailureEvidence({ ...saved, prompt: "unexpected" }, identity));
  assert.equal(evidence.sameWorkflowFailureEvidence(saved, { ...saved, dependency_links: 2 }), false);
});
