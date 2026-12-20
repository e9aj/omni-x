import { lazy, Suspense, type Dispatch, type SetStateAction, type FormEvent } from "react";
import { FeatureLoadBoundary } from "./FeatureLoadBoundary";
import type { Workforce } from "./WorkforceEditor";
import type { BackendStatus, LearningOverview, LearningReview } from "./App";

const LearningRatingCorrection = lazy(() => import("./LearningRatingCorrection").then(module => ({ default: module.LearningRatingCorrection })));

type BrainLearningPanelProps = {
  learning: LearningOverview;
  status: BackendStatus;
  learningBusy: boolean;
  setLearningTaskId: Dispatch<SetStateAction<string>>;
  setLearningRating: Dispatch<SetStateAction<number>>;
  setLearningFeedback: Dispatch<SetStateAction<string>>;
  setLearningProposal: Dispatch<SetStateAction<string>>;
  learningTaskId: string;
  evaluateLearning: (event: FormEvent<Element>) => Promise<void>;
  learningRating: number;
  learningFeedback: string;
  learningProposal: string;
  refreshLearning: () => Promise<LearningOverview>;
  refreshWorkforceLearning: () => Promise<void>;
  setWorkforceLearningStatus: Dispatch<SetStateAction<string>>;
  decideLearning: (review: LearningReview, state: "approved" | "rejected" | "deleted") => Promise<void>;
  learningProposalTargets: Record<string, string>;
  setLearningProposalTargets: Dispatch<SetStateAction<Record<string, string>>>;
  workforce: Workforce[];
  stageApprovedLearningProposal: (review: LearningReview) => void;
  draftLearnedWorkflow: (taskId: string) => Promise<void>;
};

