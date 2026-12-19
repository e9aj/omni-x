import { useState } from "react";
import { confirmWorkspaceRename, confirmWorkspaceUpdate, reviewWorkspaceRename, reviewWorkspaceUpdate, type WorkspacePreferences, type WorkspaceRenameReview, type WorkspaceUpdateReview } from "./workspace-profile-update";

export function WorkspaceProfileUpdate({ id, current, onSaved }: { id: string; current: WorkspacePreferences; onSaved: () => void }) {
  const [review, setReview] = useState<WorkspaceUpdateReview | null>(null);
  const [error, setError] = useState("");
  const [renaming, setRenaming] = useState(false);
  const [name, setName] = useState("");
  const [renameReview, setRenameReview] = useState<WorkspaceRenameReview | null>(null);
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
  function prepareRename() {
    setError("");
    try { setRenameReview(reviewWorkspaceRename(localStorage, id, name)); }
    catch (cause) { setRenameReview(null); setError(cause instanceof Error ? cause.message : "The rename could not be reviewed."); }
  }
  function confirmRename() {
    if (!renameReview) return;
    try { confirmWorkspaceRename(localStorage, renameReview, name); setRenameReview(null); setRenaming(false); setName(""); setError(""); onSaved(); }
    catch (cause) { setRenameReview(null); setError(cause instanceof Error ? cause.message : "The rename could not be confirmed."); }
  }
  return <div><button type="button" onClick={prepare}>Review current preference changes</button>
    {review && <section className="candidate" aria-label="Review saved preference update"><h4>Update “{review.before.name}”</h4>
      <p className="muted">Only appearance, layout, communication and reasoning preferences change. Provider, model, references and permissions remain as saved. Nothing runs.</p>
      {review.changes.length ? <dl>{review.changes.map((change) => <div key={change.label}><dt>{change.label}</dt><dd>{change.before} → {change.after}</dd></div>)}</dl> : <p>No preference changes found.</p>}
      <button type="button" disabled={!review.changes.length} onClick={confirm}>Confirm preference update</button>
      <button type="button" onClick={() => { setReview(null); setError(""); }}>Cancel update</button>
    </section>}
    <button type="button" onClick={() => { setRenaming(!renaming); setRenameReview(null); setName(""); setError(""); }}>{renaming ? "Cancel rename" : "Rename profile"}</button>
    {renaming && <section className="candidate" aria-label="Rename saved profile">
      <label>New profile name<input value={name} maxLength={50} onChange={(event) => { setName(event.target.value); setRenameReview(null); }} /></label>
      <button type="button" onClick={prepareRename}>Review rename</button>
      {renameReview && <><p>Rename “{renameReview.before}” to “{renameReview.after}”. Saved preferences and references stay unchanged.</p>
        <button type="button" onClick={confirmRename}>Confirm rename</button></>}
    </section>}
    {error && <p role="alert">{error}</p>}
  </div>;
}
