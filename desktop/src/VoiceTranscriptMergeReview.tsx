import { useRef, useState } from "react";
import { compareVoiceTranscripts, mergeVoiceTranscript, type TranscriptMerge } from "./voice-transcript-merge";
import type { VoiceTranscriptionReview } from "./voice-transcription-review";
import { VoiceTranscriptSegments } from "./VoiceTranscriptSegments";

export function VoiceTranscriptMergeReview({ review, transcript, disabled, onApply, onDiscard }: {
  review: VoiceTranscriptionReview | null; transcript: string; disabled: boolean;
  onApply: (text: string) => void; onDiscard: () => void;
}) {
  const [comparison, setComparison] = useState<TranscriptMerge>();
  const [selected, setSelected] = useState<number[]>([]);
  const [undo, setUndo] = useState<{ before: string; after: string }>();
  const [notice, setNotice] = useState("");
  const [selection, setSelection] = useState<{ review: VoiceTranscriptionReview; indices: number[] | null }>();
  const comparisonReview = useRef<VoiceTranscriptionReview | null>(null);
  const indices = selection?.review === review ? selection.indices : null;
  const proposed = review && indices && review.segments
    ? indices.map(index => review.segments![index].text).join(" ") : review?.text ?? "";
  const fresh = !!comparison && !!review && comparisonReview.current === review &&
    comparison.original === transcript && comparison.proposed === proposed;
  let merged: string | undefined;
  if (comparison && fresh) {
    try { merged = mergeVoiceTranscript(comparison, selected, transcript, proposed); }
    catch { /* The selection exceeds the local limit. */ }
  }
  function compare() {
    if (!review || !proposed || disabled) return;
    try {
      const next = compareVoiceTranscripts(transcript, proposed);
      comparisonReview.current = review;
      setComparison(next); setSelected(next.changes.map((_, i) => i)); setNotice("Review the exact merged text before applying.");
    } catch { setComparison(undefined); setNotice("The transcripts could not be compared. Existing text was preserved."); }
  }
  function apply() {
    if (disabled || !review || !comparison || !fresh || merged === undefined || merged === transcript) return;
    try {
      const exact = mergeVoiceTranscript(comparison, selected, transcript, proposed);
      if (undo && !window.confirm("Replace the previous in-memory undo checkpoint with this one?")) return;
      setUndo({ before: transcript, after: exact }); onApply(exact); onDiscard();
      setComparison(undefined); setSelected([]);
      setNotice("Reviewed transcript applied. You can undo while Voice stays open and the text remains unchanged. Nothing was saved or sent.");
    } catch { setNotice("The review changed. Compare again before applying."); }
  }
  function restore() {
    if (disabled || !undo || transcript !== undo.after) return;
    onApply(undo.before); setUndo(undefined); setComparison(undefined); setSelected([]);
    setNotice("Previous transcript restored in this window. Nothing was saved or sent.");
  }
  return <section aria-label="Compare local transcription">
    {review && <div className="candidate">
      <p>Source: {review.source}. Compare the proposed local transcription with the editable transcript.</p>
      {review.segments?.length ? <VoiceTranscriptSegments segments={review.segments} selected={indices} disabled={disabled}
        onSelect={indices => setSelection({ review, indices })} /> : <p className="muted">Timestamped segments are unavailable for this transcription.</p>}
      <button type="button" disabled={disabled || !proposed} onClick={compare}>{comparison ? "Compare again" : "Compare transcription"}</button>
      {comparison && !fresh && <p role="alert">The transcript or proposal changed. Compare again before applying.</p>}
      {comparison && fresh && <>
        {comparison.wholeTextOnly && <p>These transcripts exceed the line comparison limit. Review the whole-text replacement.</p>}
        {!comparison.changes.length && <p>The texts are identical.</p>}
        {comparison.changes.map((change, index) => <article className="candidate" key={index}>
          <label className="checkbox-row"><input type="checkbox" disabled={disabled} checked={selected.includes(index)} onChange={event => {
            const checked = event.target.checked;
            setSelected(previous => checked ? [...previous, index] : previous.filter(i => i !== index));
          }} /> Use change {index + 1}</label>
          <small>Current text</small><pre>{change.before || "(empty)"}</pre>
          <small>Proposed text</small><pre>{change.after || "(empty)"}</pre>
        </article>)}
        {merged !== undefined ? <label>Exact merged transcript<textarea readOnly rows={6} value={merged} /></label> :
          <p role="alert">The merged transcript exceeds the local limit. Select fewer changes.</p>}
        <button type="button" disabled={disabled || merged === undefined || merged === transcript} onClick={apply}>Apply reviewed changes</button>
      </>}
      <button type="button" disabled={disabled} onClick={() => { setComparison(undefined); setSelected([]); onDiscard(); setNotice("Proposed transcription discarded. Existing text was preserved."); }}>Discard transcription</button>
    </div>}
    {undo && <div className="candidate">
      <button type="button" disabled={disabled || transcript !== undo.after} onClick={restore}>Undo applied transcription</button>
      {transcript !== undo.after && <p>The transcript was edited after applying. Undo is unavailable to protect those edits.</p>}
      <button type="button" disabled={disabled} onClick={() => setUndo(undefined)}>Forget undo checkpoint</button>
    </div>}
    {notice && <p role="status">{notice}</p>}
  </section>;
}
