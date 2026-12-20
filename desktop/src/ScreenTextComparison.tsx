import { useEffect, useMemo, useState } from "react";
import { compareScreenText, filterScreenTextChanges, selectedScreenTextChanges, screenComparisonMatches, screenTextSelectionMatches, selectScreenTextChanges,
  type ScreenTextComparison as Comparison, type ScreenTextSelection } from "./screen-text-comparison";
import { confirmScreenComparisonHandoff, prepareScreenComparisonHandoff, screenComparisonHasPrivatePatterns,
  type ScreenComparisonHandoff } from "./screen-comparison-handoff";
import { SCREEN_SENSITIVE_CATEGORIES } from "./screen-redaction";

const PAGE_SIZE = 25;

export default function ScreenTextComparison({ text, disabled, onStage }: {
  text: string; disabled: boolean; onStage: (content: string, title: string) => void;
}) {
  const [baseline, setBaseline] = useState("");
  const [review, setReview] = useState<Comparison | null>(null);
  const [message, setMessage] = useState("");
  const [selected, setSelected] = useState<number[]>([]);
  const [page, setPage] = useState(0);
  const [filter, setFilter] = useState("");
  const [kind, setKind] = useState<"all" | "added" | "removed">("all");
  const [selectionReview, setSelectionReview] = useState<ScreenTextSelection | null>(null);
  const [handoff, setHandoff] = useState<ScreenComparisonHandoff | null>(null);
  const [consent, setConsent] = useState(false);
  useEffect(() => { setHandoff(null); setConsent(false); }, [baseline, text, selected]);
  const current = useMemo(() => review && screenComparisonMatches(review, baseline, text) ? review : null, [review, baseline, text]);
  const selectedCurrent = useMemo(() => selectionReview && current &&
    screenTextSelectionMatches(selectionReview, current, baseline, text, selected) ? selectionReview : null,
  [selectionReview, current, baseline, text, selected]);
  const visibleChanges = useMemo(() => current ? filterScreenTextChanges(current.changes, filter, kind) : [],
    [current, filter, kind]);
  function resetSelection() {
    setSelected([]); setPage(0); setSelectionReview(null); setFilter(""); setKind("all");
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
  function reviewHandoff(indices: number[] | null) {
    if (disabled || !current) return;
    try {
      setHandoff(prepareScreenComparisonHandoff(baseline, text, indices)); setConsent(false);
      setMessage("Review the exact report for private details before opening it in Studio.");
    } catch (error) { setHandoff(null); setConsent(false); setMessage(String(error)); }
  }
  const handoffCurrent = useMemo(() => handoff && confirmScreenComparisonHandoff(handoff, baseline, text,
    handoff.indices === null ? null : selected) ? handoff : null, [handoff, baseline, text, selected]);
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
        <button type="button" onClick={() => reviewHandoff(null)} disabled={!current.changes.length}>Review full report for Studio</button>
        <button type="button" onClick={() => { setReview(null); resetSelection(); }}>Discard comparison preview</button>
        {current.changes.length > 0 && <section aria-label="Select changed lines for a smaller report">
          <h4>Select changes for Studio</h4>
          <p className="muted">Select only the lines you want to include. Unselected lines and images are excluded from the selected report. Selected text may still contain private information.</p>
          <label>Filter changed lines<input type="search" maxLength={200} value={filter} onChange={(event) => {
            setFilter(event.target.value); setPage(0);
          }} /></label>
          <label>Change type<select value={kind} onChange={(event) => {
            setKind(event.target.value as typeof kind); setPage(0);
          }}><option value="all">All changes</option><option value="added">Added</option>
            <option value="removed">Removed</option></select></label>
          <p role="status">{visibleChanges.length} matching lines. Selections remain when filtering.</p>
          <fieldset><legend>Changed lines · {selected.length} selected</legend>
            {visibleChanges.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE).map(({ change, index }) => {
              return <label key={index}><input type="checkbox" checked={selected.includes(index)} onChange={(event) => {
                const checked = event.target.checked;
                setSelected((items) => checked ? [...items, index] : items.filter((item) => item !== index));
                setSelectionReview(null);
              }} /> {change.kind === "added" ? "Current" : "Baseline"} line {change.line} · <span>{change.text || "(empty line)"}</span></label>;
            })}
          </fieldset>
          {visibleChanges.length > PAGE_SIZE && <div>
            <button type="button" disabled={page === 0} onClick={() => setPage((value) => value - 1)}>Previous changes</button>
            <span role="status">Page {page + 1} of {Math.ceil(visibleChanges.length / PAGE_SIZE)}</span>
            <button type="button" disabled={(page + 1) * PAGE_SIZE >= visibleChanges.length} onClick={() => setPage((value) => value + 1)}>Next changes</button>
          </div>}
          {selected.length > 0 && <section aria-label="Review selected changed lines">
            <h5>Selected lines across all filters</h5>
            <ul>{selectedScreenTextChanges(current.changes, selected).map(({ index, change }) => {
              return <li key={index}>{change.kind === "added" ? "Current" : "Baseline"} line {change.line} · {change.text || "(empty line)"}{" "}
                <button type="button" onClick={() => {
                  setSelected((items) => items.filter((item) => item !== index)); setSelectionReview(null);
                }}>Remove selected line {change.line}</button></li>;
            })}</ul>
          </section>}
          <button type="button" disabled={!selected.length} onClick={() => {
            if (!current || disabled) return;
            try { setSelectionReview(selectScreenTextChanges(current, selected)); setMessage("Review the exact selected report before opening it in Studio."); }
            catch (error) { setSelectionReview(null); setMessage(String(error)); }
          }}>Preview selected changes</button>
          <button type="button" disabled={!selected.length} onClick={resetSelection}>Clear selected changes</button>
          {selectedCurrent && <>
            <label>Exact selected comparison draft<textarea className="document-preview" readOnly value={selectedCurrent.report} /></label>
            <button type="button" onClick={() => {
              if (current && screenTextSelectionMatches(selectedCurrent, current, baseline, text, selected)) reviewHandoff(selected);
            }}>Review selected report for Studio</button>
          </>}
        </section>}
        {handoffCurrent && <section aria-label="Review comparison handoff">
          <h4>Review report for Studio</h4>
          <label>Exact report<textarea className="document-preview" readOnly value={handoffCurrent.report} /></label>
          <p className="muted">Pattern checks can miss private details. Review the entire report. Nothing is sent or saved by opening a Studio draft.</p>
          <ul>{SCREEN_SENSITIVE_CATEGORIES.map((category) => <li key={category}>{category} · {handoffCurrent.counts[category]} possible matches</li>)}</ul>
          {screenComparisonHasPrivatePatterns(handoffCurrent) && <p role="alert">Possible private patterns were found. Select other changed lines or revise the text before staging.</p>}
          <label className="checkbox-row"><input type="checkbox" checked={consent} onChange={(event) => setConsent(event.target.checked)} /> I reviewed the exact report for private details.</label>
          <button type="button" disabled={!consent || screenComparisonHasPrivatePatterns(handoffCurrent)} onClick={() => {
            if (disabled || !consent || screenComparisonHasPrivatePatterns(handoffCurrent) ||
                !confirmScreenComparisonHandoff(handoffCurrent, baseline, text, handoffCurrent.indices === null ? null : selected)) return;
            onStage(handoffCurrent.report, handoffCurrent.indices === null ? "Reviewed screenshot text changes" : "Selected screenshot text changes");
            setHandoff(null); setConsent(false);
          }}>Open reviewed report in Studio</button>
          <button type="button" onClick={() => { setHandoff(null); setConsent(false); }}>Discard handoff review</button>
        </section>}
      </>}
    </fieldset>
    {message && <p role="status">{message}</p>}
  </details>;
}
