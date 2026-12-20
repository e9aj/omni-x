import { useState } from "react";
import { applyStudioDraftRestore, captureStudioDraft, reviewStudioDraftRestore, STUDIO_DRAFT_CHECKPOINT_LIMIT,
  type StudioDraftCheckpoint, type StudioDraftRestoreReview, type StudioDraftSnapshot } from "./studio-draft-checkpoints";
import { restoreStudioDraftRanges, studioCheckpointBodyChanges } from "./studio-checkpoint-selection";

export function StudioDraftCheckpoints({ draft, disabled, onRestore }: {
  draft: StudioDraftSnapshot; disabled: boolean; onRestore: (draft: StudioDraftSnapshot) => void;
}) {
  const [history, setHistory] = useState<StudioDraftCheckpoint[]>([]);
  const [review, setReview] = useState<StudioDraftRestoreReview>();
  const [notice, setNotice] = useState("");
  const [selected, setSelected] = useState<number[]>([]);
  const [selectionPreview, setSelectionPreview] = useState<{ review: StudioDraftRestoreReview; indices: string; content: string }>();
  const [changePage, setChangePage] = useState(0);
  const matching = history.filter(item => item.draft.origin === draft.origin && item.draft.sourcePath === draft.sourcePath);
  const current = !!review && JSON.stringify(review.current) === JSON.stringify(draft);
  const changes = review && current ? studioCheckpointBodyChanges(review) : [];
  const preview = selectionPreview && selectionPreview.review === review && selectionPreview.indices === JSON.stringify(selected) && current ? selectionPreview : undefined;
  function clearSelection() { setSelected([]); setSelectionPreview(undefined); setChangePage(0); }
  function capture() {
    if (disabled) return;
    try { setHistory(captureStudioDraft(history, draft)); setReview(undefined); setNotice("Checkpoint held in this Studio view only."); }
    catch (error) { setNotice(String(error)); }
  }
  function inspect(id: number) {
    if (disabled) return;
    clearSelection();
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
  function previewSelection() {
    if (disabled || !review || !current) return;
    try {
      const result = restoreStudioDraftRanges(history, review, draft, selected);
      setSelectionPreview({ review, indices: JSON.stringify(selected), content: result.draft.content });
      setNotice("Review the selected body changes before applying them.");
    } catch (error) { setSelectionPreview(undefined); setNotice(String(error)); }
  }
  function applySelection() {
    if (disabled || !review || !preview || !current) return;
    try {
      const result = restoreStudioDraftRanges(history, review, draft, selected);
      if (result.draft.content !== preview.content) throw new Error("The selected draft changed.");
      setHistory(result.history); onRestore(result.draft); setReview(undefined); clearSelection();
      setNotice("Selected body changes restored. The previous editor draft is held locally.");
    } catch (error) { setSelectionPreview(undefined); setNotice(String(error)); }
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
        {changes.length > 0 && <section aria-label="Restore selected body changes">
          <h4>Restore selected body changes</h4><p>Keep the current title and choose previous body ranges. Large comparisons may group changes.</p>
          {changes.slice(changePage * 10, changePage * 10 + 10).map((change, offset) => {
            const index = changePage * 10 + offset;
            return <label className="checkbox-row" key={index}><input type="checkbox" checked={selected.includes(index)} onChange={event => {
              const checked = event.target.checked; setSelected(items => checked ? [...items, index] : items.filter(item => item !== index)); setSelectionPreview(undefined);
            }} /> Restore previous lines {change.originalStart + 1}–{change.originalEnd} in place of current lines {change.existingStart + 1}–{change.existingEnd}</label>;
          })}
          {changes.length > 10 && <div><button type="button" disabled={!changePage} onClick={() => setChangePage(changePage - 1)}>Previous changes</button>
            <span> Page {changePage + 1} of {Math.ceil(changes.length / 10)} </span>
            <button type="button" disabled={(changePage + 1) * 10 >= changes.length} onClick={() => setChangePage(changePage + 1)}>Next changes</button></div>}
          <button type="button" disabled={!selected.length} onClick={previewSelection}>Preview selected restoration</button>
          {preview && <><label>Exact combined body<textarea className="document-preview" readOnly value={preview.content} /></label>
            <button type="button" onClick={applySelection}>Apply reviewed body changes</button></>}
          <button type="button" disabled={!selected.length} onClick={clearSelection}>Clear selected changes</button>
        </section>}
        <button type="button" onClick={() => setReview(undefined)}>Discard comparison</button>
      </section>}
    </fieldset>
    {notice && <p role="status">{notice}</p>}
  </details>;
}
