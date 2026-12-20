export const FINDING_HISTORY_LABELS = {
  finding_recorded: "Finding recorded", finding_state_changed: "Finding state changed",
  finding_reopened: "Finding reopened", finding_remediation_updated: "Remediation updated",
  finding_risk_accepted: "Risk accepted", finding_risk_reviewed: "Risk review renewed",
  finding_retest_recorded: "Owner retest recorded", finding_metadata_corrected: "Manual finding corrected",
} as const;
type Kind = keyof typeof FINDING_HISTORY_LABELS;
type Event = { id: number; kind: Kind; created: number; state?: string; from_state?: string; cause?: string;
  due_date?: string | null; review_due_date?: string | null; verification_note_recorded?: boolean; due_change_reason_recorded?: boolean; outcome?: string; changed_fields?: string[] };
export type FindingHistoryPage = { assessment_id: string; finding_id: string; updated: number; finding_created: number;
  events: Event[]; next_before: number | null; provenance: string };
const states = ["open", "triaged", "remediation_approved", "fixed", "accepted"];
const causes = ["suspected_regression", "evidence_correction", "risk_reassessment", "other"];
function validDate(value: unknown): boolean {
  if (value === null) return true;
  if (typeof value !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
  const date = new Date(value + "T00:00:00Z");
  return !Number.isNaN(date.getTime()) && date.toISOString().slice(0, 10) === value;
}
export function parseFindingHistory(raw: unknown, assessmentId: string, findingId: string,
                                    updated: number, before: number | null): FindingHistoryPage {
  if (!raw || typeof raw !== "object") throw new Error("Invalid finding history.");
  const page = raw as FindingHistoryPage;
  if (page.assessment_id !== assessmentId || page.finding_id !== findingId || page.updated !== updated ||
      page.provenance !== "saved_decisions_not_independent_verification" ||
      !Number.isFinite(page.finding_created) || page.finding_created <= 0 ||
      !Array.isArray(page.events) || page.events.length > 25) throw new Error("Finding history changed or is invalid.");
  let previous = before ?? Number.MAX_SAFE_INTEGER;
  for (const event of page.events) {
    const extra = event?.kind === "finding_state_changed" ? ["state"] :
      event?.kind === "finding_reopened" ? ["from_state", "cause"] :
      event?.kind === "finding_remediation_updated" ? ["due_date", "verification_note_recorded", "due_change_reason_recorded"] :
      event?.kind === "finding_retest_recorded" ? ["outcome"] :
      event?.kind === "finding_metadata_corrected" ? ["changed_fields"] :
      event?.kind === "finding_risk_accepted" || event?.kind === "finding_risk_reviewed" ? ["review_due_date"] : [];
    if (!event || !Number.isSafeInteger(event.id) || event.id <= 0 || event.id >= previous ||
        Object.keys(event).some((key) => !["id", "kind", "created", ...extra].includes(key)) ||
        !Object.hasOwn(FINDING_HISTORY_LABELS, event.kind) || !Number.isFinite(event.created) || event.created <= 0 ||
        event.kind === "finding_state_changed" && !states.includes(event.state ?? "") ||
        event.kind === "finding_reopened" && (!["fixed", "accepted"].includes(event.from_state ?? "") || !causes.includes(event.cause ?? "")) ||
        event.kind === "finding_metadata_corrected" && (!Array.isArray(event.changed_fields) || !event.changed_fields.length ||
          new Set(event.changed_fields).size !== event.changed_fields.length ||
          event.changed_fields.some((field) => !["title", "severity", "summary", "recommendation"].includes(field))) ||
        event.kind === "finding_retest_recorded" && !["pass", "fail", "inconclusive"].includes(event.outcome ?? "") ||
        event.kind === "finding_remediation_updated" && (!validDate(event.due_date) ||
          typeof event.verification_note_recorded !== "boolean" || typeof event.due_change_reason_recorded !== "boolean") ||
        ["finding_risk_accepted", "finding_risk_reviewed"].includes(event.kind) && !validDate(event.review_due_date)) {
      throw new Error("Invalid finding history event.");
    }
    previous = event.id;
  }
  if (page.next_before !== null && (page.events.length !== 25 || page.next_before !== previous)) {
    throw new Error("Invalid finding history cursor.");
  }
  return page;
}
