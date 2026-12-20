import { useEffect, useRef, useState } from "react";
import { readStudioMatrixImport } from "./studio-matrix-import";
import type { StudioMatrix } from "./studio-matrix";
import { applyReviewedMatrixCarry, previewSelectedMatrixCarry, reviewMatrixCarry, type MatrixCarryReview } from "./studio-matrix-carry";

export function StudioMatrixCarry({ matrix, disabled, onApply }: {
  matrix: StudioMatrix; disabled: boolean; onApply: (matrix: StudioMatrix) => void;
}) {
  const [file, setFile] = useState<File>();
  const [review, setReview] = useState<MatrixCarryReview>();
  const [selected, setSelected] = useState<string[]>([]);
  const [preview, setPreview] = useState<ReturnType<typeof previewSelectedMatrixCarry>>();
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const generation = useRef(0);
  useEffect(() => () => { ++generation.current; }, []);
  const latest = useRef({ matrix, disabled });
  latest.current = { matrix, disabled };
  const stale = !!review && review.target !== JSON.stringify(matrix);

  async function compare() {
    if (!file || disabled || busy) return;
    const ticket = ++generation.current;
    const active = () => ticket === generation.current && !latest.current.disabled;
    setBusy(true); setReview(undefined); setPreview(undefined); setSelected([]); setConfirmed(false); setNotice("");
    try {
      const source = await readStudioMatrixImport(file);
      if (!active()) return;
      const result = reviewMatrixCarry(source, latest.current.matrix);
      setReview(result); setNotice(result.changes.length ? "Select changes to preview their effect." : "No matching weights or scores differ.");
    } catch (error) { if (active()) setNotice(String(error)); }
    finally { if (ticket === generation.current) setBusy(false); }
  }
  function previewChanges() {
    if (!review || disabled || busy) return;
    try {
      setPreview(previewSelectedMatrixCarry(review, selected, matrix)); setConfirmed(false);
      setNotice("Review the selected changes and resulting totals before applying.");
    } catch (error) { setPreview(undefined); setConfirmed(false); setNotice(String(error)); }
  }
  async function apply() {
    if (!file || !review || !preview || !confirmed || disabled || busy || stale) return;
    const ticket = ++generation.current;
    const active = () => ticket === generation.current && !latest.current.disabled;
    setBusy(true); setNotice("");
    try {
      const next = await applyReviewedMatrixCarry(review, preview, file, () => latest.current.matrix, active);
      if (!active()) return;
      onApply(next); setReview(undefined); setPreview(undefined); setSelected([]); setConfirmed(false);
      setNotice("Selected weights and scores applied to the unsaved matrix. No Brain note was changed.");
    } catch (error) {
      if (active()) { setPreview(undefined); setConfirmed(false); setNotice(String(error)); }
    } finally { if (ticket === generation.current) setBusy(false); }
  }
  return <section className="candidate" aria-label="Carry forward matrix inputs">
    <h4>Carry forward selected matrix inputs</h4>
    <p className="muted">Complete the current matrix first, then compare a local Studio snapshot. Only matching titles, criteria and option names qualify. Names and notes stay unchanged.</p>
    <label>Previous matrix file<input type="file" accept=".md,text/markdown" disabled={disabled || busy} onChange={event => {
      const next = event.target.files?.[0]; event.target.value = ""; ++generation.current;
      setFile(next); setReview(undefined); setPreview(undefined); setSelected([]); setConfirmed(false); setNotice("");
    }} /></label>
    {file && <p>Selected file: {file.name}</p>}
    <button type="button" disabled={disabled || busy || !file} onClick={() => void compare()}>Compare matrix inputs</button>
    {review && <>
      <label>Exact previous snapshot<textarea className="document-preview" readOnly rows={8} value={review.source.text} /></label>
      {stale && <p role="alert">The current matrix changed. Compare again.</p>}
      <ul>{review.changes.map(change => <li key={change.key}><label className="checkbox-row">
        <input type="checkbox" disabled={disabled || busy || stale} checked={selected.includes(change.key)} onChange={event => {
          setSelected(event.target.checked ? [...selected, change.key] : selected.filter(key => key !== change.key));
          setPreview(undefined); setConfirmed(false);
        }} /> {change.label} · {change.optionLabel === null ? "Weight" : change.optionLabel + " score"}: {change.before} → {change.after}
      </label></li>)}</ul>
      <button type="button" disabled={disabled || busy || stale || !selected.length} onClick={previewChanges}>Preview selected changes</button>
    </>}
    {preview && !stale && <>
      <h5>Reviewed totals</h5>
      <ul>{preview.before.map((item, index) => <li key={item.option}>{item.option}: {item.weighted}/{item.maximum} → {preview.after[index].weighted}/{preview.after[index].maximum}</li>)}</ul>
      <p>Totals are arithmetic based on your inputs.</p>
      <label className="checkbox-row"><input type="checkbox" checked={confirmed} disabled={disabled || busy} onChange={event => setConfirmed(event.target.checked)} /> I reviewed these changes and totals.</label>
      <button type="button" disabled={disabled || busy || !confirmed} onClick={() => void apply()}>Apply reviewed inputs to editor</button>
    </>}
    {review && <button type="button" disabled={busy} onClick={() => {
      ++generation.current; setReview(undefined); setPreview(undefined); setSelected([]); setConfirmed(false); setNotice("Comparison discarded.");
    }}>Discard comparison</button>}
    {notice && <p role="status">{notice}</p>}
  </section>;
}
