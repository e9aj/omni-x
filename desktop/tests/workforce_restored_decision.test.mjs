import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import test from "node:test";
import ts from "typescript";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";

const require = createRequire(import.meta.url);
const cache = new Map();
function load(name) {
  if (cache.has(name)) return cache.get(name);
  const source = readFileSync(new URL(`../src/${name}.ts${name === "WorkforceRestoredDecision" ? "x" : ""}`, import.meta.url), "utf8");
  const js = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS,
    target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX, esModuleInterop: true } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", js)(module, module.exports, path => {
    if (path === "@tauri-apps/api/core") return { invoke: () => { throw Error("Unexpected request"); } };
    return path.startsWith("./") ? load(path.slice(2)) : require(path);
  });
  cache.set(name, module.exports); return module.exports;
}
const { requireRestoredDecision, WorkforceRestoredDecision } = load("WorkforceRestoredDecision");
const applied = "a".repeat(64), restored = "b".repeat(64), id = "c".repeat(36);
const metrics = { settled_tasks: 3, failed_tasks: 0, rating_count: 3, average_user_rating: 4,
  duration_samples: 3, average_duration_seconds: 1, provider_reported_token_samples: 3, average_provider_reported_tokens: 10 };
const snapshot = { proposal_id: id, workforce_id: "d".repeat(36), revision: restored, source_revision: applied,
  snapshot_sha256: "e".repeat(64), last_decision_id: null,
  matched: { status: "matched", matched_per_side: 3, baseline_excluded: 0, candidate_excluded: 0,
    baseline: metrics, candidate: metrics, sample_sha256: "f".repeat(64), review_sha256: "1".repeat(64),
    deltas: { failure_rate: 0, owner_rating: 0, duration_seconds: 0, provider_tokens: 0 } } };
const review = { recorded: false, policy_changed: false, snapshot, history: [], history_truncated: false, older_cursor: null };

test("rollback review rejects changed lineage, policy changes and invalid historical pages", () => {
  assert.equal(requireRestoredDecision(review, id, applied, restored), review);
  assert.throws(() => requireRestoredDecision(review, id, "2".repeat(64), restored));
  assert.throws(() => requireRestoredDecision({ ...review, policy_changed: true }, id, applied, restored));
  assert.throws(() => requireRestoredDecision(review, id, applied, restored, 10));
  assert.throws(() => requireRestoredDecision({ ...review, history: [{ id: 1, created: 1,
    decision: "close_followup", reason: "quality_concern", snapshot }] }, id, applied, restored));
});

test("rollback review is opt-in and explains its limits", () => {
  const html = renderToStaticMarkup(React.createElement(WorkforceRestoredDecision, { proposalId: id, applied, restored }));
  assert.match(html, /Review current rollback evidence/);
  assert.match(html, /do not establish causation/);
  assert.doesNotMatch(html, /Record owner disposition/);
});
