import { useEffect, useRef, useState } from "react";
import { readStudioMatrixImport } from "./studio-matrix-import";
import { reviewMatrixChanges, reviewedMatrixChanges, type MatrixChangeReview } from "./studio-matrix-changes";
import type { StudioMatrix } from "./studio-matrix";

export function StudioMatrixChanges({ matrix, disabled, onStage }: {
  matrix: StudioMatrix; disabled: boolean; onStage: (content: string, title: string) => boolean;
}) {
  const [file, setFile] = useState<File>();
  const [review, setReview] = useState<MatrixChangeReview>();
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const generation = useRef(0);
  const latest = useRef({ matrix, disabled });
  latest.current = { matrix, disabled };
  useEffect(() => () => { ++generation.current; }, []);
  const stale = !!review && JSON.stringify(review.target) !== JSON.stringify(matrix);

  async function compare() {
    if (!file || disabled || busy) return;
    const ticket = ++generation.current;
    const active = () => ticket === generation.current && !latest.current.disabled;
    setBusy(true); setReview(undefined); setConfirmed(false); setNotice("");
    try {
      const source = await readStudioMatrixImport(file);
      if (!active()) return;
      setReview(reviewMatrixChanges(source, latest.current.matrix));
      setNotice("Review the exact comparison report before staging it.");
    } catch (error) { if (active()) setNotice(String(error)); }
    finally { if (ticket === generation.current) setBusy(false); }
  }
  async function stage() {
    if (!file || !review || !confirmed || disabled || busy || stale) return;
    const ticket = ++generation.current;
    const active = () => ticket === generation.current && !latest.current.disabled;
    setBusy(true); setNotice("");
    try {
      const report = await reviewedMatrixChanges(review, file, () => latest.current.matrix, active);
      if (!active()) return;
      const staged = onStage(report, `${review.target.title.trim().slice(0, 90)} changes`);
      setConfirmed(false);
      setNotice(staged ? "Comparison staged as an unsaved Studio draft. The matrix and Brain notes remain unchanged." : "Staging cancelled. The matrix remains unchanged.");
    } catch (error) { if (active()) { setReview(undefined); setConfirmed(false); setNotice(String(error)); } }
    finally { if (ticket === generation.current) setBusy(false); }
  }
  return <details className="candidate">
    <summary>Compare decision matrix versions</summary>
    <p>Compare a selected Studio snapshot with the current complete matrix. The report includes both sets of inputs and weighted totals. Exact names identify matches, and ties share a rank. Nothing is sent or saved.</p>
    <label>Previous matrix snapshot<input type="file" accept=".md,text/markdown" disabled={disabled || busy} onChange={event => {
      const next = event.target.files?.[0]; event.target.value = ""; ++generation.current;
      setFile(next); setReview(undefined); setConfirmed(false); setNotice("");
    }} /></label>
    {file && <p>Selected file: {file.name}</p>}
    <button type="button" disabled={disabled || busy || !file} onClick={() => void compare()}>Compare matrix versions</button>
    {review && <>
      {stale && <p role="alert">The current matrix changed. Compare again.</p>}
      <label>Exact comparison report<textarea className="document-preview" readOnly rows={12} value={review.report} /></label>
      <label className="checkbox-row"><input type="checkbox" checked={confirmed} disabled={disabled || busy || stale}
        onChange={event => setConfirmed(event.target.checked)} /> I reviewed the report and its included inputs.</label>
      <button type="button" disabled={disabled || busy || stale || !confirmed} onClick={() => void stage()}>Stage unsaved comparison in Studio</button>
      <button type="button" disabled={busy} onClick={() => { ++generation.current; setReview(undefined); setConfirmed(false); setNotice("Comparison discarded."); }}>Discard comparison</button>
    </>}
    {notice && <p role="status">{notice}</p>}
  </details>;
}
