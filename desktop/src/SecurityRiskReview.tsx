import { useState, type FormEvent } from "react";
import type { SecurityAssessment, SecurityFinding } from "./security-types";
import { securityRiskReviewSnapshot, type RiskReviewMode } from "./security-risk-review";

export function SecurityRiskReview({ assessment, finding, mode, disabled, onConfirm }: {
  assessment: SecurityAssessment; finding: SecurityFinding; mode: RiskReviewMode; disabled: boolean;
  onConfirm: (event: FormEvent<HTMLFormElement>) => Promise<void>;
}) {
  const [rationale, setRationale] = useState(mode === "renew" ? finding.risk_acceptance?.rationale ?? "" : "");
  const [due, setDue] = useState("");
  const [snapshot, setSnapshot] = useState<string | null>(null);
  const [acknowledged, setAcknowledged] = useState(false);
  const [notice, setNotice] = useState("");
  const today = new Date().toISOString().slice(0, 10);
  const lastDay = new Date(Date.parse(today + "T00:00:00Z") + 366 * 86_400_000).toISOString().slice(0, 10);
  const current = securityRiskReviewSnapshot(assessment, finding, mode, rationale, due, today);
  const reviewing = !!snapshot && snapshot === current;
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (disabled) return;
    if (!reviewing) {
      if (!current) { setNotice("Enter a bounded rationale and a review date within one year."); return; }
      setSnapshot(current); setAcknowledged(false); setNotice(""); return;
    }
    if (!acknowledged || snapshot !== securityRiskReviewSnapshot(assessment, finding, mode, rationale, due, today)) return;
    void onConfirm(event);
  }
  return <form className="council-form" aria-label={`${mode === "renew" ? "Renew risk review" : "Accept risk"} for ${finding.title}`}
    onSubmit={submit}>
    <strong>{mode === "renew" ? "Review accepted risk" : "Owner risk decision"}</strong>
    <label>{mode === "renew" ? "Fresh owner rationale" : "Reason for accepting this risk"}
      <textarea name="rationale" minLength={20} maxLength={500} rows={3} required readOnly={reviewing} value={rationale}
        onChange={(event) => { setRationale(event.target.value); setSnapshot(null); setAcknowledged(false); }} /></label>
    <label>Review again by<input name="review_due_date" type="date" min={today} max={lastDay} required readOnly={reviewing}
      value={due} onChange={(event) => { setDue(event.target.value); setSnapshot(null); setAcknowledged(false); }} /></label>
    <small>Do not enter credentials or personal contact details. Risk acceptance leaves the finding in the report and does not verify a fix.</small>
    {!reviewing ? <button type="submit" disabled={disabled}>Review proposed risk decision</button> : <section className="candidate" aria-label="Exact risk decision review">
      <h4>Review saved finding and proposed decision</h4>
      <dl><dt>Finding</dt><dd>{finding.title} · {finding.severity} · {finding.target} · {finding.state}</dd>
        <dt>Summary</dt><dd>{finding.summary}</dd><dt>Recommended action</dt><dd>{finding.recommendation}</dd>
        {mode === "renew" && finding.risk_acceptance && <><dt>Previous rationale</dt><dd>{finding.risk_acceptance.rationale}</dd>
          <dt>Previous review date</dt><dd>{finding.risk_acceptance.review_due_date}</dd></>}
        <dt>Proposed rationale</dt><dd>{rationale.trim()}</dd><dt>Next review</dt><dd>{due}</dd></dl>
      <label><input type="checkbox" name={mode === "renew" ? "owner_acknowledged" : undefined} required checked={acknowledged}
        onChange={(event) => setAcknowledged(event.target.checked)} /> I reviewed this exact finding and accept the remaining risk until the stated review date.</label>
      <button type="submit" disabled={disabled || !acknowledged}>{mode === "renew" ? "Renew owner review" : "Record owner risk acceptance"}</button>
      <button type="button" disabled={disabled} onClick={() => { setSnapshot(null); setAcknowledged(false); }}>Edit decision</button>
    </section>}
    {notice && <p role="status">{notice}</p>}
  </form>;
}
