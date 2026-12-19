import { useState } from "react";
import { confirmWorkspaceUpdate, reviewWorkspaceUpdate, type WorkspacePreferences, type WorkspaceUpdateReview } from "./workspace-profile-update";

export function WorkspaceProfileUpdate({ id, current, onSaved }: { id: string; current: WorkspacePreferences; onSaved: () => void }) {
  const [review, setReview] = useState<WorkspaceUpdateReview | null>(null);
  const [error, setError] = useState("");
  function prepare() {
    setError("");
    try { setReview(reviewWorkspaceUpdate(localStorage, id, current)); }
    catch { setReview(null); setError("The saved profile could not be verified. Reload and try again."); }
  }
  function confirm() {
    if (!review) return;
    try { confirmWorkspaceUpdate(localStorage, review, current); setReview(null); setError(""); onSaved(); }
    catch (cause) { setReview(null); setError(cause instanceof Error ? cause.message : "The update could not be confirmed."); }
  }
  return <div><button type="button" onClick={prepare}>Review current preference changes</button>
    {review && <section className="candidate" aria-label="Review saved preference update"><h4>Update “{review.before.name}”</h4>
      <p className="muted">Only appearance, layout, communication and reasoning preferences change. Provider, model, references and permissions remain as saved. Nothing runs.</p>
      {review.changes.length ? <dl>{review.changes.map((change) => <div key={change.label}><dt>{change.label}</dt><dd>{change.before} → {change.after}</dd></div>)}</dl> : <p>No preference changes found.</p>}
      <button type="button" disabled={!review.changes.length} onClick={confirm}>Confirm preference update</button>
      <button type="button" onClick={() => { setReview(null); setError(""); }}>Cancel update</button>
    </section>}
    {error && <p role="alert">{error}</p>}
  </div>;
}
