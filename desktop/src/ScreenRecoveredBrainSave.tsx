import { useEffect, useRef, useState } from "react";
import type { RecoveredScreenDraft } from "./screen-recovered-draft";
import { prepareRecoveredBrainReview, recoveredBrainReviewMatches, type RecoveredBrainReview } from "./screen-recovered-brain";

export default function ScreenRecoveredBrainSave({ draft, disabled, onSave }: {
  draft: RecoveredScreenDraft; disabled: boolean;
  onSave: (path: string, content: string, isCurrent: () => boolean) => Promise<boolean>;
}) {
  const [path, setPath] = useState("imports/recovered-screenshot.md");
  const [review, setReview] = useState<RecoveredBrainReview>();
  const [consent, setConsent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const live = useRef({ draft, path });
  const mounted = useRef(true);
  live.current = { draft, path };
  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);
  const current = review && recoveredBrainReviewMatches(review, draft, path) ? review : undefined;

  function preview() {
    if (disabled || busy) return;
    setConsent(false); setNotice("");
    try {
      setReview(prepareRecoveredBrainReview(draft, path));
      setNotice("Review the exact note and destination. The image and edit history are excluded.");
    } catch (error) {
      setReview(undefined); setNotice(error instanceof Error ? error.message : "The local note could not be prepared.");
    }
  }
  async function save() {
    if (disabled || busy || !current || !consent) return;
    const selected = current;
    const isCurrent = () => mounted.current && recoveredBrainReviewMatches(selected, live.current.draft, live.current.path);
    if (!isCurrent()) return;
    setBusy(true); setNotice("");
    try {
      const saved = await onSave(selected.path, selected.handoff.payload, isCurrent);
      if (mounted.current) {
        setNotice(saved ? "Created and verified the local Brain note. No image was saved or sent." :
          "The note was not confirmed. Check Screen note recovery before trying again.");
      }
    } catch {
      if (mounted.current) setNotice("The note was not confirmed. Check Screen note recovery before trying again.");
    } finally {
      if (mounted.current) { setBusy(false); setReview(undefined); setConsent(false); }
    }
  }
  return <details className="candidate">
    <summary>Create a Brain note from recovered text</summary>
    <p>Save only the reviewed text as a new local note. The checkpoint’s origin and accuracy remain unverified. Existing notes are never replaced.</p>
    <fieldset disabled={disabled || busy}>
      <legend>Recovered text · local Brain note</legend>
      <label>New relative Markdown path<input maxLength={400} value={path} onChange={event => {
        setPath(event.target.value); setReview(undefined); setConsent(false); setNotice("");
      }} /></label>
      <button type="button" disabled={!draft.text.trim()} onClick={preview}>Preview new Brain note</button>
      {review && !current && <p role="alert">The recovered text or destination changed. Preview the note again.</p>}
      {current && <>
        <p>Destination <strong>{current.path}</strong></p>
        <label>Exact new Brain note<textarea className="document-preview" readOnly value={current.handoff.payload} /></label>
        <label className="checkbox-row"><input type="checkbox" checked={consent} onChange={event => setConsent(event.target.checked)} />
          I reviewed this exact note and approve creating it at the displayed path.</label>
        <button type="button" disabled={!consent} onClick={() => void save()}>{busy ? "Creating and verifying…" : "Create reviewed local note"}</button>
        <button type="button" onClick={() => { setReview(undefined); setConsent(false); setNotice("Preview discarded."); }}>Discard note preview</button>
      </>}
    </fieldset>
    {notice && <p role="status">{notice}</p>}
  </details>;
}
