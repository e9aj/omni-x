import { useEffect, useState } from "react";
import type { ScreenTextHistory } from "./screen-text-history";
import { currentScreenTextHistoryReview, previewScreenTextHistory, type ScreenTextHistoryReview as Review } from "./screen-text-history-review";
import { compareScreenText, type ScreenTextComparison } from "./screen-text-comparison";

export default function ScreenTextHistoryReview({ history, revision, text, disabled, onRestore }: {
  history: ScreenTextHistory | null; revision: number; text: string; disabled: boolean; onRestore: (review: Review) => boolean;
}) {
  const [choice, setChoice] = useState("");
  const [review, setReview] = useState<Review | null>(null);
  const [notice, setNotice] = useState("");
  // Drop the preview's copy of earlier private text when history is cleared or
  // the reviewed draft changes. Returning null alone retains component state.
  useEffect(() => {
    setChoice(""); setReview(null); setComparison(null); setPage(0); setNotice("");
  }, [history, revision, text]);
  const [comparison, setComparison] = useState<ScreenTextComparison | null>(null);
  const [page, setPage] = useState(0);
  const available = history?.revision === revision && history.current === text ? history : null;
  const current = currentScreenTextHistoryReview(review, available, revision, text);
  if (!available || (!available.past.length && !available.future.length)) return null;
  function preview() {
    if (disabled || !choice) return;
    const [direction, count] = choice.split(":");
    if (direction !== "undo" && direction !== "redo") return;
    try {
      setReview(previewScreenTextHistory(available, revision, text, direction, Number(count)));
      setComparison(null); setPage(0);
      setNotice("Inspect the selected text before restoring it. It may contain private information.");
    } catch (error) { setReview(null); setNotice(String(error)); }
  }
  return <details className="candidate">
    <summary>Review temporary text revisions</summary>
    <p className="muted">Choose a revision to inspect before restoring it. Earlier text may contain private information. The screenshot and saved or staged copies remain unchanged.</p>
    <fieldset disabled={disabled}>
      <legend>Temporary revision</legend>
      <label>Revision<select value={choice} onChange={(event) => { setChoice(event.target.value); setReview(null); setComparison(null); setPage(0); setNotice(""); }}>
        <option value="">Choose a revision</option>
        {available.past.map((_, index) => <option key={index} value={`undo:${index + 1}`}>{index + 1} {index ? "changes" : "change"} earlier</option>)}
        {available.future.map((_, index) => <option key={index} value={`redo:${index + 1}`}>{index + 1} {index ? "changes" : "change"} ahead</option>)}
      </select></label>
      <button type="button" disabled={!choice} onClick={preview}>Preview selected revision</button>
      {current && <><label>Exact selected revision<textarea className="document-preview" readOnly value={current.target} /></label>
        <button type="button" onClick={() => {
          try { setComparison(compareScreenText(current!.target, text)); setPage(0); setNotice(""); }
          catch (error) { setComparison(null); setNotice(String(error)); }
        }}>Compare revision with current text</button>
        <button type="button" onClick={() => {
          if (!disabled && current && onRestore(current)) { setReview(null); setComparison(null); setChoice(""); setNotice("Revision restored to the local text review."); }
        }}>Restore reviewed revision</button>
        <button type="button" onClick={() => { setReview(null); setComparison(null); setNotice("Preview discarded."); }}>Discard revision preview</button></>}
      {current && comparison && comparison.baseline === current.target && comparison.current === text && <section aria-label="Revision differences">
        <p>{comparison.unchanged} unchanged lines · {comparison.changes.length} changed lines</p>
        <ul>{comparison.changes.slice(page * 40, (page + 1) * 40).map((change, index) =>
          <li key={page * 40 + index}>{change.kind === "added" ? "Current" : "Revision"} line {change.line} · {change.kind}: {change.text}</li>)}</ul>
        <button type="button" disabled={page === 0} onClick={() => setPage(page - 1)}>Previous differences</button>
        <button type="button" disabled={(page + 1) * 40 >= comparison.changes.length} onClick={() => setPage(page + 1)}>Next differences</button>
      </section>}
    </fieldset>
    {notice && <p role="status">{notice}</p>}
  </details>;
}
