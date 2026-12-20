import { useEffect, useState } from "react";
import { compareVoiceTranscripts, mergeVoiceTranscript, type TranscriptMerge } from "./voice-transcript-merge";
import { confirmVoiceImportedMerge } from "./voice-import-merge";

export function VoiceImportedTranscriptMerge({ current, imported, disabled, onApply }: {
  current: string; imported: string; disabled: boolean; onApply: (text: string) => boolean;
}) {
  const [review, setReview] = useState<TranscriptMerge>();
  const [selected, setSelected] = useState<number[]>([]);
  const [consent, setConsent] = useState(false);
  const [notice, setNotice] = useState("");
  useEffect(() => { setReview(undefined); setSelected([]); setConsent(false); setNotice(""); }, [current, imported]);
  const fresh = !!review && review.original === current && review.proposed === imported;
  let preview: string | undefined;
  if (review && fresh) {
    try { preview = mergeVoiceTranscript(review, selected, current, imported); } catch { /* Invalid selection. */ }
  }
  function compare() {
    if (disabled) return;
    try {
      setReview(compareVoiceTranscripts(current, imported)); setSelected([]); setConsent(false); setNotice("");
    } catch { setNotice("The transcripts could not be compared within the local limit."); }
  }
  function apply() {
    if (disabled || !review || !fresh || !consent || preview === undefined) return;
    try {
      const exact = confirmVoiceImportedMerge(review, selected, current, imported, preview);
      if (onApply(exact)) { setReview(undefined); setSelected([]); setConsent(false); }
      else setNotice("The current review changed. Compare again.");
    } catch { setConsent(false); setNotice("The merged preview changed. Compare again."); }
  }
  return <details className="candidate">
    <summary>Merge selected imported transcript changes</summary>
    <p>Choose individual line changes from the selected file. The current meeting title stays unchanged. Nothing is sent or saved.</p>
    <button type="button" disabled={disabled || current === imported} onClick={compare}>Compare imported transcript</button>
    {review && fresh && <>
      {review.wholeTextOnly && <p role="note">These texts exceed the line comparison limit. Only whole-text replacement is available.</p>}
      {review.changes.map((change, index) => <article className="candidate" key={index}>
        <label className="checkbox-row"><input type="checkbox" disabled={disabled} checked={selected.includes(index)} onChange={(event) => {
          const checked = event.target.checked;
          setSelected((prior) => checked ? [...prior, index] : prior.filter((item) => item !== index)); setConsent(false);
        }} /> Use imported change {index + 1}</label>
        <small>Current text</small><pre>{change.before || "(empty)"}</pre>
        <small>Imported text</small><pre>{change.after || "(empty)"}</pre>
      </article>)}
      {preview !== undefined && selected.length > 0 && <>
        <label>Exact merged transcript<textarea className="document-preview" readOnly value={preview} /></label>
        <label className="checkbox-row"><input type="checkbox" checked={consent} disabled={disabled} onChange={(event) => setConsent(event.target.checked)} /> I reviewed the exact merged text.</label>
        <button type="button" disabled={disabled || !consent || preview === current} onClick={apply}>Apply reviewed transcript changes</button>
      </>}
      <button type="button" onClick={() => { setReview(undefined); setSelected([]); setConsent(false); }}>Discard comparison</button>
    </>}
    {notice && <p role="status">{notice}</p>}
  </details>;
}
