import type { Dispatch, SetStateAction, ReactNode } from "react";
import type { WorkforceLearning } from "./workforce-learning-types";
import type { WorkforceProposalHistory } from "./workforce-proposal-history";
import type { ImprovementInboxPage } from "./workforce-improvement-inbox";
import { WorkforceReconsiderationInbox } from "./WorkforceReconsiderationInbox";
import type { TokenRegressionEvidence } from "./workforce-token-regression";

function TokenRegressionObservation({ evidence }: { evidence?: TokenRegressionEvidence }) {
  if (!evidence) return null;
  return <p className="muted">{evidence.assignment_sha256 ? "Same verified assignment and route" : "Legacy same-route comparison without verified assignment"} · preceding three: {evidence.older_average_tokens.toLocaleString()} tokens per task, {evidence.older_average_rating}/5, {evidence.older_failed} failed · latest three: {evidence.recent_average_tokens.toLocaleString()} tokens per task, {evidence.recent_average_rating}/5, {evidence.recent_failed} failed. Task conditions may differ. Review the proposed instruction before approval.</p>;
}

type Proposal = WorkforceLearning["improvement_proposals"][number];
type ActionProposal = Pick<Proposal, "id" | "workforce_id" | "agent_id" | "source_revision" | "agent_role" | "proposed_instruction" | "evidence_current" | "evidence_sha256" | "state">;
type ComparisonProposal = Pick<Proposal, "id" | "source_revision" | "evidence_sha256" | "proposed_instruction" | "state"> & { applied_revision?: string | null };
type Props = {
  status: { connected: boolean }; workforceLearning?: WorkforceLearning; workforceLearningStatus: string;
  onRefresh: () => void; learningBusy: boolean; onOpenFailedTask: (id: string) => void;
  analyseWorkforceHistory: () => Promise<unknown>;
  renderWorkforceProposalComparison: (proposal: ComparisonProposal) => ReactNode;
  workforceRestoring: boolean; rollbackDeterioratedImprovement: (proposal: Proposal) => Promise<unknown>;
  decideWorkforceImprovement: (proposal: Pick<Proposal, "id" | "state" | "evidence_sha256">, decision: "approved" | "rejected" | "refresh" | "withdraw") => Promise<unknown>;
  workforceRejectionReasons: Record<string, string>; setWorkforceRejectionReasons: Dispatch<SetStateAction<Record<string, string>>>;
  stageWorkforceImprovement: (proposal: ActionProposal) => void;
  workforceProposalHistoryBusy?: string; workforceProposalHistory: Record<string, WorkforceProposalHistory>;
  workforceProposalHistoryError: Record<string, string>; loadWorkforceProposalHistory: (id: string, before?: number) => Promise<unknown>;
  improvementInboxBusy: boolean; improvementInbox: ImprovementInboxPage | null; improvementInboxNotice: string;
  loadImprovementInbox: (before?: string) => Promise<unknown>;
  skillCandidateStatus: string; skillCandidateBusy: boolean;
  stageWorkforceSkillCandidate: (agent: WorkforceLearning["agents"][number]) => Promise<unknown>;
};

