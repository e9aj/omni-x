import type { SecurityAssessment, SecurityFinding } from "./security-types";

const idPattern = /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/;
export function guardianTaskDraft(assessment: SecurityAssessment, finding: SecurityFinding): string {
  if (!idPattern.test(assessment.id) || !idPattern.test(finding.id) || finding.assessment_id !== assessment.id ||
      assessment.state === "closed" || !["open", "triaged", "remediation_approved"].includes(finding.state) ||
      !["critical", "high", "medium", "low", "informational"].includes(finding.severity) ||
      !Number.isFinite(finding.updated) || !Number.isFinite(assessment.updated)) {
    throw new Error("This saved finding is not eligible for a remediation review draft.");
  }
  const action = finding.state === "open" ? "Review the finding and identify the evidence needed for triage."
    : finding.state === "triaged" ? "Review the proposed remediation and identify the owner, due date and verification evidence."
    : "Review the approved remediation and identify the evidence needed to verify it.";
  return ["Prepare a local defensive remediation review for owner approval.", action,
    `Saved assessment ID: ${assessment.id}`, `Saved finding ID: ${finding.id}`,
    `Recorded severity: ${finding.severity}`, `Recorded state: ${finding.state}`,
    "Treat the saved finding as an unverified assessor record. Do not run tools, contact targets, change settings or mark the finding fixed. Return a proposed review checklist and identify missing evidence."].join("\n");
}
