import { useState } from "react";
import { localHtmlExcerptMatches, previewLocalHtmlExcerpt, type LocalHtmlExcerpt as Excerpt } from "./local-html-excerpt";
import type { LocalHtmlReview } from "./local-html-review";

export default function LocalHtmlExcerpt({ source, disabled, onStage }: {
  source: LocalHtmlReview; disabled: boolean; onStage: (content: string, title: string) => boolean;
}) {
  const [range, setRange] = useState<{ start: number; end: number } | null>(null);
  const [preview, setPreview] = useState<Excerpt | null>(null);
  const [notice, setNotice] = useState("");
  const current = preview && range && localHtmlExcerptMatches(preview, source, range.start, range.end) ? preview : null;
  return <details className="candidate">
    <summary>Prepare a local HTML excerpt for Studio</summary>
    <p className="muted">Select text from this review snapshot. The file is not reopened. The draft excludes the file path and source hash. Selected text may contain private information or instructions.</p>
    <fieldset disabled={disabled}>
      <legend>Reviewed snapshot excerpt</legend>
      <label>Reviewed text for selection<textarea className="document-preview" readOnly
        value={source.text.replace(/\r\n?/g, "\n")} onSelect={(event) => {
          const { selectionStart: start, selectionEnd: end } = event.currentTarget;
          setRange(start < end ? { start, end } : null); setPreview(null); setNotice("");
        }} /></label>
      <button type="button" disabled={!range || range.end - range.start > 8000} onClick={() => {
        if (!range) return;
        try { setPreview(previewLocalHtmlExcerpt(source, range.start, range.end)); setNotice("Review the exact draft below."); }
        catch { setPreview(null); setNotice("Select a complete passage of up to 8,000 characters."); }
      }}>Preview selected passage</button>
      {current && <>
        <label>Exact Studio draft<textarea className="document-preview" readOnly value={current.report} /></label>
        <button type="button" onClick={() => {
          if (!range || !localHtmlExcerptMatches(current, source, range.start, range.end)) return;
          if (onStage(current.report, "Reviewed local HTML excerpt")) {
            setPreview(null); setRange(null); setNotice("Opened an unsaved Studio draft.");
          } else setNotice("Studio did not accept the draft. Your selection was kept.");
        }}>Open reviewed excerpt in Studio</button>
      </>}
      <button type="button" onClick={() => { setRange(null); setPreview(null); setNotice("Excerpt selection cleared."); }}>
        Clear excerpt selection
      </button>
    </fieldset>
    {notice && <p role="status">{notice}</p>}
  </details>;
}
