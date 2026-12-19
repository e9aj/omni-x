import { useState } from "react";
import { compareScreenText, screenComparisonMatches, type ScreenTextComparison as Comparison } from "./screen-text-comparison";

export default function ScreenTextComparison({ text, disabled, onStage }: {
  text: string; disabled: boolean; onStage: (content: string, title: string) => void;
}) {
  const [baseline, setBaseline] = useState("");
  const [review, setReview] = useState<Comparison | null>(null);
  const [message, setMessage] = useState("");
  const current = review && screenComparisonMatches(review, baseline, text) ? review : null;
  function capture() {
    if (disabled) return;
    try {
      compareScreenText(text, text);
      setBaseline(text); setReview(null); setMessage("Reviewed text held as a temporary baseline in this view.");
    } catch (error) { setMessage(String(error)); }
  }
  function compare() {
    if (disabled) return;
    try { setReview(compareScreenText(baseline, text)); setMessage("Inspect the exact comparison before staging it."); }
    catch (error) { setReview(null); setMessage(String(error)); }
  }
  return <details className="candidate">
    <summary>Compare two reviewed screenshot texts</summary>
    <p className="muted">Hold the current reviewed text as a temporary baseline, then manually select and review another screenshot. Only text is compared. Clearing the screenshot review or leaving this view clears the baseline.</p>
    <fieldset disabled={disabled}>
      <legend>Local text comparison</legend>
      <button type="button" disabled={!text.trim()} onClick={capture}>{baseline ? "Replace baseline with current reviewed text" : "Hold current reviewed text as baseline"}</button>
      {baseline && <><label>Temporary baseline<textarea className="document-preview" readOnly value={baseline} /></label>
        <button type="button" onClick={compare} disabled={!text.trim()}>Compare with current reviewed text</button>
        <button type="button" onClick={() => { setBaseline(""); setReview(null); setMessage("Temporary baseline cleared."); }}>Clear baseline</button></>}
      {current && <><p role="status">{current.changes.filter((change) => change.kind === "added").length} added lines · {current.changes.filter((change) => change.kind === "removed").length} removed lines · {current.unchanged} unchanged lines.</p>
        <label>Exact comparison draft<textarea className="document-preview" readOnly value={current.report} /></label>
        <button type="button" onClick={() => { if (!disabled && screenComparisonMatches(current, baseline, text)) onStage(current.report, "Reviewed screenshot text changes"); }}>Open reviewed comparison in Studio</button>
        <button type="button" onClick={() => setReview(null)}>Discard comparison preview</button></>}
    </fieldset>
    {message && <p role="status">{message}</p>}
  </details>;
}
