import type { SecurityAssessment, SecurityFinding } from "./security-types";

const idPattern = /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/;
export function guardianTaskDraft(assessment: SecurityAssessment, finding: SecurityFinding): string {
  if (!idPattern.test(assessment.id) || !idPattern.test(finding.id) || finding.assessment_id !== assessment.id ||
      assessment.state === "closed" || !["open", "triaged", "remediation_approved"].includes(finding.state) ||
      !["critical", "high", "medium", "low", "informational"].includes(finding.severity) ||
      !Number.isFinite(finding.updated) || !Number.isFinite(assessment.updated)) {
    throw new Error("This saved finding is not eligible for a remediation review draft.");
  }
  const retest = finding.latest_retest;
  if (retest && (retest.provenance !== "owner_attested_unverified" ||
      !["pass", "fail", "inconclusive"].includes(retest.outcome) ||
      !Number.isFinite(retest.plan_updated) || retest.plan_updated <= 0 ||
      !Number.isFinite(retest.recorded_at) || retest.recorded_at < retest.plan_updated ||
      retest.recorded_at > finding.updated || typeof retest.after_plan_approval !== "boolean")) {
    throw new Error("The saved retest metadata cannot be safely reviewed.");
  }
  const action = finding.state === "open" ? "Review the finding and identify the evidence needed for triage."
    : finding.state === "triaged" ? "Review the proposed remediation and identify the owner, due date and verification evidence."
    : retest?.after_plan_approval && retest.outcome === "fail" ? "Review the failed owner-attested retest and propose remediation changes for owner approval."
    : retest?.after_plan_approval && retest.outcome === "inconclusive" ? "Identify the evidence missing from the inconclusive owner-attested retest and propose a review checklist."
    : "Review the approved remediation and identify the evidence needed to verify it.";
  return ["Prepare a local defensive remediation review for owner approval.", action,
    `Saved assessment ID: ${assessment.id}`, `Saved finding ID: ${finding.id}`,
    `Recorded severity: ${finding.severity}`, `Recorded state: ${finding.state}`,
    ...(retest ? [`Latest owner-attested retest: ${retest.outcome}. ${retest.after_plan_approval ? "Recorded after plan approval" : "Recorded before the latest plan approval"}.`] : []),
    "Treat the saved finding as an unverified assessor record. Do not run tools, contact targets, change settings or mark the finding fixed. Return a proposed review checklist and identify missing evidence."].join("\n");
}
