import { useRef, useState } from "react";
import { readStudioChecklistImport } from "./studio-checklist-import";
import { applyReviewedChecklistCarry, reviewChecklistCarry, type ChecklistCarryReview, type ChecklistControls } from "./studio-checklist-carry";

export function StudioChecklistCarry({ controls, disabled, onApply }: {
  controls: ChecklistControls; disabled: boolean; onApply: (value: ChecklistControls) => void;
}) {
  const [file, setFile] = useState<File>();
  const [review, setReview] = useState<ChecklistCarryReview>();
  const [selected, setSelected] = useState<number[]>([]);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const generation = useRef(0);
  const latest = useRef({ controls, disabled });
  latest.current = { controls, disabled };
  const stale = !!review && JSON.stringify(review.target) !== JSON.stringify(controls);

  async function inspect() {
    if (!file || disabled || busy) return;
    const ticket = ++generation.current;
    const current = () => ticket === generation.current && !latest.current.disabled;
    setBusy(true); setReview(undefined); setSelected([]); setNotice("");
    try {
      const source = await readStudioChecklistImport(file);
      if (current()) {
        const result = reviewChecklistCarry(source, latest.current.controls);
        setReview(result);
        setNotice(result.matches.length ? "Review each matching item before choosing which to carry forward." : "No unique completed items match the current checklist.");
      }
    } catch (error) { if (current()) setNotice(String(error)); }
    finally { if (ticket === generation.current) setBusy(false); }
  }

  async function apply() {
    if (!file || !review || disabled || busy || stale || !selected.length) return;
    const ticket = ++generation.current;
    const current = () => ticket === generation.current && !latest.current.disabled;
    setBusy(true); setNotice("");
    try {
      const result = await applyReviewedChecklistCarry(review, selected, file, () => latest.current.controls, current);
      if (!current()) return;
      onApply(result);
      setReview(undefined); setSelected([]); setNotice("Selected items marked complete in the current controls. No file or Brain note was changed.");
    } catch (error) { if (current()) { setReview(undefined); setSelected([]); setNotice(String(error)); } }
    finally { if (ticket === generation.current) setBusy(false); }
  }

  return <section className="candidate" aria-label="Carry forward checklist progress">
    <h4>Carry forward completed items</h4>
    <p className="muted">Compare an unchanged local Studio checklist with the current controls. Only unique, identically named items in the same titled checklist can be selected.</p>
    <label>Previous checklist file<input type="file" accept=".md,text/markdown" disabled={disabled || busy} onChange={(event) => {
      const next = event.target.files?.[0]; event.target.value = ""; generation.current++;
      setFile(next); setReview(undefined); setSelected([]); setNotice("");
    }} /></label>
    {file && <p>Selected file: {file.name}</p>}
    <button type="button" disabled={disabled || busy || !file} onClick={() => void inspect()}>Compare checklist progress</button>
    {review && <>
      <label>Exact previous snapshot<textarea className="document-preview" readOnly rows={8} value={review.source.text} /></label>
      <ul>{review.matches.map((match) => <li key={match.targetIndex}><label className="checkbox-row">
        <input type="checkbox" checked={selected.includes(match.targetIndex)} disabled={disabled || busy || stale}
          onChange={(event) => setSelected(event.target.checked ? [...selected, match.targetIndex] : selected.filter((index) => index !== match.targetIndex))} />
        Mark current item {match.targetIndex + 1} complete: {match.text}
      </label></li>)}</ul>
      {stale && <p role="status">The current checklist changed. Compare again.</p>}
      <button type="button" disabled={disabled || busy || stale || !selected.length} onClick={() => void apply()}>Apply selected progress</button>
      <button type="button" disabled={busy} onClick={() => { generation.current++; setReview(undefined); setSelected([]); setNotice("Comparison discarded."); }}>Discard comparison</button>
    </>}
    {notice && <p role="status">{notice}</p>}
  </section>;
}
