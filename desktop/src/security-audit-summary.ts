/** Safe labels for saved assessment events; never render free-form audit detail. */
const labels: Record<string, string> = {
  state_changed: "Assessment state changed",
  draft_authorised: "Owner authorised unchanged draft scope",
  closure_acknowledged: "Closure counts acknowledged",
  finding_recorded: "Finding recorded",
  finding_metadata_corrected: "Manual finding corrected for fresh triage",
  finding_state_changed: "Finding state changed",
  finding_reopened: "Owner reopened finding for review",
  finding_remediation_updated: "Remediation plan updated",
  finding_risk_accepted: "Risk acceptance recorded",
  finding_risk_reviewed: "Owner risk review renewed",
  sarif_imported: "External report imported as unverified findings",
  source_review_completed: "Local source review recorded",
  secret_review_completed: "Local secret candidate review recorded",
  dependency_review_completed: "Local requirements review recorded",
};

export function securityAuditSummary(kind: unknown): string {
  if (typeof kind !== "string" || !Object.hasOwn(labels, kind)) return "Assessment activity recorded";
  return labels[kind];
}
