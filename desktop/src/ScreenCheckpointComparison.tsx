import { useEffect, useState } from "react";
import { compareScreenText, screenComparisonMatches, type ScreenTextComparison, type ScreenTextSelection } from "./screen-text-comparison";
import { confirmCheckpointChanges, prepareCheckpointChanges } from "./screen-checkpoint-comparison";
import ScreenRecoveredMergeReview from "./ScreenRecoveredMergeReview";

const PAGE_SIZE = 15;

export default function ScreenCheckpointComparison({ baseline, current, disabled, onStage, onApply, localFiles = false }: {
  baseline: string; current: string; disabled: boolean; onStage: (content: string, title: string) => boolean; onApply: (text: string) => void; localFiles?: boolean;
}) {
  const [comparison, setComparison] = useState<ScreenTextComparison | null>(null);
  const [selected, setSelected] = useState<number[]>([]);
  const [selection, setSelection] = useState<ScreenTextSelection | null>(null);
  const [consent, setConsent] = useState(false);
  const [page, setPage] = useState(0);
  const [notice, setNotice] = useState("");
  useEffect(() => { setComparison(null); setSelected([]); setSelection(null); setConsent(false); setPage(0); setNotice(""); }, [baseline, current]);
  const fresh = comparison && screenComparisonMatches(comparison, baseline, current) ? comparison : null;
  const ready = !!(fresh && selection && confirmCheckpointChanges(selection, fresh, baseline, current, selected));

  function compare() {
    if (disabled) return;
    try {
      setComparison(compareScreenText(baseline, current)); setSelected([]); setSelection(null); setConsent(false); setPage(0);
      setNotice("Comparison prepared locally. Select only the changed lines you want to review.");
    } catch (error) { setComparison(null); setNotice(error instanceof Error ? error.message : "Comparison unavailable."); }
  }
  function preview() {
    if (disabled || !fresh) return;
    try { setSelection(prepareCheckpointChanges(fresh, baseline, current, selected)); setConsent(false); setNotice("Review the exact selected report before staging."); }
    catch (error) { setSelection(null); setConsent(false); setNotice(error instanceof Error ? error.message : "Selected report unavailable."); }
  }
  if (!baseline.trim() || !current.trim()) return null;
  return <details className="candidate">
    <summary>{localFiles ? "Compare two local text checkpoints" : "Compare recovered text with the current screenshot review"}</summary>
    <p className="muted">{localFiles ? "Compare the recovered draft as the baseline with the second checkpoint. This reads no image and changes neither file." : "Compare the edited checkpoint as the baseline with the current reviewed text. This reads no image and changes neither text."} Changed lines may contain private information.</p>
    <fieldset disabled={disabled}>
      <legend>Local checkpoint comparison</legend>
      <button type="button" onClick={compare}>Compare these text snapshots</button>
      {fresh && <>
        <p>{fresh.unchanged} unchanged lines · {fresh.changes.length} changed lines</p>
        {fresh.changes.length > 0 && <>
          <fieldset><legend>Select changed lines · {selected.length} selected</legend>
            {fresh.changes.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE).map((change, offset) => {
              const index = page * PAGE_SIZE + offset;
              return <label className="checkbox-row" key={index}><input type="checkbox" checked={selected.includes(index)} onChange={(event) => {
                const checked = event.target.checked;
                setSelected((items) => checked ? [...items, index] : items.filter((item) => item !== index)); setSelection(null); setConsent(false);
              }} />{change.kind === "added" ? "Current" : "Checkpoint"} line {change.line} · {change.text || "(empty line)"}</label>;
            })}
          </fieldset>
          {fresh.changes.length > PAGE_SIZE && <div><button type="button" disabled={!page} onClick={() => setPage(page - 1)}>Previous changes</button>
            <span> Page {page + 1} of {Math.ceil(fresh.changes.length / PAGE_SIZE)} </span>
            <button type="button" disabled={(page + 1) * PAGE_SIZE >= fresh.changes.length} onClick={() => setPage(page + 1)}>Next changes</button></div>}
          <button type="button" disabled={!selected.length} onClick={preview}>Preview selected changes</button>
        </>}
        {selection && ready && <>
          <label>Exact selected report<textarea className="document-preview" readOnly value={selection.report} /></label>
          <label className="checkbox-row"><input type="checkbox" checked={consent} onChange={(event) => setConsent(event.target.checked)} /> I reviewed this report for accuracy and private details.</label>
          <button type="button" disabled={!consent} onClick={() => {
            if (disabled || !consent || !fresh || !confirmCheckpointChanges(selection, fresh, baseline, current, selected)) return;
            if (onStage(selection.report, localFiles ? "Selected checkpoint text changes" : "Selected screenshot text changes")) { setConsent(false); setNotice("Selected changes opened as an unsaved Studio draft. Nothing was sent or saved."); }
          }}>Open reviewed changes in Studio</button>
        </>}
      </>}
    </fieldset>
    <ScreenRecoveredMergeReview baseline={baseline} current={current} disabled={disabled} onApply={onApply} />
    {notice && <p role="status">{notice}</p>}
  </details>;
}
