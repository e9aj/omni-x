import { useState } from "react";
import type { StudioMatrix } from "./studio-matrix";
import { previewMatrixWeight, reviewedMatrixWeight, type MatrixWeightPreview } from "./studio-matrix-scenario";

export function StudioMatrixScenario({ matrix, disabled, onApply }: {
  matrix: StudioMatrix; disabled: boolean; onApply: (criterion: number, weight: number) => void;
}) {
  const [criterion, setCriterion] = useState(0);
  const [weight, setWeight] = useState(3);
  const [preview, setPreview] = useState<MatrixWeightPreview>();
  const [notice, setNotice] = useState("");
  const current = !!preview && preview.source === JSON.stringify(matrix);
  const selected = criterion < matrix.criteria.length ? criterion : 0;
  function review() {
    try { setPreview(previewMatrixWeight(matrix, selected, weight)); setNotice("Review the arithmetic before applying this weight to the editor."); }
    catch (error) { setPreview(undefined); setNotice(String(error)); }
  }
  function apply() {
    if (!preview || disabled) return;
    try {
      const change = reviewedMatrixWeight(preview, matrix);
      onApply(change.criterion, change.weight);
      setPreview(undefined); setNotice("Weight applied to the unsaved matrix controls. No Brain note was changed.");
    } catch (error) { setPreview(undefined); setNotice(String(error)); }
  }
  return <section className="candidate" aria-label="Decision matrix weight scenarios">
    <h4>Test a different weight</h4>
    <p>Compare one weight change with the current matrix. Scores stay fixed. The scenario is local and does not save a note.</p>
    <label>Criterion<select value={selected} disabled={disabled || !matrix.criteria.length} onChange={(event) => {
      setCriterion(Number(event.target.value)); setPreview(undefined); setNotice("");
    }}>{matrix.criteria.map((item, index) => <option key={index} value={index}>{item.label.trim() || `Criterion ${index + 1}`}</option>)}</select></label>
    <label>Proposed weight<select value={weight} disabled={disabled} onChange={(event) => {
      setWeight(Number(event.target.value)); setPreview(undefined); setNotice("");
    }}>{[1, 2, 3, 4, 5].map((value) => <option key={value} value={value}>{value}</option>)}</select></label>
    <button type="button" disabled={disabled || !matrix.criteria.length} onClick={review}>Preview weight scenario</button>
    {preview && !current && <p role="alert">The matrix changed. Preview the scenario again.</p>}
    {preview && current && <div className="candidate">
      <h5>Reviewed scenario</h5>
      <ul>{preview.before.map((item, index) => <li key={item.option}>{item.option}: {item.weighted}/{item.maximum} → {preview.after[index].weighted}/{preview.after[index].maximum}</li>)}</ul>
      <p>Highest totals before: {preview.beforeLeaders.join(", ")}. After: {preview.afterLeaders.join(", ")}.</p>
      <p className="muted">Ties are retained. Totals do not establish which option is best.</p>
      <button type="button" disabled={disabled} onClick={apply}>Apply reviewed weight to editor</button>
    </div>}
    <p role="status">{notice}</p>
  </section>;
}
