import { matchesScreenOcrPreview, type ScreenOcrPreview } from "./screen-ocr-preview";

export default function ScreenOcrPreviewReview({ preview, imageRevision, text, disabled, onApply, onDiscard }: {
  preview: ScreenOcrPreview | null; imageRevision: number; text: string; disabled: boolean;
  onApply: () => void; onDiscard: () => void;
}) {
  if (!matchesScreenOcrPreview(preview, imageRevision, text)) return null;
  return <section className="candidate" aria-label="Review local OCR result">
    <h4>Review local OCR result</h4>
    <p role="status">{preview.result.characters.toLocaleString()} characters detected
      {preview.result.truncated ? "; the preview was shortened to fit the editor" : ""}. The current text remains unchanged.</p>
    <label>Exact proposed text<textarea className="document-preview" readOnly value={preview.result.text} /></label>
    <p className="muted">Check for errors and private information. Applying changes only this window’s text review. Saved notes and Chat drafts remain unchanged.</p>
    <button type="button" disabled={disabled} onClick={onApply}>Apply reviewed OCR text</button>
    <button type="button" disabled={disabled} onClick={onDiscard}>Discard OCR preview</button>
  </section>;
}
