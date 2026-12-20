import { useMemo, useRef, useState } from "react";
import { browserPageExcerptMatches, previewBrowserPageExcerpt, type BrowserPageExcerpt as Excerpt, type BrowserPageSource } from "./browser-page-excerpt";
import { findBrowserPageText } from "./browser-page-find";

export default function BrowserPageExcerpt({ source, disabled, onStage }: {
  source: BrowserPageSource; disabled: boolean; onStage: (content: string, title: string) => boolean;
}) {
  const [range, setRange] = useState<{ start: number; end: number } | null>(null);
  const [includeOrigin, setIncludeOrigin] = useState(false);
  const [review, setReview] = useState<Excerpt | null>(null);
  const [message, setMessage] = useState("");
  const [query, setQuery] = useState("");
  const [matchIndex, setMatchIndex] = useState(-1);
  const editor = useRef<HTMLTextAreaElement>(null);
  const found = useMemo(() => source.text.length <= 200_100 ? findBrowserPageText(source.text, query) : { matches: [], limited: false }, [source.text, query]);
  const current = review && range && browserPageExcerptMatches(review, source, range.start, range.end, includeOrigin) ? review : null;
  if (!source.text || source.text.length > 200_100) return <p role="status">This page exceeds the local excerpt limit.</p>;
  const display = source.text.replace(/\r\n?/g, "\n");
  return <details className="candidate">
    <summary>Prepare a local page excerpt for Studio</summary>
    <p className="muted">Select a passage from the already retrieved page. Preview the exact draft before opening Studio. This makes no new request and does not add the page to Council.</p>
    <fieldset disabled={disabled}>
      <legend>Page excerpt</legend>
      <label>Find literal text in this retrieved page<input type="search" maxLength={200} value={query} onChange={event => {
        setQuery(event.target.value); setMatchIndex(-1); setRange(null); setReview(null); setMessage("");
      }} /></label>
      {query.trim() && <><p role="status">{found.matches.length} matches{found.limited ? " (first 1,000 shown)" : ""}{matchIndex >= 0 ? ` · selected ${matchIndex + 1}` : ""}</p>
        {([-1, 1] as const).map(direction => <button key={direction} type="button" disabled={!found.matches.length} onClick={() => {
          const index = matchIndex < 0 ? (direction > 0 ? 0 : found.matches.length - 1) : (matchIndex + direction + found.matches.length) % found.matches.length;
          const match = found.matches[index];
          setMatchIndex(index); setRange(match); setReview(null); setMessage("Match selected. Preview it or adjust the selection.");
          editor.current?.focus(); editor.current?.setSelectionRange(match.start, match.end);
        }}>{direction < 0 ? "Previous match" : "Next match"}</button>)}</>}
      <label>Page text for selection<textarea ref={editor} className="document-preview" readOnly value={display} onSelect={(event) => {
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
