import type { SecurityAssessment, SecurityFinding } from "./security-types";

export type RetestWorksheet = {
  method: string; reference: string; observation: string; outcome: "" | "pass" | "fail" | "inconclusive";
};

const sensitive = /(?:\b(?:api[_-]?key|access[_-]?token|refresh[_-]?token|client[_-]?secret|password)\b\s*[:=]\s*\S+|\bbearer\s+[A-Za-z0-9._~+/-]{12,}|\bsk-[A-Za-z0-9_-]{16,}|\bgh[pousr]_[A-Za-z0-9]{20,}|\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b)/iu;
const clean = (value: string, max: number) => typeof value === "string" && !!value.trim() && value.length <= max &&
  !/[\u0000-\u001f\u007f-\u009f\u200b-\u200f\u202a-\u202e\u2060-\u206f]/u.test(value) && !sensitive.test(value);

/** Bind a worksheet to the exact saved finding, target and approved plan revision. */
export function guardianRetestSnapshot(assessment: SecurityAssessment, finding: SecurityFinding): string | null {
  const plan = finding.remediation;
  if (!assessment.id || !["authorised", "active", "paused"].includes(assessment.state) ||
      finding.assessment_id !== assessment.id || finding.state !== "remediation_approved" ||
      !assessment.targets.includes(finding.target) || !plan || !plan.owner.trim() || !plan.plan.trim() ||
      !Number.isFinite(finding.updated) || finding.updated <= 0 || !Number.isFinite(plan.updated) || plan.updated <= 0) return null;
  return JSON.stringify([assessment.id, assessment.state, assessment.targets, finding.id, finding.updated,
    finding.state, finding.target, finding.title, finding.summary, plan.owner, plan.due_date, plan.plan,
    plan.verification_note, plan.verification_current, plan.updated]);
}

/** Only a passing owner observation may be inserted into the existing verification-note field. */
export function guardianRetestNote(worksheet: RetestWorksheet, assessment: SecurityAssessment, finding: SecurityFinding): string {
  if (!guardianRetestSnapshot(assessment, finding) || !clean(finding.target, 253) ||
      worksheet.outcome !== "pass" || !clean(worksheet.method, 180) || !clean(worksheet.reference, 100) ||
      !clean(worksheet.observation, 400)) throw new Error("Complete a passing, non-sensitive retest worksheet first.");
  const note = `Owner-attested retest: pass. Target: ${finding.target}. Saved remediation revision: ${finding.remediation!.updated}. Method: ${worksheet.method.trim()}. Evidence reference: ${worksheet.reference.trim()}. Observed result: ${worksheet.observation.trim()}.`;
  if (note.length > 1000) throw new Error("The verification note exceeds the local limit.");
  return note;
}

export function guardianRetestInsertion(snapshot: string, assessment: SecurityAssessment, finding: SecurityFinding,
  worksheet: RetestWorksheet, reviewedNote: string): string {
  if (!snapshot || snapshot !== guardianRetestSnapshot(assessment, finding) || guardianRetestNote(worksheet, assessment, finding) !== reviewedNote) {
    throw new Error("The finding, approved plan or worksheet changed. Preview it again.");
  }
  return reviewedNote;
}

/** Build the exact local-only observation reviewed by the owner. */
export function guardianRetestRecord(worksheet: RetestWorksheet, assessment: SecurityAssessment, finding: SecurityFinding) {
  if (!guardianRetestSnapshot(assessment, finding) || !clean(finding.target, 253) ||
      (worksheet.outcome !== "pass" && worksheet.outcome !== "fail" && worksheet.outcome !== "inconclusive") ||
      !clean(worksheet.method, 180) || !clean(worksheet.reference, 100) || !clean(worksheet.observation, 400)) {
    throw new Error("Complete a non-sensitive retest worksheet first.");
  }
  return { expected_updated: finding.updated, expected_plan_updated: finding.remediation!.updated,
    outcome: worksheet.outcome, method: worksheet.method.trim(), reference: worksheet.reference.trim(),
    observation: worksheet.observation.trim(), owner_acknowledged: true };
}

export function guardianRetestRecordReviewed(snapshot: string, assessment: SecurityAssessment, finding: SecurityFinding,
  worksheet: RetestWorksheet, reviewed: ReturnType<typeof guardianRetestRecord>) {
  const current = guardianRetestRecord(worksheet, assessment, finding);
  if (!snapshot || snapshot !== guardianRetestSnapshot(assessment, finding) || JSON.stringify(current) !== JSON.stringify(reviewed)) {
    throw new Error("The finding, approved plan or worksheet changed. Preview it again.");
  }
  return current;
}
