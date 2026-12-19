import assert from "node:assert/strict";
import { fileURLToPath } from "node:url";
import { createElement, isValidElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

const server = await createServer({ root: fileURLToPath(new URL("../", import.meta.url)),
  server: { middlewareMode: true }, appType: "custom" });
try {
  const { default: Dashboard } = await server.ssrLoadModule("/src/WorkforceLearningDashboard.tsx");
  const calls = [];
  const proposal = {
    id: "proposal", workforce_id: "team", agent_id: "agent", source_revision: "a".repeat(64),
    agent_role: "Reviewer", signal: "repeated_failures", proposed_instruction: "Check evidence.",
    evidence_sha256: "b".repeat(64), evidence_current: true, state: "pending",
    evidence: { failed_tasks: 2, settled_tasks: 4, comparison_note: "Observational" },
    comparison: { status: "insufficient_follow_up", baseline_settled_tasks: 4, follow_up_settled_tasks: 0,
      average_rating_delta: null, average_duration_seconds_delta: null, average_tokens_per_task_delta: null,
      baseline_token_tasks: 0, follow_up_token_tasks: 0 },
  };
  const props = {
    status: { connected: true }, workforceLearningStatus: "", learningBusy: false, workforceRestoring: false,
    workforceLearning: { sampled_task_limit: 500, metrics: [], improvement_opportunities: [
      { team_id: "team", role: "Reviewer", workforce_revision: "a".repeat(64), signal: "repeated_failures",
        failed_tasks: 2, settled_tasks: 4, reviewable_task_ids: ["task"] },
    ], improvement_proposals: [proposal], agents: [], limitations: [] },
    onRefresh: () => calls.push("refresh"), onOpenFailedTask: (id) => calls.push(["task", id]),
    analyseWorkforceHistory: async () => calls.push("analyse"),
    renderWorkforceProposalComparison: () => null, rollbackDeterioratedImprovement: async () => {},
    decideWorkforceImprovement: async (item, decision) => calls.push([item.id, decision]),
    workforceRejectionReasons: {}, setWorkforceRejectionReasons: () => {}, stageWorkforceImprovement: () => {},
    workforceProposalHistory: {}, workforceProposalHistoryError: {}, loadWorkforceProposalHistory: async () => {},
    improvementInboxBusy: false, improvementInbox: null, improvementInboxNotice: "", loadImprovementInbox: async () => {},
    skillCandidateStatus: "", skillCandidateBusy: false, stageWorkforceSkillCandidate: async () => {},
  };
  const html = renderToStaticMarkup(createElement(Dashboard, props));
  assert.match(html, /Workforce learning dashboard/);
  assert.match(html, /Check evidence\./);
  assert.match(html, /Saved evidence and decisions/);
  const all = (node) => Array.isArray(node) ? node.flatMap(all) :
    isValidElement(node) ? [node, ...all(node.props.children)] : [];
  const nodes = all(Dashboard(props));
  nodes.find((node) => node.type === "button" && node.props.children === "Refresh learning history").props.onClick();
  nodes.find((node) => node.type === "button" && node.props.children === "Review a failed task").props.onClick();
  nodes.find((node) => node.type === "button" && node.props.children === "Approve for review").props.onClick();
  assert.deepEqual(calls, ["refresh", ["task", "task"], ["proposal", "approved"]]);
  const stale = renderToStaticMarkup(createElement(Dashboard, { ...props,
    workforceLearning: { ...props.workforceLearning, improvement_proposals: [{ ...proposal, evidence_current: false }] } }));
  assert.match(stale, /<button[^>]*disabled=""[^>]*>Approve for review/);
  console.log("Workforce learning dashboard rendering and evidence-gated actions passed");
} finally {
  await server.close();
}
