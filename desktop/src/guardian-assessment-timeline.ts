export const TIMELINE_LABELS = {
  created: "Assessment created", state_changed: "Assessment state changed",
  authorization_renewed: "Authorisation renewed", draft_authorised: "Draft authorised",
  closure_acknowledged: "Closure acknowledged", source_review_completed: "Source review recorded",
  secret_review_completed: "Secret candidate review recorded", dependency_review_completed: "Dependency review recorded",
  passive_http_review_completed: "Passive review recorded", sarif_imported: "SARIF imported", bandit_imported: "Bandit imported",
  finding_recorded: "Finding recorded", finding_state_changed: "Finding state changed",
  finding_reopened: "Finding reopened", finding_remediation_updated: "Remediation updated",
  finding_risk_accepted: "Risk accepted", finding_risk_reviewed: "Risk review renewed",
  unrecognised: "Unrecognised activity",
} as const;

type TimelineEvent = { id: number; created: number; kind: keyof typeof TIMELINE_LABELS };
export type TimelinePage = { assessment_id: string; updated: number; events: TimelineEvent[];
  next_before: number | null; provenance: string };

export function parseAssessmentTimeline(raw: unknown, id: string, updated: number, before: number | null): TimelinePage {
  if (!raw || typeof raw !== "object") throw new Error("Invalid assessment activity.");
  const page = raw as TimelinePage;
  if (page.assessment_id !== id || page.updated !== updated ||
      page.provenance !== "saved_activity_not_independent_verification" ||
      !Array.isArray(page.events) || page.events.length > 25) throw new Error("Assessment activity changed or is invalid.");
  let previous = before ?? Number.MAX_SAFE_INTEGER;
  for (const event of page.events) {
    if (!event || Object.keys(event).some((key) => !["id", "created", "kind"].includes(key)) ||
        !Number.isSafeInteger(event.id) || event.id <= 0 || event.id >= previous ||
        !Number.isFinite(event.created) || event.created <= 0 || !Object.hasOwn(TIMELINE_LABELS, event.kind)) {
      throw new Error("Invalid assessment activity.");
    }
    previous = event.id;
  }
  if (page.next_before !== null && (page.events.length !== 25 || page.next_before !== previous)) {
    throw new Error("Invalid assessment activity cursor.");
  }
  return page;
}
