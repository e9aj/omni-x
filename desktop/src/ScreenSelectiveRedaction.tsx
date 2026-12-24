import { useEffect, useId, useState } from "react";
import { previewSelectiveRedaction, screenMatchContext, screenTextMatches, selectiveRedactionMatches, type SelectiveRedaction } from "./screen-selective-redaction";

export default function ScreenSelectiveRedaction({ source, disabled, onApply }: {
  source: string; disabled: boolean; onApply: (text: string) => void;
}) {
  const [phrase, setPhrase] = useState("");
  const [selected, setSelected] = useState<number[]>([]);
  const [preview, setPreview] = useState<SelectiveRedaction | null>(null);
  const [message, setMessage] = useState("");
  const [inspection, setInspection] = useState<{ source: string; phrase: string; index: number } | null>(null);
  const contextId = useId();
  useEffect(() => { setPhrase(""); setSelected([]); setPreview(null); setMessage(""); setInspection(null); }, [source]);
  let matches: ReturnType<typeof screenTextMatches> = [];
  let issue = "";
  if (phrase) {
    try { matches = screenTextMatches(source, phrase); }
    catch (error) { issue = error instanceof Error ? error.message : "Could not find matching text."; }
  }
  const current = preview && selectiveRedactionMatches(preview, source, phrase, selected) ? preview : null;
  const inspectedIndex = inspection?.source === source && inspection.phrase === phrase && inspection.index < matches.length ? inspection.index : null;
  const context = inspectedIndex !== null ? screenMatchContext(source, phrase, inspectedIndex) : null;
  return <details className="candidate" onToggle={(event) => { if (!event.currentTarget.open) setInspection(null); }}>
    <summary>Redact selected occurrences of repeated text</summary>
    <p className="muted">Find an exact, case-sensitive phrase in the local text review and choose which occurrences to replace. The image, clipboard and saved copies remain unchanged.</p>
    <fieldset disabled={disabled}>
      <legend>Choose occurrences</legend>
      <label>Exact text to find<input type="text" autoComplete="off" spellCheck={false} maxLength={1000} value={phrase} onChange={(event) => {
        setPhrase(event.target.value); setSelected([]); setPreview(null); setMessage(""); setInspection(null);
      }} /></label>
      {issue && <p role="status">{issue}</p>}
      {phrase && !issue && <p role="status">{matches.length} exact match(es).</p>}
      {matches.length > 0 && <div>
        <button type="button" onClick={() => {
          setSelected(matches.map((_, index) => index)); setPreview(null); setMessage("");
        }}>Select all exact occurrences</button>
        <button type="button" disabled={!selected.length} onClick={() => {
          setSelected([]); setPreview(null); setMessage("");
        }}>Clear occurrence selection</button>
      </div>}
      {matches.map((match, index) => <div key={index}><label><input type="checkbox" checked={selected.includes(index)} onChange={(event) => {
        setSelected((items) => event.target.checked ? [...items, index] : items.filter((item) => item !== index));
        setPreview(null); setMessage("");
      }} />Occurrence {index + 1} · line {match.line}, column {match.column}</label>
        <button type="button" aria-expanded={inspectedIndex === index} aria-controls={inspectedIndex === index ? contextId : undefined}
          onClick={() => setInspection(inspectedIndex === index ? null : { source, phrase, index })}>
          {inspectedIndex === index ? "Hide" : "Inspect"} context for occurrence {index + 1}
        </button>
        {inspectedIndex === index && context && <div id={contextId}>
          <p className="muted">Local context may contain private text.</p>
          <pre className="document-preview" style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>
            {context.leadingOmitted && "…"}{context.before}<mark>{context.match}</mark>{context.after}{context.trailingOmitted && "…"}
          </pre>
        </div>}
      </div>)}
      <button type="button" disabled={!selected.length || Boolean(issue)} onClick={() => {
        try { setPreview(previewSelectiveRedaction(source, phrase, selected)); setMessage(""); }
        catch (error) { setPreview(null); setMessage(error instanceof Error ? error.message : "Could not prepare redactions."); }
      }}>Preview selected redactions</button>
      {current && <>
        <label>Exact proposed text<textarea className="document-preview" readOnly value={current.text} /></label>
        <button type="button" onClick={() => {
          if (disabled || !selectiveRedactionMatches(current, source, phrase, selected)) return;
          onApply(current.text); setPhrase(""); setSelected([]); setPreview(null); setInspection(null);
        }}>Apply reviewed text redactions</button>
        <button type="button" onClick={() => setPreview(null)}>Discard preview</button>
      </>}
    </fieldset>
    {message && <p role="status">{message}</p>}
  </details>;
}
