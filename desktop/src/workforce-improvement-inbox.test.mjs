import assert from "node:assert/strict";
import test from "node:test";

import { parseImprovementInboxPage } from "./workforce-improvement-inbox.ts";

const id = (digit) => `${digit.repeat(8)}-${digit.repeat(4)}-${digit.repeat(4)}-${digit.repeat(4)}-${digit.repeat(12)}`;
const proposal = (digit, created) => ({
  id: id(digit), workforce_id: id("a"), agent_id: id("b"), source_revision: "c".repeat(64),
  agent_role: "Reviewer", signal: "repeated_failures", proposed_instruction: "Review exact work",
  evidence_sha256: "d".repeat(64), evidence_current: true, state: "approved", created, updated: created,
  evidence: { settled_tasks: 3, failed_tasks: 2, failed_rate: 0.6667,
    average_user_rating: null, rating_count: 0, comparison_note: "Observational baseline" },
});
const page = { proposals: [proposal("9", 2), proposal("8", 1)], older_cursor: null,
  page_limit: 20, disclosure: "Saved aggregate outcomes only" };

test("inbox parser accepts a bounded, ordered owner review page", () => {
  assert.equal(parseImprovementInboxPage(page).proposals.length, 2);
  assert.equal(parseImprovementInboxPage({ ...page, proposals: [proposal("8", 1)] },
    { id: id("9"), created: 2 }).proposals[0].id, id("8"));
});

test("inbox parser rejects duplicate, reordered and false cursor pages", () => {
  assert.throws(() => parseImprovementInboxPage({ ...page, proposals: [proposal("8", 1), proposal("9", 2)] }));
  assert.throws(() => parseImprovementInboxPage({ ...page, proposals: [proposal("9", 2), proposal("9", 2)] }));
  assert.throws(() => parseImprovementInboxPage({ ...page, older_cursor: id("8") }));
  assert.throws(() => parseImprovementInboxPage({ ...page, proposals: [proposal("9", 2)] },
    { id: id("9"), created: 2 }));
});

test("inbox parser rejects unverified evidence and unsafe card fields", () => {
  assert.throws(() => parseImprovementInboxPage({ ...page, proposals: [{ ...proposal("9", 2), evidence_current: "yes" }] }));
  assert.throws(() => parseImprovementInboxPage({ ...page, proposals: [{ ...proposal("9", 2), state: "applied" }] }));
  assert.throws(() => parseImprovementInboxPage({ ...page, proposals: [{ ...proposal("9", 2), evidence: { ...proposal("9", 2).evidence, failed_tasks: 4 } }] }));
});
