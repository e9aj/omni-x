import { useState } from "react";
import { markdownSourceExcerptMatches, previewMarkdownSourceExcerpt, type MarkdownExcerptSource, type MarkdownSourceExcerpt } from "./markdown-source-excerpt";

export default function MarkdownSourceExcerptView({ source, disabled, onStage }: {
  source: MarkdownExcerptSource; disabled: boolean; onStage: (note: string, title: string) => void;
}) {
  const [selection, setSelection] = useState<{ source: MarkdownExcerptSource; start: number; end: number }>();
  const [preview, setPreview] = useState<MarkdownSourceExcerpt>();
  const [message, setMessage] = useState("");
  const sameSource = selection?.source.source_sha256 === source.source_sha256 &&
    selection.source.page === source.page && selection.source.text === source.text;
  const start = sameSource ? selection.start : 0;
  const end = sameSource ? selection.end : 0;
  const current = preview && markdownSourceExcerptMatches(preview, source, start, end) ? preview : undefined;
  function prepare() {
    try { setPreview(previewMarkdownSourceExcerpt(source, start, end)); setMessage(""); }
    catch (error) { setPreview(undefined); setMessage(error instanceof Error ? error.message : "Could not prepare the excerpt."); }
  }
  return <details className="candidate">
    <summary>Prepare a smaller Markdown excerpt</summary>
    <p className="muted">Select up to 8,000 characters from the current inspected page. Preview the exact draft before opening Studio. The source file and Brain remain unchanged; no provider is called. The draft omits the source path and unselected text.</p>
    <fieldset disabled={disabled}>
      <legend>Local source selection · page {source.page}</legend>
      <label>Current source page<textarea className="document-preview" readOnly rows={10} value={source.text} onSelect={(event) => {
        const { selectionStart: start, selectionEnd: end } = event.currentTarget;
        setSelection({ source: { ...source }, start, end }); setPreview(undefined); setMessage("");
      }} /></label>
      <button type="button" disabled={start === end} onClick={prepare}>Preview selected Markdown excerpt</button>
      {current && <>
        <label>Exact unsaved Studio draft<textarea className="document-preview" readOnly rows={10} value={current.note} /></label>
        <button type="button" onClick={() => {
          if (markdownSourceExcerptMatches(current, source, start, end)) onStage(current.note, current.title);
        }}>Open reviewed excerpt in Studio</button>
        <button type="button" onClick={() => setPreview(undefined)}>Discard excerpt preview</button>
      </>}
    </fieldset>
    {message && <p role="status">{message}</p>}
  </details>;
}
