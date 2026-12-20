import { guardianTaskDraft } from "./guardian-task-draft";
import type { SecurityAssessment } from "./security-types";

/** Build a metadata-only draft from an explicitly ordered selection of saved findings. */
export function guardianWorklistDraft(assessment: SecurityAssessment, ids: string[], now = Date.now() / 1000) {
  if (!["authorised", "active", "paused"].includes(assessment.state) ||
      typeof assessment.authorization_expires !== "number" || !Number.isFinite(assessment.authorization_expires) ||
      assessment.authorization_expires <= now || !Array.isArray(assessment.targets) ||
      !Array.isArray(ids) || ids.length < 1 || ids.length > 10 || new Set(ids).size !== ids.length) {
    throw new Error("Select one to ten findings in a currently authorised assessment.");
  }
  const findings = ids.map((id) => {
    const matches = assessment.findings.filter((finding) => finding.id === id);
    if (matches.length !== 1 || !assessment.targets.includes(matches[0].target)) {
      throw new Error("A selected finding is missing or outside the saved scope.");
    }
    // Reuse the single-finding eligibility and identifier checks.
    guardianTaskDraft(assessment, matches[0]);
    return matches[0];
  });
  const text = ["Prepare a local defensive remediation review for owner approval.",
    "Review these saved findings in the selected order:",
    ...findings.map((finding, index) => `${index + 1}. Finding ${finding.id} · ${finding.severity} · ${finding.state}`),
    `Saved assessment ID: ${assessment.id}`,
    "Treat all records as unverified. Return a proposed review checklist and identify missing evidence for each finding. Do not run tools, contact targets, change settings or mark findings fixed."].join("\n");
  return { text, revision: JSON.stringify([assessment.id, assessment.updated, assessment.authorization_expires,
    findings.map((finding) => [finding.id, finding.updated])]) };
}