export default function BrainLearningPanel({ learning, status, learningBusy, setLearningTaskId, setLearningRating, setLearningFeedback, setLearningProposal, learningTaskId, evaluateLearning, learningRating, learningFeedback, learningProposal, refreshLearning, refreshWorkforceLearning, setWorkforceLearningStatus, decideLearning, learningProposalTargets, setLearningProposalTargets, workforce, stageApprovedLearningProposal, draftLearnedWorkflow }: BrainLearningPanelProps) {
  return (<section className="candidate learning-panel" aria-label="Learn from task outcomes">
              <h3>Task learning</h3>
              <p className="muted">Review completed or failed work and record explicit feedback. Notes stay in this local database and are never added to prompts. Avoid credentials and confidential details. Instruction proposals remain inert until you approve them; approval records permission for manual use and does not change agent settings.</p>
              {learning.eligible_tasks.length === 0 ? <p className="muted">No unevaluated completed or failed tasks.</p> : <div className="learning-task-list">
                {learning.eligible_tasks.slice(0, 20).map((task) => <article className="candidate" key={task.id}>
                  <strong>{task.agent_role}</strong><small>{task.preview}</small>
                  <span>{task.duration_seconds == null ? "Duration not recorded" : `${Math.round(task.duration_seconds)} seconds`} · {task.state} task</span>
                  <button type="button" aria-label={`Evaluate task ${task.id}`} disabled={!status.connected || learningBusy} onClick={() => { setLearningTaskId(task.id); setLearningRating(4); setLearningFeedback(""); setLearningProposal(""); }}>Evaluate</button>
                </article>)}
                {learning.eligible_tasks.length > 20 && <p className="muted">Showing the 20 most recent tasks.</p>}
              </div>}
              {learningTaskId && <form className="council-form" onSubmit={evaluateLearning} aria-label="Evaluate task outcome">
                <label>Outcome rating<select value={learningRating} onChange={(event) => setLearningRating(Number(event.target.value))}><option value={5}>5 · excellent</option><option value={4}>4 · good</option><option value={3}>3 · mixed</option><option value={2}>2 · poor</option><option value={1}>1 · unsuccessful</option></select></label>
                <label>What should be remembered?<textarea rows={3} maxLength={1500} value={learningFeedback} onChange={(event) => setLearningFeedback(event.target.value)} placeholder="Optional feedback about this task" /></label>
                <label>Proposed instruction change<textarea rows={3} maxLength={1500} value={learningProposal} onChange={(event) => setLearningProposal(event.target.value)} placeholder="Optional exact wording for a human-reviewed proposal" /></label>
                <small>Proposals are plain text, untrusted, and cannot grant tools, credentials, external access, or spending authority.</small>
                <button type="submit" disabled={!status.connected || learningBusy}>{learningBusy ? "Saving review" : "Save review"}</button><button type="button" onClick={() => setLearningTaskId("")}>Cancel</button>
              </form>}
              <h4>Learning history</h4>
              {learning.reviews.length === 0 ? <p className="muted">No task evaluations yet.</p> : learning.reviews.slice(0, 20).map((review) => <article className="candidate" key={review.id}>
                <strong>{review.agent_role} · {review.rating}/5</strong><span>Task {review.task_id.slice(0, 8)} · {review.evidence.duration_seconds == null ? "duration unavailable" : `${Math.round(review.evidence.duration_seconds)} seconds`} · {review.evidence.attempts} attempt{review.evidence.attempts === 1 ? "" : "s"}</span>
                {review.feedback && <p>{review.feedback}</p>}
                <FeatureLoadBoundary key={`${review.id}:${review.updated}`} feature="Learning rating correction"><Suspense fallback={<p role="status">Loading rating correction…</p>}><LearningRatingCorrection review={review} connected={status.connected} onSaved={async () => {
                  await refreshLearning();
                  try { await refreshWorkforceLearning(); }
                  catch { setWorkforceLearningStatus("Rating corrected. Reload Workforce learning to review changed evidence."); }
                }} /></Suspense></FeatureLoadBoundary>
                {review.instruction_proposal && <details open={review.state === "pending"}><summary>Instruction proposal · {review.state}</summary><pre>{review.instruction_proposal}</pre>{review.state === "pending" && <div><button type="button" aria-label={`Approve proposal for task ${review.task_id}`} disabled={!status.connected} onClick={() => void decideLearning(review, "approved")}>Approve for manual use</button><button type="button" disabled={!status.connected} onClick={() => void decideLearning(review, "rejected")}>Reject</button></div>}{review.state === "approved" && <div><label>Saved Workforce role<select aria-label={`Workforce target for proposal ${review.id}`} value={learningProposalTargets[review.id] ?? ""} onChange={(event) => setLearningProposalTargets((items) => ({ ...items, [review.id]: event.target.value }))}><option value="">Choose {review.agent_role}</option>{review.evidence.workforce ? workforce.flatMap((team) => team.id === review.evidence.workforce?.workforce_id && team.revision === review.evidence.workforce?.workforce_revision ? team.tasks.flatMap((task, index) => task.agent_id === review.evidence.workforce?.agent_id && task.role === review.agent_role ? [<option key={`${team.id}:${index}`} value={`${team.id}:${index}`}>{team.name} · {task.role} · source agent</option>] : []) : []) : []}</select></label><button type="button" disabled={!status.connected || !learningProposalTargets[review.id]} onClick={() => stageApprovedLearningProposal(review)}>Review proposal in Workforce draft</button><small>Nothing is saved automatically. New generated proposals preserve the saved assignment and append a bounded procedure check; older proposals may need fresh manual review. Inspect the draft and use the normal versioned Save control. Permissions, tools and models do not change.</small></div>}<small>Approval records permission for manual use only; this proposal stays untrusted text until you choose a saved role and explicitly save the reviewed draft.</small></details>}
                <button type="button" disabled={!status.connected} onClick={() => void decideLearning(review, "deleted")}>Delete evaluation</button>
                {review.rating >= 4 && review.evidence.task_state === "completed" && <button type="button" disabled={!status.connected} onClick={() => void draftLearnedWorkflow(review.task_id)}>Create workflow draft</button>}
              </article>)}
            </section>);
}
