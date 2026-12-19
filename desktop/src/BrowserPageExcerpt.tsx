import { useState } from "react";
import { browserPageExcerptMatches, previewBrowserPageExcerpt, type BrowserPageExcerpt as Excerpt, type BrowserPageSource } from "./browser-page-excerpt";

export default function BrowserPageExcerpt({ source, disabled, onStage }: {
  source: BrowserPageSource; disabled: boolean; onStage: (content: string, title: string) => boolean;
}) {
  const [range, setRange] = useState<{ start: number; end: number } | null>(null);
  const [includeOrigin, setIncludeOrigin] = useState(false);
  const [review, setReview] = useState<Excerpt | null>(null);
  const [message, setMessage] = useState("");
  const current = review && range && browserPageExcerptMatches(review, source, range.start, range.end, includeOrigin) ? review : null;
  if (!source.text || source.text.length > 200_100) return <p role="status">This page exceeds the local excerpt limit.</p>;
  const display = source.text.replace(/\r\n?/g, "\n");
  return <details className="candidate">
    <summary>Prepare a local page excerpt for Studio</summary>
    <p className="muted">Select a passage from the already retrieved page. Preview the exact draft before opening Studio. This makes no new request and does not add the page to Council.</p>
    <fieldset disabled={disabled}>
      <legend>Page excerpt</legend>
      <label>Page text for selection<textarea className="document-preview" readOnly value={display} onSelect={(event) => {
        const { selectionStart: start, selectionEnd: end } = event.currentTarget;
        setRange(start < end ? { start, end } : null); setReview(null); setMessage("");
      }} /></label>
      <label><input type="checkbox" checked={includeOrigin} onChange={(event) => {
        setIncludeOrigin(event.target.checked); setReview(null);
      }} /> Include site origin in the draft</label>
      <p className="muted">The optional origin excludes the path, query and fragment. Selected text may still contain private information or instructions.</p>
      <button type="button" disabled={!range || range.end - range.start > 8000} onClick={() => {
        if (!range || disabled) return;
        try { setReview(previewBrowserPageExcerpt(source, range.start, range.end, includeOrigin)); setMessage("Inspect the exact draft below."); }
        catch (error) { setReview(null); setMessage(error instanceof Error ? error.message : "Could not prepare the excerpt."); }
      }}>Preview selected passage</button>
      {current && <>
        <label>Exact Studio draft<textarea className="document-preview" readOnly value={current.report} /></label>
        <button type="button" onClick={() => {
          if (disabled || !range || !browserPageExcerptMatches(current, source, range.start, range.end, includeOrigin)) return;
          if (onStage(current.report, "Reviewed public page excerpt")) {
            setReview(null); setRange(null); setMessage("Opened an unsaved Studio draft.");
          } else setMessage("Studio could not accept the draft. Your selection was kept.");
        }}>Open reviewed excerpt in Studio</button>
      </>}
      <button type="button" onClick={() => { setRange(null); setReview(null); setIncludeOrigin(false); setMessage("Local excerpt selection cleared."); }}>Clear excerpt selection</button>
    </fieldset>
    {message && <p role="status">{message}</p>}
  </details>;
}
