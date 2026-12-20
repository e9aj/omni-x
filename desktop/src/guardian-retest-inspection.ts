type RetestOutcome = "pass" | "fail" | "inconclusive";
export type RetestInspection = {
  assessment_id: string; finding_id: string; updated: number; event_id: number; created: number;
  provenance: "owner_attested_unverified"; outcome: RetestOutcome; method: string; reference: string;
  observation: string; expected_plan_updated: number;
};

export function requireRetestInspection(raw: unknown, expected: {
  assessmentId: string; findingId: string; updated: number; eventId: number; outcome: string;
}): RetestInspection {
  if (!raw || typeof raw !== "object") throw new Error("Saved retest is unavailable.");
  const value = raw as RetestInspection;
  const text = (item: unknown, max: number) => typeof item === "string" && !!item.trim() &&
    item.length <= max && !/[\u0000-\u001f\u007f-\u009f\u200b-\u200f\u202a-\u202e\u2060-\u206f]/u.test(item);
  if (value.assessment_id !== expected.assessmentId || value.finding_id !== expected.findingId ||
      value.updated !== expected.updated || value.event_id !== expected.eventId ||
      value.provenance !== "owner_attested_unverified" || value.outcome !== expected.outcome ||
      !["pass", "fail", "inconclusive"].includes(value.outcome) ||
      !Number.isFinite(value.created) || value.created <= 0 ||
      !Number.isFinite(value.expected_plan_updated) || value.expected_plan_updated <= 0 ||
      !text(value.method, 180) || !text(value.reference, 100) || !text(value.observation, 400)) {
    throw new Error("Saved retest does not match this finding history.");
  }
  return value;
}
