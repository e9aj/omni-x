import { useState } from "react";
import { compareRecoveredScreenText, mergeRecoveredScreenText, type ScreenRecoveredMerge } from "./screen-recovered-merge";

export default function ScreenRecoveredMergeReview({ baseline, current, disabled, onApply }: {
  baseline: string; current: string; disabled: boolean; onApply: (text: string) => void;
}) {
  const [review, setReview] = useState<ScreenRecoveredMerge | null>(null);
  const [selected, setSelected] = useState<number[]>([]);
  const [preview, setPreview] = useState<string | null>(null);
  const [consent, setConsent] = useState(false);
  const [page, setPage] = useState(0);
  const [notice, setNotice] = useState("");
  const fresh = review && review.baseline === baseline && review.current === current ? review : null;
  function compare() {
    if (disabled) return;
    try {
      setReview(compareRecoveredScreenText(baseline, current)); setSelected([]); setPreview(null); setConsent(false); setPage(0);
      setNotice("Select the current text changes to carry into the recovered draft.");
    } catch (error) { setReview(null); setNotice(error instanceof Error ? error.message : "Comparison unavailable."); }
  }
  function prepare() {
    if (disabled || !fresh) return;
    try { setPreview(mergeRecoveredScreenText(fresh, baseline, current, selected)); setConsent(false); setNotice("Review the exact merged draft."); }
    catch (error) { setPreview(null); setConsent(false); setNotice(error instanceof Error ? error.message : "Merge unavailable."); }
  }
  function apply() {
    if (disabled || !fresh || !consent || preview === null) return;
    try {
      const exact = mergeRecoveredScreenText(fresh, baseline, current, selected);
      if (exact !== preview) throw new Error();
      onApply(exact); setReview(null); setSelected([]); setPreview(null); setConsent(false);
      setNotice("Selected changes applied to the recovered draft only. Use temporary text history to review earlier edits.");
    } catch { setPreview(null); setConsent(false); setNotice("The text changed. Compare again before applying."); }
  }
  const pageSize = 15;
  return <section className="candidate" aria-label="Merge current text into recovered draft">
    <h4>Carry current changes into the recovered draft</h4>
    <p className="muted">Select complete changed passages from the current reviewed text. The current screenshot review remains unchanged. Nothing is saved or sent.</p>
    <button type="button" disabled={disabled || !baseline.trim() || !current.trim()} onClick={compare}>Compare for local merge</button>
    {review && !fresh && <p role="alert">The text changed. Compare again before merging.</p>}
    {fresh && <>
      {!fresh.blocks.length && <p>The text snapshots are identical.</p>}
      {fresh.blocks.length > 0 && <fieldset disabled={disabled}><legend>Changed passages · {selected.length} selected</legend>
        {fresh.blocks.slice(page * pageSize, (page + 1) * pageSize).map((block, offset) => {
          const index = page * pageSize + offset;
          return <article className="candidate" key={index}><label className="checkbox-row"><input type="checkbox" checked={selected.includes(index)} onChange={event => {
            const checked = event.target.checked;
            setSelected(items => checked ? [...items, index] : items.filter(i => i !== index)); setPreview(null); setConsent(false);
          }} /> Use current change {index + 1}</label>
            <small>Recovered draft</small><pre>{block.before || "(empty)"}</pre>
            <small>Current reviewed text</small><pre>{block.after || "(empty)"}</pre></article>;
        })}
        {fresh.blocks.length > pageSize && <div><button type="button" disabled={page === 0} onClick={() => setPage(page - 1)}>Previous passages</button>
          <span> Page {page + 1} of {Math.ceil(fresh.blocks.length / pageSize)} </span>
          <button type="button" disabled={(page + 1) * pageSize >= fresh.blocks.length} onClick={() => setPage(page + 1)}>Next passages</button></div>}
        <button type="button" disabled={!selected.length} onClick={prepare}>Preview merged recovered draft</button>
      </fieldset>}
      {preview !== null && <><label>Exact merged recovered text<textarea className="document-preview" readOnly value={preview} /></label>
        <label className="checkbox-row"><input type="checkbox" disabled={disabled} checked={consent} onChange={e => setConsent(e.target.checked)} /> I reviewed the exact merged text</label>
        <button type="button" disabled={disabled || !consent} onClick={apply}>Apply to recovered draft</button></>}
      <button type="button" disabled={disabled} onClick={() => { setReview(null); setSelected([]); setPreview(null); setConsent(false); setNotice("Merge review discarded."); }}>Discard merge review</button>
    </>}
    <p role="status">{notice}</p>
  </section>;
}
