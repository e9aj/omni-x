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
  let source;
  for (const ext of [".tsx", ".ts"]) {
    try { source = readFileSync(new URL(`../src/${name}${ext}`, import.meta.url), "utf8"); break; } catch {}
  }
  if (!source) throw Error("Missing local module");
  const js = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS,
    target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX, esModuleInterop: true } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", js)(module, module.exports,
    path => path.startsWith("./") ? load(path.slice(2)) : require(path));
  cache.set(name, module.exports); return module.exports;
}
const { guardianRiskQueue, verifyGuardianRiskQueueEntry } = load("guardian-risk-queue");
const now = Date.parse("2026-12-20T12:00:00Z") / 1000;
const aid = "a".repeat(36), bid = "b".repeat(36);
const finding = (id, due, severity = "high") => ({ id, assessment_id: aid, title: "Fixture finding",
  severity, state: "accepted", updated: 3, risk_acceptance: due ? { review_due_date: due, rationale: "PRIVATE" } : null });
const assessment = { id: aid, title: "Fixture assessment", state: "active", updated: 4,
  authorization_expires: now + 1000, findings: [
    finding("1".repeat(36), "2026-12-21"), finding("2".repeat(36), "2026-12-20"),
    finding("3".repeat(36), "2026-12-19"), finding("4".repeat(36), null),
  ] };

test("orders due risks across assessments and distinguishes unavailable review authority", () => {
  const closed = { ...assessment, id: bid, state: "closed", findings: [
    { ...finding("5".repeat(36), "2026-12-18"), assessment_id: bid },
  ] };
  const rows = guardianRiskQueue([assessment, closed], now);
  assert.deepEqual(rows.map(row => row.timing), ["missing", "overdue", "overdue", "today", "upcoming"]);
  assert.equal(rows.find(row => row.assessmentId === bid).access, "closed");
  assert.equal(guardianRiskQueue([{ ...assessment, authorization_expires: now }], now)[0].access, "renew_authorisation");
  assert.equal(JSON.stringify(rows).includes("PRIVATE"), false);
});

test("fresh revision, date and authorisation are rechecked before opening", () => {
  const row = guardianRiskQueue([assessment], now)[1];
  assert.equal(verifyGuardianRiskQueueEntry({ assessment }, row, now), true);
  assert.equal(verifyGuardianRiskQueueEntry({ assessment: { ...assessment, updated: 5 } }, row, now), false);
  assert.equal(verifyGuardianRiskQueueEntry({ assessment }, row, now + 1001), false);
  assert.equal(verifyGuardianRiskQueueEntry({ assessment: { ...assessment, findings: [] } }, row, now), false);
  assert.throws(() => guardianRiskQueue([{ ...assessment, findings: [finding("1".repeat(36), "2026-02-30")] }], now));
});

test("queue starts with no actions or writes and explains its scope", () => {
  const View = load("GuardianRiskQueue").default;
  const html = renderToStaticMarkup(React.createElement(View, { assessments: [assessment], selectedId: aid,
    disabled: false, onSelect: () => assert.fail("Unexpected selection"),
    onFocus: () => assert.fail("Unexpected focus"), onRefresh: () => assert.fail("Unexpected refresh") }));
  assert.match(html, /up to 100/);
  assert.match(html, /View saved finding/);
  assert.doesNotMatch(html, /PRIVATE/);
});
