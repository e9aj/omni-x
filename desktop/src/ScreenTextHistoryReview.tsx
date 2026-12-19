import { useState } from "react";
import type { ScreenTextHistory } from "./screen-text-history";
import { previewScreenTextHistory, type ScreenTextHistoryReview as Review } from "./screen-text-history-review";

export default function ScreenTextHistoryReview({ history, revision, text, disabled, onRestore }: {
  history: ScreenTextHistory | null; revision: number; text: string; disabled: boolean; onRestore: (review: Review) => boolean;
}) {
  const [choice, setChoice] = useState("");
  const [review, setReview] = useState<Review | null>(null);
  const [notice, setNotice] = useState("");
  const available = history?.revision === revision && history.current === text ? history : null;
  let current: Review | null = null;
  if (review && available) {
    try {
      const fresh = previewScreenTextHistory(available, revision, text, review.direction, review.steps);
      if (fresh.revision === review.revision && fresh.current === review.current && fresh.target === review.target) current = review;
    } catch { /* A stale preview cannot be restored. */ }
  }
  if (!available || (!available.past.length && !available.future.length)) return null;
  function preview() {
    if (disabled || !choice) return;
    const [direction, count] = choice.split(":");
    if (direction !== "undo" && direction !== "redo") return;
    try {
      setReview(previewScreenTextHistory(available, revision, text, direction, Number(count)));
      setNotice("Inspect the selected text before restoring it. It may contain private information.");
    } catch (error) { setReview(null); setNotice(String(error)); }
  }
  return <details className="candidate">
    <summary>Review temporary text revisions</summary>
    <p className="muted">Choose a revision to inspect before restoring it. Earlier text may contain private information. The screenshot and saved or staged copies remain unchanged.</p>
    <fieldset disabled={disabled}>
      <legend>Temporary revision</legend>
      <label>Revision<select value={choice} onChange={(event) => { setChoice(event.target.value); setReview(null); setNotice(""); }}>
        <option value="">Choose a revision</option>
        {available.past.map((_, index) => <option key={index} value={`undo:${index + 1}`}>{index + 1} {index ? "changes" : "change"} earlier</option>)}
        {available.future.map((_, index) => <option key={index} value={`redo:${index + 1}`}>{index + 1} {index ? "changes" : "change"} ahead</option>)}
      </select></label>
      <button type="button" disabled={!choice} onClick={preview}>Preview selected revision</button>
      {current && <><label>Exact selected revision<textarea className="document-preview" readOnly value={current.target} /></label>
        <button type="button" onClick={() => {
          if (!disabled && current && onRestore(current)) { setReview(null); setChoice(""); setNotice("Revision restored to the local text review."); }
        }}>Restore reviewed revision</button>
        <button type="button" onClick={() => { setReview(null); setNotice("Preview discarded."); }}>Discard revision preview</button></>}
    </fieldset>
    {notice && <p role="status">{notice}</p>}
  </details>;
}
