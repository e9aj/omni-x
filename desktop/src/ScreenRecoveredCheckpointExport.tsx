import { useEffect, useRef, useState } from "react";
import type { RecoveredScreenDraft } from "./screen-recovered-draft";
import { saveReviewedJson } from "./save-reviewed-json";
import { confirmRecoveredCheckpointExport, prepareRecoveredCheckpointExport, recoveredCheckpointExportMatches,
  type RecoveredCheckpointExport } from "./screen-recovered-checkpoint-export";

export default function ScreenRecoveredCheckpointExport({ draft, disabled }: { draft: RecoveredScreenDraft; disabled: boolean }) {
  const [review, setReview] = useState<RecoveredCheckpointExport | null>(null);
  const [consent, setConsent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const generation = useRef(0);
  const saveInFlight = useRef(false);
  const latest = useRef({ draft, disabled });
  latest.current = { draft, disabled };
  useEffect(() => () => { generation.current++; }, []);
  const current = review && recoveredCheckpointExportMatches(review, draft) ? review : null;

  async function preview() {
    if (disabled || busy) return;
    const ticket = ++generation.current, snapshot = draft;
    setBusy(true); setReview(null); setConsent(false); setNotice("");
    try {
      const result = await prepareRecoveredCheckpointExport(snapshot);
      if (ticket !== generation.current || latest.current.disabled || !recoveredCheckpointExportMatches(result, latest.current.draft)) return;
      setReview(result); setNotice("Review the exact checkpoint text and fingerprint before saving.");
    } catch (error) { if (ticket === generation.current) setNotice(error instanceof Error ? error.message : "Checkpoint preview unavailable."); }
    finally { if (ticket === generation.current) setBusy(false); }
  }

  async function saveCheckpoint() {
    if (disabled || busy || saveInFlight.current || !current || !consent) return;
    const ticket = ++generation.current, selected = current;
    saveInFlight.current = true;
    setBusy(true); setNotice("");
    try {
      const json = await confirmRecoveredCheckpointExport(selected, draft);
      if (ticket !== generation.current || latest.current.disabled || !recoveredCheckpointExportMatches(selected, latest.current.draft)) return;
      const saved = await saveReviewedJson("screen-checkpoint", json);
      if (ticket !== generation.current) return;
      if (saved) setReview(null);
      setNotice(saved ? "The reviewed checkpoint was saved to a new local file. No image or edit history was included." : "Checkpoint save cancelled. Nothing was written.");
    } catch (error) {
      if (ticket === generation.current) { setReview(null); setNotice(error instanceof Error ? error.message : "Checkpoint save could not be confirmed."); }
    } finally {
      saveInFlight.current = false;
      if (ticket === generation.current) { setBusy(false); setConsent(false); }
    }
  }

  return <details className="candidate">
    <summary>Save a new checkpoint of the recovered text</summary>
    <p>Only the current edited text and its recomputed fingerprint are included. The image and temporary edit history are excluded. The file is unencrypted and its origin remains unverified.</p>
    <fieldset disabled={disabled || busy}><legend>Recovered text checkpoint</legend>
      <button type="button" disabled={!draft.text.trim()} onClick={() => void preview()}>Preview new checkpoint</button>
      {review && !current && <p role="alert">The recovered text changed. Preview a new checkpoint.</p>}
      {current && <>
        <label>Exact checkpoint JSON<textarea className="document-preview" readOnly value={current.json} /></label>
        <label className="checkbox-row"><input type="checkbox" checked={consent} onChange={event => setConsent(event.target.checked)} /> I reviewed the entire unencrypted checkpoint for private details</label>
        <button type="button" disabled={!consent} onClick={() => void saveCheckpoint()}>Save reviewed checkpoint</button>
        <button type="button" onClick={() => { setReview(null); setConsent(false); setNotice("Checkpoint preview discarded."); }}>Discard checkpoint preview</button>
      </>}
    </fieldset>
    {notice && <p role="status">{notice}</p>}
  </details>;
}
