export type RiskInspection = {
  assessment_id: string; finding_id: string; updated: number; event_id: number;
  kind: "finding_risk_accepted" | "finding_risk_reviewed"; created: number;
  rationale: string; review_due_date: string; provenance: "owner_attested_unverified";
};

export function requireRiskInspection(raw: unknown, expected: {
  assessmentId: string; findingId: string; updated: number; eventId: number; kind: string; created: number; due: string | null | undefined;
}): RiskInspection {
  if (!raw || typeof raw !== "object") throw new Error("Saved risk decision unavailable.");
  const value = raw as RiskInspection;
  const date = value.review_due_date;
  const parsed = typeof date === "string" ? new Date(date + "T00:00:00Z") : new Date(NaN);
  if (value.assessment_id !== expected.assessmentId || value.finding_id !== expected.findingId ||
      value.updated !== expected.updated || value.event_id !== expected.eventId ||
      !["finding_risk_accepted", "finding_risk_reviewed"].includes(value.kind) || value.kind !== expected.kind ||
      value.created !== expected.created || !Number.isFinite(value.created) || value.created <= 0 ||
      value.provenance !== "owner_attested_unverified" || date !== expected.due ||
      !/^\d{4}-\d{2}-\d{2}$/.test(date) || Number.isNaN(parsed.getTime()) || parsed.toISOString().slice(0, 10) !== date ||
      typeof value.rationale !== "string" || value.rationale.trim().length < 20 || value.rationale.length > 500 ||
      /[\u0000-\u001f\u007f-\u009f\u200b-\u200f\u202a-\u202e\u2060-\u206f]/u.test(value.rationale)) {
    throw new Error("Saved risk decision does not match the finding history.");
  }
  return value;
}
