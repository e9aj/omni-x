import { useState } from "react";
import { goalDependencyHandoff, goalDependencyImpact, goalDependencyNeighbours } from "./goal-dependency-impact";

export function GoalDependencyImpact({ steps }: { steps: Array<{ id: string; title: string; depends_on?: string[] }> }) {
  const [selected, setSelected] = useState("");
  const [history, setHistory] = useState<string[]>([]);
  const selectedId = steps.some((step) => step.id === selected) ? selected : "";
  let impact: ReturnType<typeof goalDependencyImpact> | undefined;
  let invalid = false;
  let handoff: ReturnType<typeof goalDependencyHandoff> = [];
  let neighbours: ReturnType<typeof goalDependencyNeighbours> | undefined;
  if (selectedId) {
    try { impact = goalDependencyImpact(steps, selectedId); handoff = goalDependencyHandoff(steps, selectedId);
      neighbours = goalDependencyNeighbours(steps, selectedId); }
    catch { invalid = true; }
  }
  const label = (id: string) => {
    const index = steps.findIndex((step) => step.id === id);
    return index < 0 ? "Unavailable milestone" : `${index + 1}. ${steps[index].title}`;
  };
  function navigate(id: string) {
    if (!steps.some(step => step.id === id) || id === selectedId) return;
    if (selectedId) setHistory(previous => [...previous.slice(-19), selectedId]);
    setSelected(id);
  }
  function back() {
    const previous = history.slice().reverse().find(id => steps.some(step => step.id === id));
    if (!previous) return;
    const index = history.lastIndexOf(previous);
    setHistory(history.slice(0, index)); setSelected(previous);
  }
  return <section className="candidate" aria-label="Goal dependency impact">
    <h4>Review dependency impact</h4>
    <p className="muted">Inspect which saved milestones explicitly depend on a milestone before changing the paused plan. Sequential queue order still applies even without an explicit dependency.</p>
    <label>Milestone to inspect<select value={selectedId} onChange={(event) => {
      if (!event.target.value) { setSelected(""); setHistory([]); } else navigate(event.target.value);
    }}>
      <option value="">Select a milestone</option>{steps.map((step) => <option key={step.id} value={step.id}>{label(step.id)}</option>)}
    </select></label>
    {neighbours && <nav aria-label="Dependency graph navigation">
      <button type="button" disabled={!history.some(id => steps.some(step => step.id === id))} onClick={back}>Back to previous milestone</button>
      <p>Direct prerequisites</p>
      {neighbours.before.length ? neighbours.before.map(id => <button type="button" key={id} onClick={() => navigate(id)}>{label(id)}</button>) : <p>None</p>}
      <p>Direct dependants</p>
      {neighbours.after.length ? neighbours.after.map(id => <button type="button" key={id} onClick={() => navigate(id)}>{label(id)}</button>) : <p>None</p>}
    </nav>}
    {invalid && <p role="alert">The saved dependency graph could not be verified. Refresh the goal before changing its plan.</p>}
    {impact && (impact.length ? <ul>{impact.map((item) => <li key={item.stepId}>
      <strong>{label(item.stepId)}</strong> · {item.direct ? "Direct dependency" : "Indirect dependency"}
      <p>Dependency path: {item.path.map((id, index) => <span key={id}>{index > 0 && " → "}
        <button type="button" onClick={() => navigate(id)}>{label(id)}</button></span>)}</p>
    </li>)}</ul> : <p role="status">No other milestone explicitly depends on this milestone.</p>)}
    {impact && <section aria-label="Planned evidence handoff">
      <h5>Evidence supplied to this milestone</h5>
      <p className="muted">The bounded handoff includes accepted direct and transitive prerequisites and the latest three earlier milestones. Evidence integrity is checked again before dispatch.</p>
      {handoff.length ? <ul>{handoff.map((item) => <li key={item.stepId}><button type="button" onClick={() => navigate(item.stepId)}>{label(item.stepId)}</button> · {item.relation === "recent" ? "Recent milestone" : `${item.relation} prerequisite`}</li>)}</ul>
        : <p>No earlier milestones are included.</p>}
    </section>}
    <small>This view changes no milestones, starts no tasks and grants no permission.</small>
  </section>;
}
