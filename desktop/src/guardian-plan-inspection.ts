export type PlanInspection = {
  assessment_id: string; finding_id: string; updated: number; event_id: number; created: number;
  approval_event_id: number | null; provenance: "saved_owner_plan_not_independently_verified";
  owner: string; due_date: string | null; plan: string; verification_note: string; due_change_reason: string;
};

export function requirePlanInspection(raw: unknown, expected: {
  assessmentId: string; findingId: string; updated: number; eventId: number; created: number; due: string | null | undefined;
}): PlanInspection {
  if (!raw || typeof raw !== "object") throw new Error("Saved plan unavailable.");
  const v = raw as PlanInspection;
  const text = (value: unknown, max: number, required = false, multiline = true) => typeof value === "string" &&
    value.length <= max && (!required || !!value.trim()) &&
    !(multiline ? /[\u0000-\u0008\u000b-\u001f\u007f-\u009f\u200b-\u200f\u202a-\u202e\u2060-\u206f]/u :
      /[\u0000-\u001f\u007f-\u009f\u200b-\u200f\u202a-\u202e\u2060-\u206f]/u).test(value);
  if (v.assessment_id !== expected.assessmentId || v.finding_id !== expected.findingId ||
      v.updated !== expected.updated || v.event_id !== expected.eventId || v.created !== expected.created ||
      !Number.isFinite(v.created) || v.created <= 0 || v.due_date !== expected.due ||
      v.provenance !== "saved_owner_plan_not_independently_verified" ||
      !(v.approval_event_id === null || Number.isSafeInteger(v.approval_event_id) && v.approval_event_id > v.event_id) ||
      !text(v.owner, 80, true, false) || !text(v.plan, 1000, true) || !text(v.verification_note, 1000) ||
      !text(v.due_change_reason, 300)) throw new Error("Saved plan does not match the finding history.");
  return v;
}
