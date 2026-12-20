import { useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { matchesGoalLinkRemoval, previewGoalLinkRemoval, removableGoalLinks, type RemovalStep } from "./goal-dependency-removal";

type Goal = { id: string; state: string; current_step: number; steps: RemovalStep[] };
type Review = ReturnType<typeof previewGoalLinkRemoval>;

export function GoalDependencyRemovalReview<T extends { id: string }>({ goalId, state, cursor, steps, connected, onSaved }: {
  goalId: string; state: string; cursor: number; steps: RemovalStep[]; connected: boolean; onSaved: (goal: T) => void;
}) {
  const [selected, setSelected] = useState("");
  const [review, setReview] = useState<Review>();
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  let links: ReturnType<typeof removableGoalLinks> = [];
  try { links = removableGoalLinks(steps, cursor); } catch { /* Invalid graphs cannot be edited. */ }
  if (state !== "paused" || !links.length) return null;
  const current = review && matchesGoalLinkRemoval(review, steps, cursor) ? review : undefined;
  const label = (id: string) => { const index = steps.findIndex(step => step.id === id); return index < 0 ? "Unavailable milestone" : `${index + 1}. ${steps[index].title}`; };
  function preview() {
    const link = links.find(item => `${item.target}:${item.source}` === selected);
    if (!connected || busy || !link) return;
    try { setReview(previewGoalLinkRemoval(steps, cursor, link.target, link.source)); setConfirmed(false); setNotice(""); }
    catch { setReview(undefined); setNotice("The dependency graph changed. Reload the goal."); }
  }
  async function remove() {
    if (!connected || busy || !confirmed || !current || !matchesGoalLinkRemoval(current, steps, cursor)) return;
    setBusy(true); setNotice("");
    try {
      const result = await invoke<{ goal: T & Goal; task_id: null; continued: false }>("backend_goal_remove_dependency", {
        id: goalId, expectedCurrentStep: current.cursor, expectedStepIds: current.stepIds,
        beforeStepId: current.target, expectedDependencies: current.dependencies, dependencyId: current.source,
      });
      if (result?.goal?.id !== goalId || result.goal.state !== "paused" || result.goal.current_step !== cursor ||
          result.task_id !== null || result.continued !== false || result.goal.steps.length !== steps.length ||
          !steps.every((step, index) => result.goal.steps[index].id === step.id && JSON.stringify(result.goal.steps[index].depends_on ?? []) ===
            JSON.stringify((step.depends_on ?? []).filter(id => step.id !== current.target || id !== current.source)))) throw new Error();
      onSaved(result.goal); setSelected(""); setNotice("Dependency removed. The goal remains paused and no task was started.");
    } catch { setNotice("Removal was not confirmed. Reload the goal before trying again."); }
    finally { setReview(undefined); setConfirmed(false); setBusy(false); }
  }
  return <section className="candidate" aria-label="Remove a paused goal dependency">
    <h4>Review removal of a future dependency</h4>
    <p className="muted">Remove one explicit link from untouched future work. Sequential order and existing evidence remain in place. The goal stays paused.</p>
    <label>Saved link<select disabled={busy} value={selected} onChange={event => { setSelected(event.target.value); setReview(undefined); setConfirmed(false); setNotice(""); }}>
      <option value="">Choose a dependency</option>{links.map(link => <option key={`${link.target}:${link.source}`} value={`${link.target}:${link.source}`}>
        {label(link.source)} → {label(link.target)}</option>)}
    </select></label>
    <button type="button" disabled={!connected || busy || !selected} onClick={preview}>Preview removal and handoff</button>
    {review && !current && <p role="alert">The plan changed. Preview the dependency again.</p>}
    {current && <>
      <p>Remove <strong>{label(current.source)}</strong> as an explicit prerequisite of <strong>{label(current.target)}</strong>.</p>
      {current.handoffs.map(item => <article key={item.id} className="candidate"><strong>{label(item.id)}</strong>
        <p>Evidence handoff before</p><ul>{item.before.map(entry => <li key={entry.stepId}>{label(entry.stepId)} · {entry.relation}</li>)}</ul>
        <p>Evidence handoff after</p>{item.after.length ? <ul>{item.after.map(entry => <li key={entry.stepId}>{label(entry.stepId)} · {entry.relation}</li>)}</ul> : <p>No earlier evidence included.</p>}
      </article>)}
      <label><input type="checkbox" checked={confirmed} disabled={busy} onChange={event => setConfirmed(event.target.checked)} /> I reviewed the link and evidence handoff changes.</label>
      <button type="button" disabled={!connected || busy || !confirmed} onClick={() => void remove()}>Remove reviewed link without starting work</button>
    </>}
    <p role="status">{notice}</p>
  </section>;
}
