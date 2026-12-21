import { useEffect, useState } from "react";
import { SCREEN_SENSITIVE_CATEGORIES, type ScreenSensitiveCategory, type ScreenTextRedactionPreview } from "./screen-redaction";
import { previewSuggestedScreenTextRedactions, scanScreenSensitiveText } from "./screen-sensitive-scan";

/** Local-only review of possible private patterns in a recovered checkpoint. */
export default function ScreenRecoveredPrivacyReview({ text, revision, checkpointSha256, disabled, onApply }: {
  text: string; revision: number; checkpointSha256: string; disabled: boolean; onApply: (text: string) => void;
}) {
  const [scan, setScan] = useState<{ text: string; identity: string; counts: Record<ScreenSensitiveCategory, number> } | null>(null);
  const [selected, setSelected] = useState<ScreenSensitiveCategory[]>([]);
  const [preview, setPreview] = useState<ScreenTextRedactionPreview | null>(null);
  const [consent, setConsent] = useState(false);
  const [notice, setNotice] = useState("");
  const identity = `checkpoint:${checkpointSha256}`;
  useEffect(() => { setScan(null); setSelected([]); setPreview(null); setConsent(false); setNotice(""); }, [text, revision, identity]);
  const current = scan?.text === text && scan.identity === identity ? scan : null;
  const reviewed = current && preview?.sourceText === text && preview.imageUrl === identity && preview.imageRevision === revision ? preview : null;
  function inspect() {
    if (disabled) return;
    try { setScan({ text, identity, counts: scanScreenSensitiveText(text) }); setSelected([]); setPreview(null); setConsent(false); setNotice(""); }
    catch { setNotice("The recovered text could not be checked."); }
  }
  function prepare() {
    if (disabled || !current) return;
    try { setPreview(previewSuggestedScreenTextRedactions(text, selected, identity, revision)); setConsent(false); setNotice(""); }
    catch (error) { setPreview(null); setNotice(error instanceof Error ? error.message : "Preview unavailable."); }
  }
  return <details className="candidate"><summary>Review possible private patterns</summary>
    <p className="muted">Checks recovered text locally for possible email addresses, credentials and tokens. Patterns can miss private information. Review the full text before sharing.</p>
    <button type="button" disabled={disabled || !text.trim()} onClick={inspect}>Check recovered text</button>
    {current && <fieldset disabled={disabled}><legend>Possible matches</legend>
      {SCREEN_SENSITIVE_CATEGORIES.map(category => <label className="checkbox-row" key={category}>
        <input type="checkbox" checked={selected.includes(category)} disabled={!current.counts[category]} onChange={event => {
          setSelected(event.target.checked ? [...selected, category] : selected.filter(item => item !== category)); setPreview(null); setConsent(false);
        }} /> {category} ({current.counts[category]})
      </label>)}
      <button type="button" disabled={!selected.length} onClick={prepare}>Preview selected redactions</button>
    </fieldset>}
    {reviewed && <fieldset disabled={disabled}><legend>Exact redaction preview</legend>
      <label>Proposed recovered text<textarea className="document-preview" readOnly value={reviewed.redactedText} /></label>
      <label className="checkbox-row"><input type="checkbox" checked={consent} onChange={event => setConsent(event.target.checked)} /> I reviewed the proposed text.</label>
      <button type="button" disabled={!consent} onClick={() => { if (!disabled && consent && reviewed) { onApply(reviewed.redactedText); setPreview(null); setScan(null); setConsent(false); setNotice("Redactions applied to the temporary recovered draft only."); } }}>Apply to recovered draft</button>
    </fieldset>}
    {notice && <p role="status">{notice}</p>}
  </details>;
}
