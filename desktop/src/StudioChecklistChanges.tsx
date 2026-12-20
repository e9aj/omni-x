import { useEffect, useRef, useState } from "react";
import { readStudioChecklistImport } from "./studio-checklist-import";
import { reviewChecklistChanges, reviewedChecklistChanges, type ChecklistChangeReview } from "./studio-checklist-changes";
import type { ChecklistControls } from "./studio-checklist-carry";

export function StudioChecklistChanges({ controls, disabled, onStage }: {
  controls: ChecklistControls; disabled: boolean; onStage: (content: string, title: string) => boolean;
}) {
  const [file, setFile] = useState<File>();
  const [review, setReview] = useState<ChecklistChangeReview>();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const generation = useRef(0);
  const latest = useRef({ controls, disabled });
  latest.current = { controls, disabled };
  useEffect(() => () => { generation.current++; }, []);
  const stale = !!review && JSON.stringify(review.target) !== JSON.stringify(controls);

  async function inspect() {
    if (!file || disabled || busy) return;
    const ticket = ++generation.current;
    const current = () => ticket === generation.current && !latest.current.disabled;
    setBusy(true); setReview(undefined); setNotice("");
    try {
      const source = await readStudioChecklistImport(file);
      if (!current()) return;
      setReview(reviewChecklistChanges(source, latest.current.controls));
      setNotice("Review the exact comparison report before staging.");
    } catch (error) { if (current()) setNotice(String(error)); }
    finally { if (ticket === generation.current) setBusy(false); }
  }
  async function stage() {
    if (!file || !review || disabled || busy || stale) return;
    const ticket = ++generation.current;
    const current = () => ticket === generation.current && !latest.current.disabled;
    setBusy(true); setNotice("");
    try {
      const report = await reviewedChecklistChanges(review, file, () => latest.current.controls, current);
      if (!current()) return;
      const staged = onStage(report, `${review.target.title.trim().slice(0, 92)} changes`);
      setNotice(staged ? "Comparison staged as an unsaved Studio draft. Checklist controls remain unchanged." : "Staging cancelled.");
    } catch (error) { if (current()) { setReview(undefined); setNotice(String(error)); } }
    finally { if (ticket === generation.current) setBusy(false); }
  }
  return <section className="candidate" aria-label="Compare checklist snapshots">
    <h4>Compare checklist progress</h4>
    <p>Compare a previous Studio checklist file with the current controls. Exact unique labels identify additions, removals, completions and reopenings. A renamed item appears as a removal and addition.</p>
    <label>Previous checklist snapshot<input type="file" accept=".md,text/markdown" disabled={disabled || busy} onChange={event => {
      const next = event.target.files?.[0]; event.target.value = ""; generation.current++;
      setFile(next); setReview(undefined); setNotice("");
    }} /></label>
    {file && <p>Selected file: {file.name}</p>}
    <button type="button" disabled={disabled || busy || !file} onClick={() => void inspect()}>Compare saved and current checklist</button>
    {review && <>
      <label>Exact comparison report<textarea className="document-preview" readOnly rows={10} value={review.report} /></label>
      {stale && <p role="alert">The current checklist changed. Compare again.</p>}
      <button type="button" disabled={disabled || busy || stale} onClick={() => void stage()}>Stage reviewed comparison in Studio</button>
      <button type="button" disabled={busy} onClick={() => { generation.current++; setReview(undefined); setNotice("Comparison discarded."); }}>Discard comparison</button>
    </>}
    {notice && <p role="status">{notice}</p>}
  </section>;
}
