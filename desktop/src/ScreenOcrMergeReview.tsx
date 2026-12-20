import { useState } from "react";
import { compareRecoveredScreenText, mergeRecoveredScreenText, type ScreenRecoveredMerge } from "./screen-recovered-merge";
import type { ScreenOcrSelection } from "./screen-ocr-preview";

/** Select OCR changes while retaining owner edits and redactions elsewhere. */
export default function ScreenOcrMergeReview({ source, proposed, disabled, onApply }: {
  source: string; proposed: string; disabled: boolean; onApply: (selection: ScreenOcrSelection) => void;
}) {
  const [review, setReview] = useState<ScreenRecoveredMerge>();
  const [selected, setSelected] = useState<number[]>([]);
  const [page, setPage] = useState(0);
  const [preview, setPreview] = useState<ScreenOcrSelection>();
  const [consent, setConsent] = useState(false);
  const [notice, setNotice] = useState("");
  const fresh = review?.baseline === source && review.current === proposed ? review : undefined;
  function clearPreview() { setPreview(undefined); setConsent(false); }
  function compare() {
    if (disabled) return;
    try {
      setReview(compareRecoveredScreenText(source, proposed)); setSelected([]); setPage(0); clearPreview();
      setNotice("Choose only OCR changes you want to carry into the current review.");
    } catch (error) { setReview(undefined); clearPreview(); setNotice(error instanceof Error ? error.message : "Comparison unavailable."); }
  }
  function prepare() {
    if (disabled || !fresh) return;
    try {
      const text = mergeRecoveredScreenText(fresh, source, proposed, selected);
      setPreview({ indices: [...selected], text }); setConsent(false); setNotice("Review the exact merged text for private details.");
    } catch (error) { clearPreview(); setNotice(error instanceof Error ? error.message : "Merge unavailable."); }
  }
  function apply() {
    if (disabled || !fresh || !preview || !consent) return;
    try {
      if (mergeRecoveredScreenText(fresh, source, proposed, selected) !== preview.text ||
          JSON.stringify(preview.indices) !== JSON.stringify(selected)) throw new Error();
      onApply(preview); setReview(undefined); setSelected([]); clearPreview(); setNotice("Selected OCR changes requested locally.");
    } catch { clearPreview(); setNotice("The text changed. Compare again."); }
  }
  const pageSize = 15;
  return <details className="candidate">
    <summary>Merge selected OCR changes</summary>
    <p className="muted">Keep existing edits and redactions outside selected changed passages. OCR may contain private details. Nothing is saved or sent.</p>
    <button type="button" disabled={disabled} onClick={compare}>Compare current text with OCR</button>
    {review && !fresh && <p role="alert">The text changed. Compare again.</p>}
    {fresh && <>
      {!fresh.blocks.length && <p>The reviewed text matches the OCR result.</p>}
      {fresh.blocks.length > 0 && <fieldset disabled={disabled}><legend>OCR changes · {selected.length} selected</legend>
        {fresh.blocks.slice(page * pageSize, (page + 1) * pageSize).map((block, offset) => {
          const index = page * pageSize + offset;
          return <article className="candidate" key={index}>
            <label className="checkbox-row"><input type="checkbox" checked={selected.includes(index)} onChange={event => {
              const checked = event.target.checked;
              setSelected(previous => checked ? [...previous, index] : previous.filter(item => item !== index)); clearPreview();
            }} /> Use OCR change {index + 1}</label>
            <small>Current reviewed text</small><pre>{block.before || "(empty)"}</pre>
            <small>Local OCR text</small><pre>{block.after || "(empty)"}</pre>
          </article>;
        })}
        {fresh.blocks.length > pageSize && <div><button type="button" disabled={!page} onClick={() => setPage(page - 1)}>Previous changes</button>
          <span> Page {page + 1} of {Math.ceil(fresh.blocks.length / pageSize)} </span>
          <button type="button" disabled={(page + 1) * pageSize >= fresh.blocks.length} onClick={() => setPage(page + 1)}>Next changes</button></div>}
        <button type="button" disabled={!selected.length} onClick={prepare}>Preview merged OCR text</button>
      </fieldset>}
      {preview && <><label>Exact merged text<textarea className="document-preview" readOnly value={preview.text} /></label>
        <label className="checkbox-row"><input type="checkbox" disabled={disabled} checked={consent} onChange={event => setConsent(event.target.checked)} /> I reviewed this text for private details.</label>
        <button type="button" disabled={disabled || !consent} onClick={apply}>Apply reviewed OCR changes</button></>}
      <button type="button" disabled={disabled} onClick={() => { setReview(undefined); setSelected([]); clearPreview(); setNotice("Comparison discarded."); }}>Discard OCR comparison</button>
    </>}
    {notice && <p role="status">{notice}</p>}
  </details>;
}
