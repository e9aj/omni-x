import { useState } from "react";
import type { StudioMatrix } from "./studio-matrix";
import { matrixScoreThreshold, previewThresholdScore, applyThresholdScore, type MatrixThreshold } from "./studio-matrix-threshold";
import type { MatrixScorePreview } from "./studio-matrix-score-scenario";

export function StudioMatrixThreshold({ matrix, disabled, onApply }: {
  matrix: StudioMatrix; disabled: boolean; onApply: (criterion: number, scores: Array<number | null>) => void;
}) {
  const [criterion, setCriterion] = useState(0);
  const [option, setOption] = useState(0);
  const [analysis, setAnalysis] = useState<MatrixThreshold>();
  const [preview, setPreview] = useState<MatrixScorePreview>();
  const [notice, setNotice] = useState("");
  const selectedCriterion = criterion < matrix.criteria.length ? criterion : 0;
  const selectedOption = option < matrix.options.length ? option : 0;
  const current = analysis?.source === JSON.stringify(matrix);
  const clear = () => { setAnalysis(undefined); setPreview(undefined); setNotice(""); };
  function analyse() {
    clear();
    try { setAnalysis(matrixScoreThreshold(matrix, selectedCriterion, selectedOption)); }
    catch (error) { setNotice(String(error)); }
  }
  function inspect(score: number) {
    if (!analysis || disabled) return;
    try { setPreview(previewThresholdScore(analysis, matrix, score)); setNotice("Review the proposed score before applying it."); }
    catch (error) { setPreview(undefined); setNotice(String(error)); }
  }
  function apply() {
    if (!preview || disabled) return;
    try {
      const change = applyThresholdScore(preview, matrix);
      onApply(change.criterion, change.scores); clear(); setNotice("Score applied to the unsaved editor. No Brain note was changed.");
    } catch (error) { setPreview(undefined); setNotice(String(error)); }
  }
  const threshold = (value: number | null) => value === null ? "Not achievable with a score from 0 to 5" : `${value}/5`;
  return <section className="candidate" aria-label="Decision matrix score thresholds">
    <h4>Find a score threshold</h4>
    <p>Find the lowest score for one option on one criterion to reach or exceed the highest other total. All other inputs remain fixed. This is arithmetic, not a recommendation.</p>
    <label>Criterion<select disabled={disabled || !matrix.criteria.length} value={selectedCriterion} onChange={event => {
      setCriterion(Number(event.target.value)); clear();
    }}>{matrix.criteria.map((item, index) => <option key={index} value={index}>{item.label || `Criterion ${index + 1}`}</option>)}</select></label>
    <label>Option<select disabled={disabled || !matrix.options.length} value={selectedOption} onChange={event => {
      setOption(Number(event.target.value)); clear();
    }}>{matrix.options.map((item, index) => <option key={index} value={index}>{item || `Option ${index + 1}`}</option>)}</select></label>
    <button type="button" disabled={disabled} onClick={analyse}>Analyse score thresholds</button>
    {analysis && !current && <p role="alert">The matrix changed. Analyse thresholds again.</p>}
    {analysis && current && <div>
      <p>Current score {analysis.current}/5 · highest other total {analysis.competitor}.</p>
      <p>Exact tie: {threshold(analysis.tie)}. At least tied: {threshold(analysis.atLeastTie)}. Sole lead: {threshold(analysis.soleLead)}.</p>
      <ul>{analysis.possibilities.map(item => <li key={item.score}>{item.score}/5 → {item.total} weighted points</li>)}</ul>
      {analysis.atLeastTie !== null && <button type="button" disabled={disabled} onClick={() => inspect(analysis.atLeastTie!)}>Preview minimum at least tied score</button>}
      {analysis.soleLead !== null && <button type="button" disabled={disabled} onClick={() => inspect(analysis.soleLead!)}>Preview minimum sole lead score</button>}
    </div>}
    {preview && current && <div>
      <h5>Reviewed score change</h5>
      <p>{matrix.options[preview.option]} · {matrix.criteria[preview.criterion]?.label} · proposed {preview.score}/5.</p>
      <ul>{preview.before.map((item, index) => <li key={item.option}>{item.option}: {item.weighted} → {preview.after[index].weighted}</li>)}</ul>
      <button type="button" disabled={disabled} onClick={apply}>Apply reviewed threshold score to editor</button>
    </div>}
    {notice && <p role="status">{notice}</p>}
  </section>;
}
