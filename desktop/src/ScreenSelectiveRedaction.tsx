import { useEffect, useState } from "react";
import { previewSelectiveRedaction, screenTextMatches, selectiveRedactionMatches, type SelectiveRedaction } from "./screen-selective-redaction";

export default function ScreenSelectiveRedaction({ source, disabled, onApply }: {
  source: string; disabled: boolean; onApply: (text: string) => void;
}) {
  const [phrase, setPhrase] = useState("");
  const [selected, setSelected] = useState<number[]>([]);
  const [preview, setPreview] = useState<SelectiveRedaction | null>(null);
  const [message, setMessage] = useState("");
  useEffect(() => { setPhrase(""); setSelected([]); setPreview(null); setMessage(""); }, [source]);
  let matches: ReturnType<typeof screenTextMatches> = [];
  let issue = "";
  if (phrase) {
    try { matches = screenTextMatches(source, phrase); }
    catch (error) { issue = error instanceof Error ? error.message : "Could not find matching text."; }
  }
  const current = preview && selectiveRedactionMatches(preview, source, phrase, selected) ? preview : null;
  return <details className="candidate">
    <summary>Redact selected occurrences of repeated text</summary>
    <p className="muted">Find an exact, case-sensitive phrase in the local text review and choose which occurrences to replace. The image, clipboard and saved copies remain unchanged.</p>
    <fieldset disabled={disabled}>
      <legend>Choose occurrences</legend>
      <label>Exact text to find<input type="text" autoComplete="off" spellCheck={false} maxLength={1000} value={phrase} onChange={(event) => {
        setPhrase(event.target.value); setSelected([]); setPreview(null); setMessage("");
      }} /></label>
      {issue && <p role="status">{issue}</p>}
      {phrase && !issue && <p role="status">{matches.length} exact match(es).</p>}
      {matches.map((match, index) => <label key={index}><input type="checkbox" checked={selected.includes(index)} onChange={(event) => {
        setSelected((items) => event.target.checked ? [...items, index] : items.filter((item) => item !== index));
        setPreview(null); setMessage("");
      }} />Occurrence {index + 1} · line {match.line}, column {match.column}</label>)}
      <button type="button" disabled={!selected.length || Boolean(issue)} onClick={() => {
        try { setPreview(previewSelectiveRedaction(source, phrase, selected)); setMessage(""); }
        catch (error) { setPreview(null); setMessage(error instanceof Error ? error.message : "Could not prepare redactions."); }
      }}>Preview selected redactions</button>
      {current && <>
        <label>Exact proposed text<textarea className="document-preview" readOnly value={current.text} /></label>
        <button type="button" onClick={() => {
          if (disabled || !selectiveRedactionMatches(current, source, phrase, selected)) return;
          onApply(current.text); setPhrase(""); setSelected([]); setPreview(null);
        }}>Apply reviewed text redactions</button>
        <button type="button" onClick={() => setPreview(null)}>Discard preview</button>
      </>}
    </fieldset>
    {message && <p role="status">{message}</p>}
  </details>;
}
