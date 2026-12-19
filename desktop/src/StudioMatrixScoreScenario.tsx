import { useState } from "react";
import type { StudioMatrix } from "./studio-matrix";
import { previewMatrixScore, reviewedMatrixScore, type MatrixScorePreview } from "./studio-matrix-score-scenario";

export function StudioMatrixScoreScenario({ matrix, disabled, onApply }: {
  matrix: StudioMatrix; disabled: boolean; onApply: (criterion: number, scores: Array<number | null>) => void;
}) {
  const [criterion, setCriterion] = useState(0);
  const [option, setOption] = useState(0);
  const [score, setScore] = useState(3);
  const [preview, setPreview] = useState<MatrixScorePreview>();
  const [notice, setNotice] = useState("");
  const selectedCriterion = criterion < matrix.criteria.length ? criterion : 0;
  const selectedOption = option < matrix.options.length ? option : 0;
  const current = !!preview && preview.source === JSON.stringify(matrix);
  function clear() { setPreview(undefined); setNotice(""); }
  function review() {
    try { setPreview(previewMatrixScore(matrix, selectedCriterion, selectedOption, score)); setNotice("Review the totals before applying the proposed score."); }
    catch (error) { setPreview(undefined); setNotice(String(error)); }
  }
  function apply() {
    if (!preview || disabled) return;
    try {
      const change = reviewedMatrixScore(preview, matrix);
      onApply(change.criterion, change.scores);
      setPreview(undefined); setNotice("Score applied to the unsaved matrix. No Brain note was changed.");
    } catch (error) { setPreview(undefined); setNotice(String(error)); }
  }
  return <section className="candidate" aria-label="Decision matrix score scenarios">
    <h4>Test a different score</h4>
    <p>Preview one score change with weights and other scores held fixed. Totals are arithmetic, not evidence of the best option.</p>
    <label>Criterion<select disabled={disabled} value={selectedCriterion} onChange={(event) => { setCriterion(Number(event.target.value)); clear(); }}>
      {matrix.criteria.map((item, index) => <option key={index} value={index}>{item.label.trim() || `Criterion ${index + 1}`}</option>)}
    </select></label>
    <label>Option<select disabled={disabled} value={selectedOption} onChange={(event) => { setOption(Number(event.target.value)); clear(); }}>
      {matrix.options.map((item, index) => <option key={index} value={index}>{item.trim() || `Option ${index + 1}`}</option>)}
    </select></label>
    <label>Proposed score<select disabled={disabled} value={score} onChange={(event) => { setScore(Number(event.target.value)); clear(); }}>
      {[0, 1, 2, 3, 4, 5].map((value) => <option key={value} value={value}>{value}</option>)}
    </select></label>
    <button type="button" disabled={disabled} onClick={review}>Preview score scenario</button>
    {preview && !current && <p role="alert">The matrix changed. Preview the score scenario again.</p>}
    {preview && current && <div className="candidate">
      <h5>Reviewed score scenario</h5>
      <ul>{preview.before.map((item, index) => <li key={item.option}>{item.option}: {item.weighted}/{item.maximum} → {preview.after[index].weighted}/{preview.after[index].maximum}</li>)}</ul>
      <p>Highest totals before: {preview.beforeLeaders.join(", ")}. After: {preview.afterLeaders.join(", ")}.</p>
      <button type="button" disabled={disabled} onClick={apply}>Apply reviewed score to editor</button>
    </div>}
    <p role="status">{notice}</p>
  </section>;
}
