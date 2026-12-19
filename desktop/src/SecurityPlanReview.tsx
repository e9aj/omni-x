import { useState } from "react";
import type { SecurityAssessment, SecurityFinding } from "./security-types";
import { securityPlanReviewMatches, securityPlanReviewSnapshot } from "./security-plan-review";

export function SecurityPlanReview({ assessment, finding, disabled, onConfirm }: {
  assessment: SecurityAssessment; finding: SecurityFinding; disabled: boolean; onConfirm: () => void;
}) {
  const [snapshot, setSnapshot] = useState<string | null>(null);
  const [acknowledged, setAcknowledged] = useState(false);
  const available = securityPlanReviewSnapshot(assessment, finding);
  const current = securityPlanReviewMatches(snapshot, assessment, finding);
  const plan = finding.remediation;
  if (!available || !plan) return <p className="muted">Save a remediation owner and plan before reviewing approval.</p>;
  return <section className="candidate" aria-label="Review saved remediation plan">
    {!current ? <button type="button" disabled={disabled} onClick={() => { setSnapshot(available); setAcknowledged(false); }}>Review saved remediation plan</button> : <>
      <h4>Review saved remediation plan</h4>
      <p className="muted">Approval records your review of this saved plan. It does not execute the plan or verify a fix.</p>
      <dl><dt>Finding</dt><dd>{finding.title} · {finding.severity} · {finding.target}</dd>
        <dt>Summary</dt><dd>{finding.summary}</dd><dt>Recommended action</dt><dd>{finding.recommendation}</dd>
        <dt>Owner reference</dt><dd>{plan.owner}</dd><dt>Due date</dt><dd>{plan.due_date || "Not set"}</dd>
        <dt>Proposed plan</dt><dd>{plan.plan}</dd></dl>
      <label><input type="checkbox" checked={acknowledged} disabled={disabled} onChange={(event) => setAcknowledged(event.target.checked)} /> I reviewed this saved owner, due date and plan for the finding.</label>
      <button type="button" disabled={disabled || !acknowledged} onClick={() => {
        if (disabled || !acknowledged || !securityPlanReviewMatches(snapshot, assessment, finding)) return;
        setSnapshot(null); setAcknowledged(false); onConfirm();
      }}>Approve reviewed plan</button>
      <button type="button" disabled={disabled} onClick={() => { setSnapshot(null); setAcknowledged(false); }}>Cancel plan review</button>
    </>}
  </section>;
}
