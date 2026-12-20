import type { SecurityAssessment } from "./security-types";
import type { RetestComparison } from "./guardian-retest-comparison";

const uuid = /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/;

/** Create a local draft from reviewed observations without copying their free text. */
export function guardianRetestFollowup(assessment: SecurityAssessment, findingId: string,
  comparison: RetestComparison, now = Date.now() / 1000) {
  const { baseline, current, samePlan, sameMethod, sameReference } = comparison;
  const finding = assessment.findings.find(item => item.id === findingId);
  if (!uuid.test(assessment.id) || !uuid.test(findingId) || !finding || finding.assessment_id !== assessment.id ||
      assessment.findings.filter(item => item.id === findingId).length !== 1 ||
      !Number.isFinite(assessment.updated) || assessment.updated <= 0 || !Number.isFinite(finding.updated) || finding.updated <= 0 ||
      !["critical", "high", "medium", "low", "informational"].includes(finding.severity) ||
      !["pass", "fail", "inconclusive"].includes(baseline.outcome) || !["pass", "fail", "inconclusive"].includes(current.outcome) ||
      !assessment.targets.includes(finding.target) || !["authorised", "active", "paused"].includes(assessment.state) ||
      !Number.isFinite(now) || now <= 0 || typeof assessment.authorization_expires !== "number" ||
      !Number.isFinite(assessment.authorization_expires) || assessment.authorization_expires <= now ||
      baseline.assessment_id !== assessment.id || current.assessment_id !== assessment.id ||
      baseline.finding_id !== findingId || current.finding_id !== findingId ||
      baseline.updated !== finding.updated || current.updated !== finding.updated ||
      !Number.isSafeInteger(baseline.event_id) || baseline.event_id <= 0 ||
      !Number.isSafeInteger(current.event_id) || current.event_id <= baseline.event_id) {
    throw new Error("The saved finding or its authorisation changed. Review the retests again.");
  }
  const text = ["Prepare a local defensive review of the saved Guardian retests.",
    `Assessment ${assessment.id} · finding ${findingId} · ${finding.severity}`,
    `Baseline event ${baseline.event_id}: ${baseline.outcome}. Later event ${current.event_id}: ${current.outcome}.`,
    `Plan revision ${samePlan ? "unchanged" : "changed"}. Method ${sameMethod ? "unchanged" : "changed"}. Evidence reference ${sameReference ? "unchanged" : "changed"}.`,
    "Identify what additional evidence the owner should review. These observations are unverified. Do not contact targets, execute tools, change findings or close the assessment."
  ].join("\n");
  // Bind the exact observations in memory so changes invalidate an earlier preview.
  const revision = JSON.stringify([assessment.id, assessment.updated, assessment.authorization_expires,
    findingId, finding.updated, finding.state, finding.target, comparison]);
  return { text, revision };
}
