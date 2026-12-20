import { useState } from "react";
import type { SecurityAssessment, SecurityFinding } from "./security-types";
import { securityFixReviewMatches, securityFixReviewSnapshot } from "./security-fix-review";

export function SecurityFixReview({ assessment, finding, disabled, onConfirm }: {
  assessment: SecurityAssessment; finding: SecurityFinding; disabled: boolean; onConfirm: () => void;
}) {
  const [snapshot, setSnapshot] = useState<string | null>(null);
  const [acknowledged, setAcknowledged] = useState(false);
  const available = securityFixReviewSnapshot(assessment, finding);
  const current = securityFixReviewMatches(snapshot, assessment, finding);
  const remediation = finding.remediation;
  if (remediation?.approval_current !== true) return <p className="muted">The saved plan approval is missing or superseded. Withdraw approval and review the current plan before recording a fix.</p>;
  if (finding.latest_retest && (finding.latest_retest.outcome !== "pass" || finding.latest_retest.after_plan_approval !== true)) return <p className="muted">A passing structured retest for the current approved plan and a fresh verification note are required before reviewing a fix.</p>;
  if (!available || !remediation) return <p className="muted">A current saved verification note and approved plan are required before reviewing a fix.</p>;
  return <section className="candidate" aria-label="Review saved fix evidence">
    {!current ? <button type="button" disabled={disabled} onClick={() => { setSnapshot(available); setAcknowledged(false); }}>Review saved fix evidence</button> : <>
      <h4>Review saved fix evidence</h4>
      <p className="muted">These are saved assessor records. OMNI-X has not independently verified the fix. Check the exact finding and verification note against your own evidence.</p>
      <dl><dt>Finding</dt><dd>{finding.title} · {finding.severity} · {finding.target}</dd>
        <dt>Summary</dt><dd>{finding.summary}</dd><dt>Recommended action</dt><dd>{finding.recommendation}</dd>
        <dt>Approved owner</dt><dd>{remediation.owner}</dd><dt>Due date</dt><dd>{remediation.due_date || "Not set"}</dd>
        <dt>Approved plan</dt><dd>{remediation.plan}</dd><dt>Saved verification note</dt><dd>{remediation.verification_note}</dd></dl>
      <label><input type="checkbox" aria-label="Confirm independently checked saved fix evidence" checked={acknowledged} disabled={disabled} onChange={(event) => setAcknowledged(event.target.checked)} /> I independently checked this finding against the saved verification note and confirm it is fixed.</label>
      <button type="button" disabled={disabled || !acknowledged} onClick={() => {
        if (disabled || !acknowledged || !securityFixReviewMatches(snapshot, assessment, finding)) return;
        setSnapshot(null); setAcknowledged(false); onConfirm();
      }}>Record user-verified fix</button>
      <button type="button" disabled={disabled} onClick={() => { setSnapshot(null); setAcknowledged(false); }}>Cancel fix review</button>
    </>}
  </section>;
}
