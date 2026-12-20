export const TIMELINE_LABELS = {
  created: "Assessment created", state_changed: "Assessment state changed",
  authorization_renewed: "Authorisation renewed", draft_authorised: "Draft authorised",
  closure_acknowledged: "Closure acknowledged", source_review_completed: "Source review recorded",
  secret_review_completed: "Secret candidate review recorded", dependency_review_completed: "Dependency review recorded",
  passive_http_review_completed: "Passive review recorded", sarif_imported: "SARIF imported", bandit_imported: "Bandit imported",
  finding_recorded: "Finding recorded", finding_state_changed: "Finding state changed",
  finding_reopened: "Finding reopened", finding_remediation_updated: "Remediation updated",
  finding_retest_recorded: "Owner retest recorded", finding_metadata_corrected: "Manual finding corrected",
  finding_risk_accepted: "Risk accepted", finding_risk_reviewed: "Risk review renewed",
  unrecognised: "Unrecognised activity",
} as const;

type TimelineEvent = { id: number; created: number; kind: keyof typeof TIMELINE_LABELS };
export const TIMELINE_CATEGORIES = {
  all: "All activity", reviews: "Local reviews and imports",
  decisions: "Finding decisions", authorisation: "Assessment authorisation and state",
} as const;
export type TimelineCategory = keyof typeof TIMELINE_CATEGORIES;
const CATEGORY_KINDS: Record<Exclude<TimelineCategory, "all">, readonly TimelineEvent["kind"][]> = {
  reviews: ["source_review_completed", "secret_review_completed", "dependency_review_completed",
    "passive_http_review_completed", "sarif_imported", "bandit_imported"],
  decisions: ["finding_recorded", "finding_state_changed", "finding_reopened",
    "finding_remediation_updated", "finding_risk_accepted", "finding_risk_reviewed", "finding_retest_recorded", "finding_metadata_corrected"],
  authorisation: ["created", "state_changed", "authorization_renewed", "draft_authorised", "closure_acknowledged"],
};
export type TimelinePage = { assessment_id: string; updated: number; events: TimelineEvent[];
  next_before: number | null; provenance: string; category?: TimelineCategory;
  authorisation_evidence?: AuthorisationEvidence[]; authorisation_chain?: AuthorisationChain };
export type AuthorisationEvidence = { id: number; detail: {
  previous_expiry: number | null; expiry: number; provenance: "owner_attested_unverified";
} | null };
export type AuthorisationChain = {
  status: "consistent" | "incomplete" | "inconsistent" | "unavailable" | "no_recorded_attestation";
  events: number | null; current_expiry: number | null;
};

function validExpiry(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value) && value > 0 && value <= 253402300799;
}

function parseAuthorisationEvidence(value: unknown, events: TimelineEvent[]): asserts value is AuthorisationEvidence[] {
  const expected = events.filter((event) => event.kind === "authorization_renewed" || event.kind === "draft_authorised");
  if (!Array.isArray(value) || value.length !== expected.length) throw new Error("Invalid authorisation evidence.");
  for (let index = 0; index < value.length; index++) {
    const entry = value[index] as AuthorisationEvidence | null;
    if (!entry || Object.keys(entry).some((key) => !["id", "detail"].includes(key)) || entry.id !== expected[index].id) {
      throw new Error("Invalid authorisation evidence.");
    }
    const detail = entry.detail;
    if (detail !== null && (!detail || typeof detail !== "object" ||
        Object.keys(detail).some((key) => !["previous_expiry", "expiry", "provenance"].includes(key)) ||
        detail.provenance !== "owner_attested_unverified" || !validExpiry(detail.expiry) ||
        detail.previous_expiry !== null && (!validExpiry(detail.previous_expiry) || detail.previous_expiry >= detail.expiry) ||
        expected[index].kind === "draft_authorised" && detail.previous_expiry !== null)) {
      throw new Error("Invalid authorisation evidence.");
    }
  }
}

export function parseAssessmentTimeline(raw: unknown, id: string, updated: number, before: number | null,
  category?: TimelineCategory, includeAuthorisationEvidence = false): TimelinePage {
  if (!raw || typeof raw !== "object") throw new Error("Invalid assessment activity.");
  const page = raw as TimelinePage;
  if (page.assessment_id !== id || page.updated !== updated || page.category !== category ||
      page.provenance !== "saved_activity_not_independent_verification" ||
      !Array.isArray(page.events) || page.events.length > 25) throw new Error("Assessment activity changed or is invalid.");
  let previous = before ?? Number.MAX_SAFE_INTEGER;
  for (const event of page.events) {
    if (!event || Object.keys(event).some((key) => !["id", "created", "kind"].includes(key)) ||
        !Number.isSafeInteger(event.id) || event.id <= 0 || event.id >= previous ||
        !Number.isFinite(event.created) || event.created <= 0 || !Object.hasOwn(TIMELINE_LABELS, event.kind) ||
        category && category !== "all" && !CATEGORY_KINDS[category].includes(event.kind)) {
      throw new Error("Invalid assessment activity.");
    }
    previous = event.id;
  }
  if (page.next_before !== null && (page.events.length !== 25 || page.next_before !== previous)) {
    throw new Error("Invalid assessment activity cursor.");
  }
  if (includeAuthorisationEvidence) {
    if (category !== "authorisation") throw new Error("Invalid authorisation evidence category.");
    parseAuthorisationEvidence(page.authorisation_evidence, page.events);
    const chain = page.authorisation_chain;
    if (!chain || Object.keys(chain).some((key) => !["status", "events", "current_expiry"].includes(key)) ||
        !["consistent", "incomplete", "inconsistent", "unavailable", "no_recorded_attestation"].includes(chain.status) ||
        (chain.current_expiry !== null && !validExpiry(chain.current_expiry)) ||
        (chain.status === "unavailable" ? chain.events !== null : !Number.isSafeInteger(chain.events) || chain.events! < 0 || chain.events! > 21) ||
        (chain.status === "consistent" && (!chain.events || chain.current_expiry === null)) ||
        (chain.status === "no_recorded_attestation" && (chain.events !== 0 || chain.current_expiry !== null))) {
      throw new Error("Invalid authorisation chain.");
    }
  } else if (page.authorisation_evidence !== undefined || page.authorisation_chain !== undefined) {
    throw new Error("Unexpected authorisation evidence.");
  }
  return page;
}
