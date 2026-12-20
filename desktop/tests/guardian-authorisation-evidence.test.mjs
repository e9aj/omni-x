import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import ts from "typescript";

const source = await readFile(new URL("../src/guardian-assessment-timeline.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
const { parseAssessmentTimeline: parse } = await import(`data:text/javascript;base64,${Buffer.from(script).toString("base64")}`);
const page = {
  assessment_id: "assessment", updated: 123, category: "authorisation",
  provenance: "saved_activity_not_independent_verification", next_before: null,
  authorisation_chain: { status: "incomplete", events: 2, current_expiry: 300 },
  events: [{ id: 3, created: 120, kind: "authorization_renewed" }, { id: 2, created: 110, kind: "draft_authorised" }],
  authorisation_evidence: [
    { id: 3, detail: { previous_expiry: 200, expiry: 300, provenance: "owner_attested_unverified" } },
    { id: 2, detail: null },
  ],
};
const read = (value) => parse(value, "assessment", 123, null, "authorisation", true);

test("authorisation evidence is opt-in and bound to exact event IDs", () => {
  assert.deepEqual(read(page), page);
  assert.throws(() => parse(page, "assessment", 123, null, "authorisation"));
  assert.throws(() => read({ ...page, updated: 124 }));
  assert.throws(() => read({ ...page, authorisation_evidence: [] }));
  assert.throws(() => read({ ...page, authorisation_evidence: [...page.authorisation_evidence].reverse() }));
  for (const change of [{ status: "verified" }, { events: 22 }, { current_expiry: Infinity },
    { status: "no_recorded_attestation" }, { extra: "private" }]) {
    assert.throws(() => read({ ...page, authorisation_chain: { ...page.authorisation_chain, ...change } }));
  }
});

test("rejects unverified claims, extra fields and invalid expiry transitions", () => {
  const detail = page.authorisation_evidence[0].detail;
  for (const change of [{ provenance: "verified" }, { expiry: Infinity }, { expiry: true },
    { previous_expiry: 301 }, { note: "private" }]) {
    assert.throws(() => read({ ...page, authorisation_evidence: [
      { id: 3, detail: { ...detail, ...change } }, page.authorisation_evidence[1],
    ] }));
  }
  assert.throws(() => read({ ...page, authorisation_evidence: [
    page.authorisation_evidence[0], { id: 2, detail },
  ] }));
});
