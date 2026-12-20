import assert from "node:assert/strict";
import test from "node:test";
import { isTokenRegressionEvidence } from "./workforce-token-regression.ts";
import { parseImprovementInboxPage } from "./workforce-improvement-inbox.ts";
import { parseWorkforceProposalHistory } from "./workforce-proposal-history.ts";

const evidence = { older_tasks: 3, recent_tasks: 3, older_average_tokens: 100,
  recent_average_tokens: 300, older_failed: 1, recent_failed: 0, older_average_rating: 4,
  recent_average_rating: 4, sample_sha256: "a".repeat(64), route_sha256: "b".repeat(64),
  assignment_sha256: "c".repeat(64) };
const id = "12345678-1234-1234-1234-123456789abc";
const proposal = { id, workforce_id: id, agent_id: id, source_revision: "c".repeat(64),
  agent_role: "Reviewer", signal: "token_regression", proposed_instruction: "Review context",
  evidence_sha256: "d".repeat(64), evidence_current: true, state: "pending", created: 1, updated: 1,
  evidence: { settled_tasks: 6, failed_tasks: 1, failed_rate: 0.1667, average_user_rating: 4,
    rating_count: 6, comparison_note: "Observational baseline", token_regression: evidence } };
const page = p => ({ proposals: [p], older_cursor: null, page_limit: 20, disclosure: "Local observations" });

test("token review evidence is bounded and bound to the correct signal", () => {
  assert.equal(isTokenRegressionEvidence(evidence), true);
  assert.equal(parseImprovementInboxPage(page(proposal)).proposals[0].signal, "token_regression");
  const { assignment_sha256: _assignment, ...legacy } = evidence;
  assert.equal(isTokenRegressionEvidence(legacy), true);
  for (const bad of [{ ...evidence, route_sha256: "unverified" }, { ...evidence, assignment_sha256: "unverified" }, { ...evidence, older_failed: 4 },
    { ...evidence, recent_average_rating: NaN }, { ...evidence, raw_prompt: "private" }]) {
    assert.equal(isTokenRegressionEvidence(bad), false);
    assert.throws(() => parseImprovementInboxPage(page({ ...proposal, evidence: { ...proposal.evidence, token_regression: bad } })));
  }
  assert.throws(() => parseImprovementInboxPage(page({ ...proposal, signal: "repeated_failures" })));
  assert.throws(() => parseImprovementInboxPage(page({ ...proposal, evidence: { ...proposal.evidence, token_regression: undefined } })));
});

test("saved token review history rejects malformed or unrelated metadata", () => {
  const aggregate = { signal: "token_regression", source_revision: "c".repeat(64), settled_tasks: 6,
    failed_tasks: 1, failed_rate: 1 / 6, average_settled_attempts: 1, average_duration_seconds: 2,
    duration_samples: 6, average_user_rating: 4, rating_count: 6, low_rating_signal: false,
    average_provider_reported_tokens: 200, provider_reported_token_samples: 6,
    comparison_note: "Observational baseline; task mix and provider conditions are uncontrolled.",
    token_regression: evidence };
  const history = a => ({ proposal_id: id, truncated: false, older_cursor: null,
    historical_baseline_recorded: true, events: [{ id: 1, kind: "generated", created: 1,
      evidence_sha256: "d".repeat(64), evidence: a }] });
  assert.equal(parseWorkforceProposalHistory(history(aggregate), id).events.length, 1);
  assert.throws(() => parseWorkforceProposalHistory(history({ ...aggregate, token_regression: { ...evidence, secret: "private" } }), id));
  assert.throws(() => parseWorkforceProposalHistory(history({ ...aggregate, signal: "retry_pressure" }), id));
});
