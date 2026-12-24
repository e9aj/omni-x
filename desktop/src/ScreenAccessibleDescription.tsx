import { useState } from "react";
import { prepareScreenDescription, reviewedScreenDescription, reviewedScreenDescriptionSensitiveCounts, reviewedScreenShortAlternative, type ScreenDescriptionFields, type ScreenDescriptionReview } from "./screen-accessible-description";

const EMPTY: ScreenDescriptionFields = { summary: "", detail: "", order: "" };

export default function ScreenAccessibleDescription({ revision, disabled, onStage }: {
  revision: number; disabled: boolean; onStage: (content: string, title: string, revision: number) => boolean;
}) {
  const [fields, setFields] = useState<ScreenDescriptionFields>(EMPTY);
  const [review, setReview] = useState<ScreenDescriptionReview>();
  const [accuracy, setAccuracy] = useState(false);
  const [privacy, setPrivacy] = useState(false);
  const [notice, setNotice] = useState("");
  const current = !!review && review.revision === revision && JSON.stringify(review.fields) === JSON.stringify(fields);
  function clearReview() { setReview(undefined); setAccuracy(false); setPrivacy(false); setNotice(""); }
  function edit(key: keyof ScreenDescriptionFields, value: string) {
    setFields(previous => ({ ...previous, [key]: value })); clearReview();
  }
  function preview() {
    if (disabled) return;
    clearReview();
    try { setReview(prepareScreenDescription(revision, fields)); setNotice("Review the exact text alternative before staging."); }
    catch (error) { setNotice(error instanceof Error ? error.message : "The description could not be prepared."); }
  }
  function stage() {
    if (disabled || !review || !current || !accuracy || !privacy) return;
    try {
      const text = reviewedScreenDescription(review, revision, fields);
      if (onStage(text, "Screenshot accessibility description", revision)) {
        setFields(EMPTY); clearReview(); setNotice("Description staged as an unsaved Studio draft. No image was included or sent.");
      } else setNotice("Staging cancelled. The description remains here.");
    } catch { clearReview(); setNotice("The screenshot or description changed. Preview it again."); }
  }
  async function copyAlternative() {
    if (disabled || !review || !current || !accuracy || !privacy) return;
    try {
      const alternative = reviewedScreenShortAlternative(review, revision, fields);
      if (!navigator.clipboard?.writeText) throw new Error("Clipboard unavailable");
      await navigator.clipboard.writeText(alternative);
      setNotice("Reviewed short alternative copied as plain text. No image was copied.");
    } catch {
      setNotice("The short alternative could not be copied. Select the plain text below to copy it manually.");
    }
  }
  return <details className="candidate">
    <summary>Write an accessible screenshot description</summary>
    <p>Describe the visible content in your own words, including relationships or chart trends where relevant. This text alternative contains no image. Nothing is saved or sent by staging.</p>
    <fieldset disabled={disabled}><legend>Local text alternative</legend>
      <label>Short alternative (up to 160 characters)<input maxLength={160} value={fields.summary} onChange={event => edit("summary", event.target.value)} /></label>
      <label>Detailed description<textarea maxLength={2000} rows={5} value={fields.detail} onChange={event => edit("detail", event.target.value)} /></label>
      <label>Suggested reading order (optional, one step per line)<textarea maxLength={2500} rows={4} value={fields.order} onChange={event => edit("order", event.target.value)} /></label>
      <button type="button" disabled={!fields.summary.trim() || !fields.detail.trim()} onClick={preview}>Preview text alternative</button>
      {review && !current && <p role="alert">The screenshot changed. Prepare a new description.</p>}
      {review && current && <>
        <label>Exact unsaved Studio draft<textarea className="document-preview" readOnly rows={10} value={review.markdown} /></label>
        <p className="muted">Local heuristic scan of the exact draft. It may miss private information.</p>
        <ul>{Object.entries(reviewedScreenDescriptionSensitiveCounts(review, revision, fields)).map(([category, count]) =>
          <li key={category}>{category} · {count} possible match(es)</li>)}</ul>
        <label className="checkbox-row"><input type="checkbox" checked={accuracy} onChange={event => setAccuracy(event.target.checked)} /> I checked the description against the current screenshot.</label>
        <label className="checkbox-row"><input type="checkbox" checked={privacy} onChange={event => setPrivacy(event.target.checked)} /> I reviewed this description for private details.</label>
        <label>Plain-text short alternative<input readOnly value={reviewedScreenShortAlternative(review, revision, fields)} /></label>
        <button type="button" disabled={!accuracy || !privacy} onClick={() => void copyAlternative()}>Copy reviewed short alternative</button>
        <button type="button" disabled={!accuracy || !privacy} onClick={stage}>Stage reviewed text alternative in Studio</button>
        <button type="button" onClick={clearReview}>Discard preview</button>
      </>}
      <button type="button" onClick={() => { setFields(EMPTY); clearReview(); setNotice("Description cleared."); }}>Clear description</button>
    </fieldset>
    {notice && <p role="status">{notice}</p>}
  </details>;
}
