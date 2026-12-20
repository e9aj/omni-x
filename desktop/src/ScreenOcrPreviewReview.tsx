import { lazy, Suspense, useState } from "react";
import { FeatureLoadBoundary } from "./FeatureLoadBoundary";
import { matchesScreenOcrPreview, type ScreenOcrPreview, type ScreenOcrSelection } from "./screen-ocr-preview";

const ScreenOcrMergeReview = lazy(() => import("./ScreenOcrMergeReview"));

export default function ScreenOcrPreviewReview({ preview, imageRevision, text, disabled, onApply, onApplySelected, onDiscard }: {
  preview: ScreenOcrPreview | null; imageRevision: number; text: string; disabled: boolean;
  onApply: () => void; onApplySelected: (selection: ScreenOcrSelection) => void; onDiscard: () => void;
}) {
  const [confirmed, setConfirmed] = useState("");
  if (!matchesScreenOcrPreview(preview, imageRevision, text)) return null;
  const signature = JSON.stringify([imageRevision, text, preview.result.text]);
  return <section className="candidate" aria-label="Review local OCR result">
    <h4>Review local OCR result</h4>
    <p role="status">{preview.result.characters.toLocaleString()} characters detected
      {preview.result.truncated ? "; the preview was shortened to fit the editor" : ""}. The current text remains unchanged.</p>
    <label>Exact proposed text<textarea className="document-preview" readOnly value={preview.result.text} /></label>
    <p className="muted">Check for errors and private information. Applying changes only this window’s text review. Saved notes and Chat drafts remain unchanged.</p>
    {text.trim() && <>
      <p role="alert">Replacing the full review can restore details you previously redacted. Merge selected changes to retain other edits.</p>
      <FeatureLoadBoundary feature="Selective OCR merge"><Suspense fallback={<p role="status">Loading OCR merge review…</p>}>
        <ScreenOcrMergeReview key={imageRevision} source={text} proposed={preview.result.text} disabled={disabled} onApply={onApplySelected} />
      </Suspense></FeatureLoadBoundary>
      <label className="checkbox-row"><input type="checkbox" disabled={disabled} checked={confirmed === signature}
        onChange={event => setConfirmed(event.target.checked ? signature : "")} /> I reviewed the full replacement, including previously redacted details.</label>
    </>}
    <button type="button" disabled={disabled || (!!text.trim() && confirmed !== signature)} onClick={onApply}>Apply reviewed OCR text</button>
    <button type="button" disabled={disabled} onClick={onDiscard}>Discard OCR preview</button>
  </section>;
}
