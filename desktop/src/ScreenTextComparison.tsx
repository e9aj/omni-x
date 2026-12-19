import { useMemo, useState } from "react";
import { compareScreenText, screenComparisonMatches, screenTextSelectionMatches, selectScreenTextChanges,
  type ScreenTextComparison as Comparison, type ScreenTextSelection } from "./screen-text-comparison";

const PAGE_SIZE = 25;

export default function ScreenTextComparison({ text, disabled, onStage }: {
  text: string; disabled: boolean; onStage: (content: string, title: string) => void;
}) {
  const [baseline, setBaseline] = useState("");
  const [review, setReview] = useState<Comparison | null>(null);
  const [message, setMessage] = useState("");
  const [selected, setSelected] = useState<number[]>([]);
  const [page, setPage] = useState(0);
  const [selectionReview, setSelectionReview] = useState<ScreenTextSelection | null>(null);
  const current = useMemo(() => review && screenComparisonMatches(review, baseline, text) ? review : null, [review, baseline, text]);
  const selectedCurrent = useMemo(() => selectionReview && current &&
    screenTextSelectionMatches(selectionReview, current, baseline, text, selected) ? selectionReview : null,
  [selectionReview, current, baseline, text, selected]);
  function resetSelection() {
    setSelected([]); setPage(0); setSelectionReview(null);
  }
  function capture() {
    if (disabled) return;
    try {
      compareScreenText(text, text);
      setBaseline(text); setReview(null); resetSelection(); setMessage("Reviewed text held as a temporary baseline in this view.");
    } catch (error) { setMessage(String(error)); }
  }
  function compare() {
    if (disabled) return;
    try { setReview(compareScreenText(baseline, text)); resetSelection(); setMessage("Inspect the exact comparison before staging it."); }
    catch (error) { setReview(null); resetSelection(); setMessage(String(error)); }
  }
  return <details className="candidate">
    <summary>Compare two reviewed screenshot texts</summary>
    <p className="muted">Hold the current reviewed text as a temporary baseline, then manually select and review another screenshot. Only text is compared. Clearing the screenshot review or leaving this view clears the baseline.</p>
    <fieldset disabled={disabled}>
      <legend>Local text comparison</legend>
      <button type="button" disabled={!text.trim()} onClick={capture}>{baseline ? "Replace baseline with current reviewed text" : "Hold current reviewed text as baseline"}</button>
      {baseline && <><label>Temporary baseline<textarea className="document-preview" readOnly value={baseline} /></label>
        <button type="button" onClick={compare} disabled={!text.trim()}>Compare with current reviewed text</button>
        <button type="button" onClick={() => { setBaseline(""); setReview(null); resetSelection(); setMessage("Temporary baseline cleared."); }}>Clear baseline</button></>}
      {current && <><p role="status">{current.changes.filter((change) => change.kind === "added").length} added lines · {current.changes.filter((change) => change.kind === "removed").length} removed lines · {current.unchanged} unchanged lines.</p>
        <label>Exact comparison draft<textarea className="document-preview" readOnly value={current.report} /></label>
        <button type="button" onClick={() => { if (!disabled && screenComparisonMatches(current, baseline, text)) onStage(current.report, "Reviewed screenshot text changes"); }}>Open reviewed comparison in Studio</button>
        <button type="button" onClick={() => { setReview(null); resetSelection(); }}>Discard comparison preview</button>
        {current.changes.length > 0 && <section aria-label="Select changed lines for a smaller report">
          <h4>Select changes for Studio</h4>
          <p className="muted">Select only the lines you want to include. Unselected lines and images are excluded from the selected report. Selected text may still contain private information.</p>
          <fieldset><legend>Changed lines · {selected.length} selected</legend>
            {current.changes.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE).map((change, offset) => {
              const index = page * PAGE_SIZE + offset;
              return <label key={index}><input type="checkbox" checked={selected.includes(index)} onChange={(event) => {
                const checked = event.target.checked;
                setSelected((items) => checked ? [...items, index] : items.filter((item) => item !== index));
                setSelectionReview(null);
              }} /> {change.kind === "added" ? "Current" : "Baseline"} line {change.line} · <span>{change.text || "(empty line)"}</span></label>;
            })}
          </fieldset>
          {current.changes.length > PAGE_SIZE && <div>
            <button type="button" disabled={page === 0} onClick={() => setPage((value) => value - 1)}>Previous changes</button>
            <span role="status">Page {page + 1} of {Math.ceil(current.changes.length / PAGE_SIZE)}</span>
            <button type="button" disabled={(page + 1) * PAGE_SIZE >= current.changes.length} onClick={() => setPage((value) => value + 1)}>Next changes</button>
          </div>}
          <button type="button" disabled={!selected.length} onClick={() => {
            if (!current || disabled) return;
            try { setSelectionReview(selectScreenTextChanges(current, selected)); setMessage("Review the exact selected report before opening it in Studio."); }
            catch (error) { setSelectionReview(null); setMessage(String(error)); }
          }}>Preview selected changes</button>
          <button type="button" disabled={!selected.length} onClick={resetSelection}>Clear selected changes</button>
          {selectedCurrent && <>
            <label>Exact selected comparison draft<textarea className="document-preview" readOnly value={selectedCurrent.report} /></label>
            <button type="button" onClick={() => {
              if (!disabled && current && screenTextSelectionMatches(selectedCurrent, current, baseline, text, selected)) {
                onStage(selectedCurrent.report, "Selected screenshot text changes");
              }
            }}>Open selected changes in Studio</button>
          </>}
        </section>}
      </>}
    </fieldset>
    {message && <p role="status">{message}</p>}
  </details>;
}
