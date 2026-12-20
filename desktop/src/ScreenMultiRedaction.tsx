import { useEffect, useState } from "react";
import { screenPassageDisplayText, type ScreenTextPassageRange } from "./screen-text-excerpt";
import { previewScreenMultiRedaction, screenMultiRedactionMatches, type ScreenMultiRedaction as Preview } from "./screen-multi-redaction";

export default function ScreenMultiRedaction({ source, disabled, onApply }: {
  source: string; disabled: boolean; onApply: (text: string) => void;
}) {
  const [selection, setSelection] = useState<ScreenTextPassageRange | null>(null);
  const [ranges, setRanges] = useState<ScreenTextPassageRange[]>([]);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [consent, setConsent] = useState(false);
  const [notice, setNotice] = useState("");
  useEffect(() => {
    setSelection(null); setRanges([]); setPreview(null); setConsent(false); setNotice("");
  }, [source]);
  let display: string;
  try { display = screenPassageDisplayText(source); } catch { return null; }
  const current = preview && screenMultiRedactionMatches(preview, source, ranges) ? preview : null;
  function resetPreview() { setPreview(null); setConsent(false); setNotice(""); }
  function add() {
    if (disabled || !selection) return;
    try {
      const next = previewScreenMultiRedaction(source, [...ranges, selection]);
      setRanges(next.ranges); setSelection(null); resetPreview();
    } catch (error) { setNotice(error instanceof Error ? error.message : "Invalid selection."); }
  }
  function apply() {
    if (disabled || !consent || !current || !screenMultiRedactionMatches(current, source, ranges)) return;
    onApply(current.text); setRanges([]); setSelection(null); resetPreview();
    setNotice("Redactions applied to the local text review only.");
  }
  return <details className="candidate">
    <summary>Redact multiple selected text ranges</summary>
    <p className="muted">Select different passages to replace with [REDACTED]. The screenshot, saved notes and earlier drafts remain unchanged. Selection offsets use the displayed text with normalised line endings.</p>
    <fieldset disabled={disabled}><legend>Local text redactions</legend>
      <label>Text for selecting redactions<textarea className="document-preview" readOnly value={display} onSelect={(event) => {
        const { selectionStart: start, selectionEnd: end } = event.currentTarget;
        setSelection(start < end ? { start, end } : null);
      }} /></label>
      <button type="button" disabled={!selection || ranges.length >= 10} onClick={add}>Add selected redaction</button>
      <ol>{ranges.map((range, index) => <li key={range.start}>Positions {range.start}–{range.end} · <q>{display.slice(range.start, range.end)}</q>
        <button type="button" onClick={() => { setRanges(ranges.filter((_, item) => item !== index)); resetPreview(); }}>Remove redaction {index + 1}</button>
      </li>)}</ol>
      <button type="button" disabled={!ranges.length} onClick={() => {
        try { setPreview(previewScreenMultiRedaction(source, ranges)); setConsent(false); setNotice("Review the exact proposed text."); }
        catch { resetPreview(); setNotice("The selected redactions changed. Select them again."); }
      }}>Preview combined redactions</button>
      {current && <>
        <label>Exact proposed text<textarea className="document-preview" readOnly value={current.text} /></label>
        <label className="checkbox-row"><input type="checkbox" checked={consent} onChange={(event) => setConsent(event.target.checked)} /> I reviewed the full proposed text.</label>
        <button type="button" disabled={!consent} onClick={apply}>Apply reviewed redactions</button>
        <button type="button" onClick={resetPreview}>Discard preview</button>
      </>}
      {ranges.length > 0 && <button type="button" onClick={() => { setRanges([]); setSelection(null); resetPreview(); }}>Clear selected redactions</button>}
    </fieldset>
    {notice && <p role="status">{notice}</p>}
  </details>;
}
