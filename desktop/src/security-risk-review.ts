import type { SecurityAssessment, SecurityFinding } from "./security-types";

export type RiskReviewMode = "accept" | "renew";

/** Bind a decision to the exact saved finding and the proposed owner attestation. */
export function securityRiskReviewSnapshot(
  assessment: SecurityAssessment, finding: SecurityFinding, mode: RiskReviewMode,
  rationale: string, due: string, today = new Date().toISOString().slice(0, 10),
): string | null {
  const date = /^\d{4}-\d{2}-\d{2}$/u.test(due) ? new Date(`${due}T00:00:00Z`) : null;
  const start = Date.parse(`${today}T00:00:00Z`);
  if (!assessment.id || assessment.state === "closed" || finding.assessment_id !== assessment.id ||
      !finding.id || !Number.isFinite(finding.updated) || finding.updated <= 0 ||
      (mode === "accept" ? !["triaged", "remediation_approved"].includes(finding.state)
        : finding.state !== "accepted" || !finding.risk_acceptance) ||
      rationale.trim().length < 20 || rationale.trim().length > 500 ||
      !date || !Number.isFinite(date.getTime()) || date.toISOString().slice(0, 10) !== due ||
      !Number.isFinite(start) || date.getTime() < start || date.getTime() > start + 366 * 86_400_000) return null;
  return JSON.stringify([assessment.id, assessment.state, assessment.updated, finding.id, finding.updated,
    finding.state, finding.title, finding.severity, finding.target, finding.summary, finding.recommendation,
    finding.remediation, finding.risk_acceptance, mode, rationale.trim(), due]);
}
