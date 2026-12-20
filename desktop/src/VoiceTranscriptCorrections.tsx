import { useState } from "react";
import { applyTranscriptCorrection, prepareTranscriptCorrection, TRANSCRIPT_CORRECTION_LIMIT, type TranscriptCorrection } from "./voice-transcript-corrections";

export function VoiceTranscriptCorrections({ transcript, disabled, onApply }: {
  transcript: string; disabled: boolean; onApply: (text: string) => void;
}) {
  const [search, setSearch] = useState("");
  const [replacement, setReplacement] = useState("");
  const [review, setReview] = useState<TranscriptCorrection>();
  const [selected, setSelected] = useState<number[]>([]);
  const [confirmed, setConfirmed] = useState(false);
  const [undo, setUndo] = useState<{ before: string; after: string }>();
  const [notice, setNotice] = useState("");
  const fresh = !!review && review.source === transcript && review.search === search && review.replacement === replacement;
  let result: string | undefined;
  if (review && fresh && selected.length) {
    try { result = applyTranscriptCorrection(review, selected, transcript, search, replacement); } catch { /* Selection is outside the local limits. */ }
  }
  function clear() { setReview(undefined); setSelected([]); setConfirmed(false); setNotice(""); }
  function find() {
    clear();
    try {
      const next = prepareTranscriptCorrection(transcript, search, replacement);
      setReview(next); setNotice(next.matches.length ? "Select the exact occurrences to correct." : "No exact matches found.");
    } catch (error) { setNotice(error instanceof Error ? error.message : "Could not find matches."); }
  }
  function apply() {
    if (disabled || !review || !fresh || !confirmed || result === undefined || result === transcript) return;
    try {
      const exact = applyTranscriptCorrection(review, selected, transcript, search, replacement);
      if (undo && !window.confirm("Replace the previous in-memory undo checkpoint with this correction?")) return;
      setUndo({ before: transcript, after: exact }); onApply(exact); clear();
      setNotice("Corrections applied locally. Existing meeting reviews may need checking again. Nothing was saved or sent.");
    } catch { clear(); setNotice("The transcript changed. Find matches again."); }
  }
  return <details className="candidate">
    <summary>Correct repeated transcript text</summary>
    <p>Find exact, case-sensitive text and choose individual occurrences. Review the full result before applying. Corrections stay in this window until you explicitly save or send.</p>
    <fieldset disabled={disabled || transcript.length > TRANSCRIPT_CORRECTION_LIMIT}>
      <legend>Local transcript corrections</legend>
      <label>Exact text to find<input maxLength={200} value={search} onChange={event => { setSearch(event.target.value); clear(); }} /></label>
      <label>Replacement text (leave empty to remove)<input maxLength={500} value={replacement} onChange={event => { setReplacement(event.target.value); clear(); }} /></label>
      <button type="button" disabled={!search.trim() || search === replacement || !transcript} onClick={find}>Find exact occurrences</button>
      {review && !fresh && <p role="alert">The transcript changed. Find matches again.</p>}
      {review && fresh && <>
        <p>{review.matches.length} exact occurrence(s). Select only the ones to change.</p>
        {review.matches.map((match, index) => <label className="checkbox-row" key={match.start}>
          <input type="checkbox" checked={selected.includes(index)} onChange={event => {
            const checked = event.target.checked;
            setSelected(previous => checked ? [...previous, index] : previous.filter(item => item !== index)); setConfirmed(false);
          }} /> Occurrence {index + 1} at character {match.start + 1} · <q>{match.context}</q>
        </label>)}
        {result !== undefined && <>
          <label>Exact corrected transcript<textarea className="document-preview" readOnly rows={8} value={result} /></label>
          <label className="checkbox-row"><input type="checkbox" checked={confirmed} onChange={event => setConfirmed(event.target.checked)} /> I reviewed the corrected transcript</label>
        </>}
        {selected.length > 0 && result === undefined && <p role="alert">The corrected transcript exceeds the local limit. Select fewer occurrences.</p>}
        <button type="button" disabled={!confirmed || result === undefined || result === transcript} onClick={apply}>Apply reviewed corrections</button>
      </>}
      {review && <button type="button" onClick={clear}>Discard correction preview</button>}
    </fieldset>
    {transcript.length > TRANSCRIPT_CORRECTION_LIMIT && <p role="alert">Transcript corrections support at most 20,000 characters.</p>}
    {undo && <div className="candidate">
      <button type="button" disabled={disabled || transcript !== undo.after} onClick={() => {
        if (disabled || transcript !== undo.after) return;
        onApply(undo.before); setUndo(undefined); clear(); setNotice("Previous transcript restored locally.");
      }}>Undo last correction</button>
      {transcript !== undo.after && <p>Undo is unavailable after further transcript edits.</p>}
      <button type="button" disabled={disabled} onClick={() => setUndo(undefined)}>Forget undo checkpoint</button>
    </div>}
    {notice && <p role="status">{notice}</p>}
  </details>;
}
