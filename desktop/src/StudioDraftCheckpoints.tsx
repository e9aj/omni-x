import { useState } from "react";
import { applyStudioDraftRestore, captureStudioDraft, reviewStudioDraftRestore, STUDIO_DRAFT_CHECKPOINT_LIMIT,
  type StudioDraftCheckpoint, type StudioDraftRestoreReview, type StudioDraftSnapshot } from "./studio-draft-checkpoints";

export function StudioDraftCheckpoints({ draft, disabled, onRestore }: {
  draft: StudioDraftSnapshot; disabled: boolean; onRestore: (draft: StudioDraftSnapshot) => void;
}) {
  const [history, setHistory] = useState<StudioDraftCheckpoint[]>([]);
  const [review, setReview] = useState<StudioDraftRestoreReview>();
  const [notice, setNotice] = useState("");
  const matching = history.filter(item => item.draft.origin === draft.origin && item.draft.sourcePath === draft.sourcePath);
  const current = !!review && JSON.stringify(review.current) === JSON.stringify(draft);
  function capture() {
    if (disabled) return;
    try { setHistory(captureStudioDraft(history, draft)); setReview(undefined); setNotice("Checkpoint held in this Studio view only."); }
    catch (error) { setNotice(String(error)); }
  }
  function inspect(id: number) {
    if (disabled) return;
    try { setReview(reviewStudioDraftRestore(history, id, draft)); setNotice("Compare the current and previous drafts before restoring."); }
    catch (error) { setReview(undefined); setNotice(String(error)); }
  }
  function restore() {
    if (disabled || !review || !current) return;
    try {
      const result = applyStudioDraftRestore(history, review, draft);
      setHistory(result.history); onRestore(result.draft); setReview(undefined);
      setNotice("Checkpoint restored. The previous editor draft is held in this view. No Brain note was changed.");
    } catch (error) { setReview(undefined); setNotice(String(error)); }
  }
  return <details className="candidate">
    <summary>Review and recover Studio draft checkpoints</summary>
    <p>Hold up to {STUDIO_DRAFT_CHECKPOINT_LIMIT} title and body snapshots in this Studio view. Checkpoints may contain private text and disappear when you leave Studio. They do not include the destination path or change saved Brain notes.</p>
    <fieldset disabled={disabled}><legend>Local draft checkpoints</legend>
      <button type="button" onClick={capture}>Hold current draft</button>
      <p>{history.length} of {STUDIO_DRAFT_CHECKPOINT_LIMIT} checkpoints held. {history.length > matching.length && "Checkpoints from other sources cannot be restored here."}</p>
      <ul>{history.map(item => <li key={item.id}>Checkpoint {item.id} · {item.draft.title || "Untitled"}
        {matching.includes(item) && <button type="button" onClick={() => inspect(item.id)}>Review checkpoint {item.id}</button>}
        <button type="button" onClick={() => { setHistory(history.filter(entry => entry.id !== item.id)); setReview(undefined); setNotice("Checkpoint removed from this view."); }}>Remove checkpoint {item.id}</button>
      </li>)}</ul>
      {review && !current && <p role="alert">The editor changed. Review the checkpoint again.</p>}
      {review && current && <section aria-label="Exact Studio checkpoint comparison">
        <h4>Current draft · {review.current.title || "Untitled"}</h4>
        <label>Current body<textarea className="document-preview" readOnly value={review.current.content} /></label>
        <h4>Checkpoint {review.id} · {review.previous.title || "Untitled"}</h4>
        <label>Previous body<textarea className="document-preview" readOnly value={review.previous.content} /></label>
        <p>Restoring first holds the current draft. A free checkpoint slot is required unless the current draft is already held.</p>
        <button type="button" onClick={restore}>Restore reviewed title and body</button>
        <button type="button" onClick={() => setReview(undefined)}>Discard comparison</button>
      </section>}
    </fieldset>
    {notice && <p role="status">{notice}</p>}
  </details>;
}
