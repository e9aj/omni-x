import { useEffect, useState } from "react";
import { previewScreenTextPassages, screenPassageDisplayText, screenTextPassagesMatch,
  type ScreenTextPassageRange, type ScreenTextPassages } from "./screen-text-excerpt";

export default function ScreenTextPassages({ source, disabled, onApply }: {
  source: string; disabled: boolean; onApply: (text: string) => void;
}) {
  const [scope, setScope] = useState(source);
  const [selection, setSelection] = useState<ScreenTextPassageRange | null>(null);
  const [ranges, setRanges] = useState<ScreenTextPassageRange[]>([]);
  const [review, setReview] = useState<ScreenTextPassages | null>(null);
  const [message, setMessage] = useState("");
  useEffect(() => { setScope(source); setSelection(null); setRanges([]); setReview(null); setMessage(""); }, [source]);
  let display: string;
  try { display = screenPassageDisplayText(source); }
  catch { return <p className="muted">Shorten the screenshot text to select passages.</p>; }
  const current = scope === source && review && screenTextPassagesMatch(review, source, ranges) ? review : null;
  function add() {
    if (disabled || scope !== source || !selection) return;
    try {
      const next = previewScreenTextPassages(source, [...ranges, selection]).ranges;
      setRanges(next); setReview(null); setMessage("Passage added to the local selection.");
    } catch (error) { setMessage(error instanceof Error ? error.message : "Invalid passage selection."); }
  }
  return <details className="candidate">
    <summary>Select precise text passages</summary>
    <p className="muted">Select up to ten passages in the text below, including parts of a line. Non-adjacent passages are separated by a newline. Line endings are displayed as LF. The screenshot and saved copies remain unchanged.</p>
    <fieldset disabled={disabled}>
      <legend>Passage selection</legend>
      <label>Reviewed text for selection<textarea className="document-preview" readOnly value={display}
        onSelect={(event) => {
          if (scope !== source) return;
          const { selectionStart: start, selectionEnd: end } = event.currentTarget;
          setSelection(start < end ? { start, end } : null);
        }} /></label>
      <button type="button" disabled={scope !== source || !selection || ranges.length >= 10} onClick={add}>Add selected passage</button>
      {ranges.length > 0 && <ol>{ranges.map((range, index) => <li key={range.start}>
        Positions {range.start}–{range.end} (end exclusive) · <q>{display.slice(range.start, range.end)}</q>
        <button type="button" onClick={() => { setRanges(ranges.filter((_, item) => item !== index)); setReview(null); setMessage(""); }}>Remove passage {index + 1}</button>
      </li>)}</ol>}
      <button type="button" disabled={scope !== source || !ranges.length} onClick={() => {
        if (scope !== source) return;
        try { setReview(previewScreenTextPassages(source, ranges)); setMessage("Inspect the exact proposed text."); }
        catch { setReview(null); setMessage("The passage selection changed. Select the passages again."); }
      }}>Preview selected passages</button>
      {current && <><label>Exact proposed passage text<textarea className="document-preview" readOnly value={current.text} /></label>
        <button type="button" onClick={() => {
          if (disabled || !screenTextPassagesMatch(current, source, ranges)) return;
          onApply(current.text); setRanges([]); setSelection(null); setReview(null);
          setMessage("Passages applied to the text review only.");
        }}>Apply reviewed passages</button>
        <button type="button" onClick={() => setReview(null)}>Discard passage preview</button></>}
      {ranges.length > 0 && <button type="button" onClick={() => { setRanges([]); setReview(null); setMessage("Passage selection cleared."); }}>Clear passages</button>}
    </fieldset>
    {message && <p role="status">{message}</p>}
  </details>;
}