export default function WorkforceLearningDashboard({
  status, workforceLearning, workforceLearningStatus, onRefresh, learningBusy, onOpenFailedTask,
  analyseWorkforceHistory, renderWorkforceProposalComparison, workforceRestoring, rollbackDeterioratedImprovement,
  decideWorkforceImprovement, workforceRejectionReasons, setWorkforceRejectionReasons, stageWorkforceImprovement,
  workforceProposalHistoryBusy, workforceProposalHistory, workforceProposalHistoryError, loadWorkforceProposalHistory,
  improvementInboxBusy, improvementInbox, improvementInboxNotice, loadImprovementInbox,
  skillCandidateStatus, skillCandidateBusy, stageWorkforceSkillCandidate
}: Props) {
  return (<section className="candidate learning-panel" aria-label="Workforce learning dashboard">
  <h3>Workforce learning dashboard</h3>
  <p className="muted">Actual outcomes from the latest {workforceLearning?.sampled_task_limit ?? 500} stored delegated tasks. Stable identities and revision attribution are recorded only when an unchanged saved team is run. Ratings and usage are observational, not controlled quality comparisons.</p>
  <button type="button" disabled={!status.connected || workforceLearningStatus === "Refreshing learning history…"} onClick={() => onRefresh()}>{workforceLearningStatus === "Refreshing learning history…" ? "Refreshing…" : "Refresh learning history"}</button>
  {workforceLearningStatus && <p className="muted" role="status">{workforceLearningStatus}</p>}
  {!workforceLearning?.metrics.length ? <p className="muted">{workforceLearning ? "No delegated execution history is available yet." : "Loading delegated execution history…"}</p> : workforceLearning.metrics.map((metric) => <article className="candidate" key={metric.role}>
    <strong>{metric.role} · {metric.sampled_tasks} observed task{metric.sampled_tasks === 1 ? "" : "s"}</strong>
    <span>{metric.completed} completed · {metric.failed} failed · {metric.cancelled} cancelled · {metric.running_or_queued} active or queued</span>
    <span>{metric.average_duration_seconds == null ? "Duration unavailable" : `${metric.average_duration_seconds} s average duration`} · {metric.average_attempts == null ? "attempt count unavailable" : `${metric.average_attempts} average attempts`}</span>
    <span>{metric.average_provider_reported_tokens == null ? "No provider-reported token usage" : `${metric.provider_reported_tokens.toLocaleString()} provider-reported tokens across ${metric.provider_reported_token_samples} task(s) with usage · ${metric.average_provider_reported_tokens.toLocaleString()} average per task with usage`}</span>
    <span>{metric.average_user_rating == null ? "No user ratings yet" : `${metric.average_user_rating}/5 from ${metric.user_rating_count} user rating${metric.user_rating_count === 1 ? "" : "s"}`} · {metric.manual_use_approved} proposal approvals for manual use · {metric.proposal_rejected} rejected</span>
  </article>)}
  {workforceLearning?.improvement_opportunities.length ? <section aria-label="Outcome patterns to review">
    <h4>Outcome patterns to review</h4>
    <p className="muted">Deterministic signals use aggregate outcomes for the exact saved agent revision. They do not explain cause and never change an agent. Generated proposals contain generic guidance, not task text.</p>
    {workforceLearning.improvement_opportunities.map((item) => <article className="candidate" key={`${item.team_id}:${item.agent_id}:${item.workforce_revision}:${item.signal}`}>
      <strong>{item.team_name} · {item.role}</strong>
      <span>{item.signal === "repeated_failures" ? `${item.failed_tasks} failed of ${item.settled_tasks} settled task observations` : item.signal === "retry_pressure" ? `Repeated provider retry pressure across ${item.settled_tasks} settled observations` : item.signal === "token_regression" ? "Higher reported tokens across the latest three versus preceding three rated outcomes for the same verified assignment and provider/model" : `Average owner rating ${item.average_user_rating ?? "unavailable"}/5 across ${item.rating_count} reviewed outcomes`} · revision {item.workforce_revision.slice(0, 12)}</span>
      {item.reviewable_task_ids.map((taskId, index) => <button type="button" key={taskId} disabled={!status.connected || learningBusy} onClick={() => { onOpenFailedTask(taskId); }}>{index === 0 ? "Review a failed task" : `Review failed task ${index + 1}`}</button>)}
    </article>)}
  </section> : null}
  <section aria-label="Agent improvement proposals">
    <h4>Reviewed agent improvements</h4>
    <p className="muted">Proposals compare aggregate quality, duration, retry and provider-reported usage at the source revision. Measurements are observational; similar task mix and provider conditions are not guaranteed.</p>
    <button type="button" disabled={!status.connected} onClick={() => void analyseWorkforceHistory()}>Analyse saved outcomes</button>
    {workforceLearning?.improvement_proposals.map((proposal) => <article className="candidate" key={proposal.id}>
      <strong>{proposal.agent_role} · {proposal.signal.replaceAll("_", " ")} · {proposal.state}</strong>
      <span>Source revision {proposal.source_revision.slice(0, 12)} · {proposal.evidence.failed_tasks}/{proposal.evidence.settled_tasks} failed · {proposal.evidence.average_settled_attempts ?? "n/a"} average attempts per settled task · {proposal.evidence.average_duration_seconds ?? "n/a"} s average settled duration · {proposal.evidence.average_provider_reported_tokens?.toLocaleString() ?? "n/a"} provider-reported tokens per task with usage</span>
      <pre>{proposal.proposed_instruction}</pre>
      <TokenRegressionObservation evidence={proposal.evidence.token_regression} />
      {renderWorkforceProposalComparison(proposal)}
      <small>{proposal.evidence.comparison_note}</small>
      {(proposal.state === "pending" || proposal.state === "approved") && proposal.evidence_current === false && <p role="alert">Saved outcome evidence changed after this proposal was measured. Refresh it if the signal remains, or withdraw an earlier approval. Review any new evidence before staging an instruction.</p>}
      {proposal.deterioration_signal && <p role="alert">Later revision outcomes show a possible deterioration signal. Differences are not proof the change caused it. Review version history before restoring.</p>}
      {proposal.follow_up && <span>Follow-up revision · {proposal.follow_up.settled_tasks} settled · {proposal.follow_up.failed} failed · {proposal.follow_up.average_settled_attempts ?? "n/a"} attempts · {proposal.follow_up.average_duration_seconds ?? "n/a"} s · {proposal.follow_up.average_user_rating ?? "n/a"}/5 across {proposal.follow_up.rating_count} ratings · {proposal.follow_up.average_provider_reported_tokens?.toLocaleString() ?? "n/a"} provider-reported tokens per task with usage</span>}
      {proposal.state === "rolled_back" && <p className="muted">{proposal.restored_revision ? (proposal.rollback_follow_up ? `Restored revision · ${proposal.rollback_follow_up.settled_tasks} settled · ${proposal.rollback_follow_up.failed} failed · ${proposal.rollback_follow_up.average_settled_attempts ?? "n/a"} attempts · ${proposal.rollback_follow_up.average_duration_seconds ?? "n/a"} s · ${proposal.rollback_follow_up.average_user_rating ?? "n/a"}/5 across ${proposal.rollback_follow_up.rating_count} ratings · ${proposal.rollback_follow_up.average_provider_reported_tokens?.toLocaleString() ?? "n/a"} provider-reported tokens per task with usage. Observations do not establish causation.` : "Exact restored revision verified. No settled specialist outcomes recorded yet.") : "The historical restoration has no verifiable revision link. Recovery outcomes are unavailable."}</p>}
      <p className="muted">Revision comparison: {proposal.comparison.status === "observational" ? `${proposal.comparison.baseline_settled_tasks} baseline and ${proposal.comparison.follow_up_settled_tasks} follow-up settled tasks; failure-rate change ${proposal.comparison.failed_rate_delta == null ? "unavailable" : `${(proposal.comparison.failed_rate_delta * 100).toFixed(1)} percentage points`}` : proposal.comparison.status === "stale_baseline" ? "baseline evidence changed; review corrected monitoring evidence" : `awaiting at least three settled follow-up tasks (${proposal.comparison.follow_up_settled_tasks} observed)`}. Rating change {proposal.comparison.average_rating_delta ?? "unavailable"}/5; duration change {proposal.comparison.average_duration_seconds_delta ?? "unavailable"} s; provider-reported token change {proposal.comparison.average_tokens_per_task_delta ?? "unavailable"} per task with usage ({proposal.comparison.baseline_token_tasks} baseline, {proposal.comparison.follow_up_token_tasks} follow-up). Missing values mean fewer than three comparable observations, incomplete provider usage, or different provider/model routes across settled tasks. These differences do not establish causation.</p>
      {proposal.state === "applied" && proposal.active_on_current_revision && proposal.deterioration_signal && <button type="button" disabled={!status.connected || workforceRestoring} onClick={() => void rollbackDeterioratedImprovement(proposal)}>{workforceRestoring ? "Checking current evidence…" : "Review rollback to original revision"}</button>}
      {(proposal.state === "pending" || proposal.state === "approved") && <button type="button" disabled={!status.connected} onClick={() => void decideWorkforceImprovement(proposal, "refresh")}>Refresh saved outcome evidence</button>}
      {proposal.state === "pending" && <div><button type="button" aria-label={`Approve improvement proposal ${proposal.id}`} disabled={!status.connected || proposal.evidence_current !== true} onClick={() => void decideWorkforceImprovement(proposal, "approved")}>Approve for review</button><label>Why reject this proposal?<select aria-label={`Reject reason for improvement proposal ${proposal.id}`} value={workforceRejectionReasons[proposal.id] ?? ""} onChange={(event) => setWorkforceRejectionReasons((items) => ({ ...items, [proposal.id]: event.target.value }))}><option value="">Choose a reason</option><option value="unsafe_instruction">Unsafe instruction</option><option value="insufficient_evidence">Insufficient evidence</option><option value="wrong_role">Wrong specialist role</option><option value="not_useful">Not useful</option></select></label><button type="button" disabled={!status.connected || !workforceRejectionReasons[proposal.id]} onClick={() => void decideWorkforceImprovement(proposal, "rejected")}>Reject with reason</button></div>}
      {proposal.state === "approved" && <button type="button" disabled={!status.connected || proposal.evidence_current !== true} onClick={() => stageWorkforceImprovement(proposal)}>Review in exact Workforce draft</button>}
      {proposal.state === "approved" && <button type="button" disabled={!status.connected} onClick={() => void decideWorkforceImprovement(proposal, "withdraw")}>Withdraw approval</button>}
      {proposal.state === "applied" && <small>Applied in revision {proposal.applied_revision?.slice(0, 12) ?? "unavailable"}. {proposal.active_on_current_revision ? "Monitor later outcomes; use Workforce version history to restore if needed." : "This revision is no longer current. Follow-up measurements are historical; review the current team in version history before making another change."}</small>}
      <details aria-label={`Saved improvement history ${proposal.id}`}>
        <summary>Saved evidence and decisions</summary>
        <p className="muted">Local aggregate snapshots and owner decisions only. Task prompts, results and feedback are excluded. A snapshot records observations, not proof that an instruction caused an outcome.</p>
        <button type="button" disabled={!status.connected || Boolean(workforceProposalHistoryBusy)} onClick={() => void loadWorkforceProposalHistory(proposal.id)}>{workforceProposalHistoryBusy === proposal.id ? "Loading saved history…" : workforceProposalHistory[proposal.id] ? "Reload saved history" : "Load saved history"}</button>
        {workforceProposalHistoryError[proposal.id] && <p role="alert">{workforceProposalHistoryError[proposal.id]}</p>}
        {workforceProposalHistory[proposal.id] && <>
          {!workforceProposalHistory[proposal.id].historical_baseline_recorded && <p role="note">This proposal predates the local history ledger; earlier evidence and decisions may be unavailable.</p>}
          {workforceProposalHistory[proposal.id].older_cursor !== null && <button type="button" disabled={!status.connected || Boolean(workforceProposalHistoryBusy)} onClick={() => void loadWorkforceProposalHistory(proposal.id, workforceProposalHistory[proposal.id].older_cursor!)}>Load earlier saved decisions</button>}
          {workforceProposalHistory[proposal.id].older_cursor !== null && <p role="note">Earlier saved events remain available in bounded pages.</p>}
          {!workforceProposalHistory[proposal.id].events.length && <p className="muted">No saved proposal events are available.</p>}
          <ol>{workforceProposalHistory[proposal.id].events.map((event) => <li key={event.id}>
            <strong>{event.kind.replaceAll("_", " ")}</strong> · {new Date(event.created * 1000).toLocaleString()}
            {event.evidence && <span> · {event.evidence.failed_tasks}/{event.evidence.settled_tasks} failed; {event.evidence.rating_count} owner ratings ({event.evidence.average_user_rating ?? "n/a"}/5); {event.evidence.duration_samples} duration samples ({event.evidence.average_duration_seconds ?? "n/a"} s average); {event.evidence.provider_reported_token_samples} provider usage samples ({event.evidence.average_provider_reported_tokens ?? "n/a"} tokens per task with usage)</span>}
            {event.evidence_sha256 && <span> · evidence {event.evidence_sha256.slice(0, 12)}</span>}
            {event.approval_revoked && <span> · earlier approval revoked for fresh review</span>}
            {event.reason_category && <span> · reason {event.reason_category.replaceAll("_", " ")}</span>}
            {event.applied_revision && <span> · team revision {event.applied_revision.slice(0, 12)}</span>}
            {event.restored_revision && <span> · restored revision {event.restored_revision.slice(0, 12)}</span>}
            {event.trial_tradeoff_acknowledgements && <span> · acknowledged tradeoffs: {event.trial_tradeoff_acknowledgements.join(", ")}</span>}
          </li>)}</ol>
        </>}
      </details>
    </article>)}
    <section aria-label="Actionable improvement inbox">
      <h4>All pending and approved proposals</h4>
      <p className="muted">The recent dashboard shows at most 100 cards and keeps active applied revisions visible. Load older actionable proposals here in saved creation order. Pages contain aggregate outcome evidence, not task prompts or results. Loading a page does not approve or apply an instruction.</p>
      <button type="button" disabled={!status.connected || improvementInboxBusy} onClick={() => void loadImprovementInbox()}>{improvementInboxBusy ? "Loading proposals…" : improvementInbox ? "Reload actionable proposals" : "Load actionable proposals"}</button>
      {improvementInboxNotice && <p role="status">{improvementInboxNotice}</p>}
      {improvementInbox && <>
        <p>{improvementInbox.proposals.length} actionable proposal{improvementInbox.proposals.length === 1 ? "" : "s"} loaded{improvementInbox.older_cursor ? "; older pages remain" : "; all available pages loaded"}.</p>
        {improvementInbox.proposals.filter((proposal) => !workforceLearning?.improvement_proposals.some((recent) => recent.id === proposal.id)).map((proposal) => <article className="candidate" key={proposal.id}>
          <strong>{proposal.agent_role} · {proposal.signal.replaceAll("_", " ")} · {proposal.state}</strong>
          <span>Source revision {proposal.source_revision.slice(0, 12)} · {proposal.evidence.failed_tasks}/{proposal.evidence.settled_tasks} failed · owner rating {proposal.evidence.average_user_rating ?? "unavailable"}/5 across {proposal.evidence.rating_count} review{proposal.evidence.rating_count === 1 ? "" : "s"}</span>
          <pre>{proposal.proposed_instruction}</pre>
          <TokenRegressionObservation evidence={proposal.evidence.token_regression} />
          {renderWorkforceProposalComparison(proposal)}
          <small>{proposal.evidence.comparison_note} This saved baseline is observational and does not prove the proposed instruction will improve outcomes.</small>
          {!proposal.evidence_current && <p role="alert">Outcome evidence or the exact team revision changed. Refresh the saved evidence for a new owner review, or withdraw an old approval.</p>}
          <button type="button" disabled={!status.connected} onClick={() => void decideWorkforceImprovement(proposal, "refresh")}>Refresh saved outcome evidence</button>
          {proposal.state === "pending" && <div><button type="button" disabled={!status.connected || !proposal.evidence_current} onClick={() => void decideWorkforceImprovement(proposal, "approved")}>Approve for review</button><label>Why reject this proposal?<select value={workforceRejectionReasons[proposal.id] ?? ""} onChange={(event) => setWorkforceRejectionReasons((items) => ({ ...items, [proposal.id]: event.target.value }))}><option value="">Choose a reason</option><option value="unsafe_instruction">Unsafe instruction</option><option value="insufficient_evidence">Insufficient evidence</option><option value="wrong_role">Wrong specialist role</option><option value="not_useful">Not useful</option></select></label><button type="button" disabled={!status.connected || !workforceRejectionReasons[proposal.id]} onClick={() => void decideWorkforceImprovement(proposal, "rejected")}>Reject with reason</button></div>}
          {proposal.state === "approved" && <div><button type="button" disabled={!status.connected || !proposal.evidence_current} onClick={() => stageWorkforceImprovement(proposal)}>Review in exact Workforce draft</button><button type="button" disabled={!status.connected} onClick={() => void decideWorkforceImprovement(proposal, "withdraw")}>Withdraw approval</button></div>}
        </article>)}
        {improvementInbox.older_cursor && <button type="button" disabled={!status.connected || improvementInboxBusy} onClick={() => void loadImprovementInbox(improvementInbox.older_cursor!)}>Load older actionable proposals</button>}
      </>}
    </section>
    <WorkforceReconsiderationInbox connected={status.connected} onChanged={onRefresh} />
    {workforceLearningStatus && <small role="status">{workforceLearningStatus}</small>}
  </section>
  {workforceLearning?.agents.length ? <section aria-label="Saved agent experience">
    <h4>Agent experience by saved revision</h4>
    <p className="muted">A saved native specialist can prepare an editable skill candidate only when its exact current revision has three consecutive completed attributed tasks and no low owner-rating signal. OMNI-X checks that evidence again when you request a candidate. No skill is created or enabled automatically.</p>
    {skillCandidateStatus && <p role="status">{skillCandidateStatus}</p>}
    {workforceLearning.agents.map((agent) => <article className="candidate" key={`${agent.team_id}:${agent.agent_id}:${agent.workforce_revision}`}>
      <strong>{agent.team_name} · {agent.role} · agent {agent.agent_id.slice(0, 8)}</strong>
      <textarea className="document-preview" aria-label={`Saved agent experience ${agent.agent_id.slice(0, 8)}`} readOnly value={`${agent.team_name} · ${agent.role} · agent ${agent.agent_id.slice(0, 8)} · revision ${agent.workforce_revision.slice(0, 12)} · ${agent.observed_tasks} observed task${agent.observed_tasks === 1 ? "" : "s"}`} />
      <span>Team revision {agent.workforce_revision.slice(0, 12)} · {agent.observed_tasks} observed · {agent.completed} completed · {agent.failed} failed · {agent.cancelled} cancelled</span>
      <span>{agent.average_attempts == null ? "Attempt count unavailable" : `${agent.average_attempts} average provider attempts per observed task`} · {agent.average_duration_seconds == null ? "Duration unavailable" : `${agent.average_duration_seconds} s average across ${agent.duration_samples} timed task${agent.duration_samples === 1 ? "" : "s"}`}</span>
      <span>{agent.average_user_rating == null ? "No user rating" : `${agent.average_user_rating}/5 across ${agent.rating_count} reviewed task${agent.rating_count === 1 ? "" : "s"}`} · {agent.provider_reported_token_samples ? `${agent.provider_reported_tokens.toLocaleString()} provider-reported tokens across ${agent.provider_reported_token_samples} records · ${agent.average_provider_reported_tokens?.toLocaleString()} average per usage record` : "No provider-reported token usage"}</span>
      <button type="button" disabled={!status.connected || skillCandidateBusy} aria-label={`Review skill candidate from ${agent.role} at revision ${agent.workforce_revision.slice(0, 12)}`} onClick={() => void stageWorkforceSkillCandidate(agent)}>{skillCandidateBusy ? "Checking evidence…" : "Review skill candidate"}</button>
    </article>)}
  </section> : null}
  {workforceLearning?.limitations.map((item) => <small className="muted" key={item}>{item}</small>)}
  <p className="muted">Provider-reported tokens are available only when a provider returns usage; these counts do not show cost or establish equal task complexity. Task ratings and written feedback are reviewed in Brain. Proposals never change team instructions automatically.</p>
</section>);
}
